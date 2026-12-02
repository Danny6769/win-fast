import ctypes
import math
import os
import queue
import threading
import time
from ctypes import wintypes

from .overlay import BITMAPINFOHEADER, BLENDFUNCTION, SS, WNDCLASSEXW, _api

ENABLED = os.environ.get('WIN_FAST_CURSOR', '1') != '0'
GLIDE = float(os.environ.get('WIN_FAST_CURSOR_GLIDE', '0.14'))
DWELL = 0.03
LIGHT = (240, 240, 244)
BODY = (10, 10, 12)
SHEEN = (66, 66, 74)
SHINE_EVERY = 1.9
SHINE_TIME = 0.65
ARROW = ((0, 0), (0, 16.5), (4.4, 12.6), (7.4, 19.3), (10.3, 18.0), (7.4, 11.5), (12.6, 11.5))

_q = queue.Queue()
_thread = None
_ready = threading.Event()
_cleared = threading.Event()
_last = [None]
_gone_at = [0.0]


def ease(t):
    return 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, t)))


def glide_time(dist):
    if dist < 3:
        return 0.0
    return GLIDE * max(0.45, min(1.0, dist / 500))


def shine_progress(elapsed):
    t = elapsed % SHINE_EVERY
    return t / SHINE_TIME if t < SHINE_TIME else None


def along(points, lengths, progress):
    if progress >= 1 or lengths[-1] <= 0:
        return float(points[-1][0]), float(points[-1][1])
    want = max(0.0, progress) * lengths[-1]
    lo, hi = 0, len(lengths) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if lengths[mid] <= want:
            lo = mid
        else:
            hi = mid
    span = lengths[hi] - lengths[lo]
    f = (want - lengths[lo]) / span if span else 0.0
    return (points[lo][0] + (points[hi][0] - points[lo][0]) * f, points[lo][1] + (points[hi][1] - points[lo][1]) * f)


def start_point(last, gone_at, now, real):
    if last and (not gone_at or now < gone_at):
        return last
    return real


def real_pos():
    pt = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


class Ghost:
    def __init__(self):
        self.u32, self.g32, self.k32 = _api()
        self.u32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        try:
            self.u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        try:
            dpi = self.u32.GetDpiForSystem()
        except Exception:
            dpi = 96
        self.s = dpi / 96
        self.m = round(26 * self.s)
        self.W = self.H = 2 * self.m
        self.sprite, self.mask = self._sprite()
        self.pos = self.src = self.dst = (0.0, 0.0)
        self.t0 = 0.0
        self.dur = 0.0
        self.alpha = 0.0
        self.phase = 'hidden'
        self.phase_t = 0.0
        self.shine_t = 0.0
        self.hide_at = None
        self.pulse_t = None
        self.pulse_pending = False
        self.track = None
        self._window()

    def _window(self):
        u32, k32 = self.u32, self.k32
        hinst = k32.GetModuleHandleW(None)
        defproc = ctypes.cast(u32.DefWindowProcW, ctypes.c_void_p).value
        wc = WNDCLASSEXW(ctypes.sizeof(WNDCLASSEXW), 0, defproc, 0, 0, hinst, None, None, None, None,
                         'winfast_cursor', None)
        u32.RegisterClassExW(ctypes.byref(wc))
        ex = 0x80000 | 0x8 | 0x80 | 0x08000000 | 0x20
        self.hwnd = u32.CreateWindowExW(ex, 'winfast_cursor', 'win-fast cursor', 0x80000000, 0, 0,
                                        self.W, self.H, None, None, hinst, None)
        hdc = u32.GetDC(None)
        self.mem = self.g32.CreateCompatibleDC(hdc)
        u32.ReleaseDC(None, hdc)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), self.W, -self.H, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        self.bmp = self.g32.CreateDIBSection(self.mem, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        self.g32.SelectObject(self.mem, self.bmp)

    def _sprite(self):
        from PIL import Image, ImageChops, ImageDraw, ImageFilter
        s, ss = self.s, SS
        u = s * ss
        size = (self.W * ss, self.H * ss)
        o = self.m * ss
        pts = [(o + x * u, o + y * u) for x, y in ARROW]
        mask = Image.new('L', size, 0)
        ImageDraw.Draw(mask).polygon(pts, fill=255)
        shadow = Image.new('RGBA', size, (0, 0, 0, 0))
        ImageDraw.Draw(shadow).polygon([(x, y + 1.6 * u) for x, y in pts], fill=(0, 0, 0, 130))
        img = shadow.filter(ImageFilter.GaussianBlur(2.2 * u))
        halo = Image.new('RGBA', size, (0, 0, 0, 0))
        ImageDraw.Draw(halo).polygon(pts, fill=LIGHT + (120,))
        img.alpha_composite(halo.filter(ImageFilter.GaussianBlur(2.6 * u)))
        body = Image.new('RGBA', size, (0, 0, 0, 0))
        bd = ImageDraw.Draw(body)
        top, bottom = o, o + 19.3 * u
        for y in range(int(top), int(bottom) + 1):
            k = (y - top) / (bottom - top)
            c = tuple(round(a + (b - a) * k) for a, b in zip(SHEEN, BODY))
            bd.line([(0, y), (size[0], y)], fill=c + (255,))
        body.putalpha(mask)
        img.alpha_composite(body)
        gloss = Image.new('RGBA', size, (0, 0, 0, 0))
        ImageDraw.Draw(gloss).polygon([pts[0], (o + 0.0 * u, o + 9.5 * u), (o + 6.2 * u, o + 6.2 * u)],
                                      fill=(255, 255, 255, 64))
        gloss.putalpha(ImageChops.multiply(gloss.getchannel('A'), mask))
        img.alpha_composite(gloss.filter(ImageFilter.GaussianBlur(0.8 * u)))
        ImageDraw.Draw(img).line(pts + [pts[0], pts[1]], fill=(226, 226, 232, 255), width=max(1, round(1.1 * u)),
                                 joint='curve')
        return img.reduce(ss), mask.reduce(ss)

    def goto(self, x, y, dur):
        now = time.monotonic()
        self.hide_at = None
        if self.phase == 'hidden':
            pt = wintypes.POINT()
            self.u32.GetCursorPos(ctypes.byref(pt))
            self.pos = (float(pt.x), float(pt.y))
            self.phase, self.phase_t = 'showing', now
            self.shine_t = now
            self.u32.SetWindowPos(self.hwnd, wintypes.HWND(-1), int(self.pos[0]) - self.m, int(self.pos[1]) - self.m,
                                  self.W, self.H, 0x0010 | 0x0040)
        elif self.phase == 'hiding':
            self.phase, self.phase_t = 'showing', now - self.alpha * 0.12
        self.src, self.dst = self.pos, (float(x), float(y))
        self.t0, self.dur = now, dur
        if dur <= 0:
            self.pos = self.dst

    def follow(self, points, duration):
        self.goto(points[0][0], points[0][1], 0)
        lengths = [0.0]
        for a, b in zip(points, points[1:]):
            lengths.append(lengths[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
        self.track = (points, lengths, time.monotonic(), max(0.01, duration))
        self.dst = (float(points[-1][0]), float(points[-1][1]))

    def pulse(self):
        if self.phase == 'hidden':
            return
        if self.dur > 0 or self.track is not None:
            self.pulse_pending = True
        else:
            self.pulse_t = self.shine_t = time.monotonic()

    def clear(self):
        self.phase = 'hidden'
        self.alpha = 0.0
        self.dur = 0.0
        self.hide_at = None
        self.pulse_t = None
        self.pulse_pending = False
        self.u32.ShowWindow(self.hwnd, 0)

    def step(self):
        now = time.monotonic()
        if self.hide_at is not None and now >= self.hide_at and self.phase in ('showing', 'shown'):
            self.phase, self.phase_t, self.hide_at = 'hiding', now, None
        if self.phase == 'hidden':
            return False
        if self.track is not None:
            self.pos = along(self.track[0], self.track[1], (now - self.track[2]) / self.track[3])
            if now - self.track[2] >= self.track[3]:
                self.track = None
        if self.dur > 0:
            t = min(1.0, (now - self.t0) / self.dur)
            e = ease(t)
            self.pos = (self.src[0] + (self.dst[0] - self.src[0]) * e, self.src[1] + (self.dst[1] - self.src[1]) * e)
            if t >= 1:
                self.dur = 0.0
        if self.dur <= 0 and self.track is None and self.pulse_pending:
            self.pulse_pending = False
            self.pulse_t = self.shine_t = now
        if self.phase == 'showing':
            t = min(1.0, (now - self.phase_t) / 0.12)
            self.alpha = t
            if t >= 1:
                self.phase = 'shown'
        elif self.phase == 'shown':
            self.alpha = 1.0
        elif self.phase == 'hiding':
            t = min(1.0, (now - self.phase_t) / 0.22)
            self.alpha = 1.0 - t
            if t >= 1:
                self.clear()
                return False
        self.render(now)
        return True

    def _shine(self, now):
        from PIL import Image, ImageChops, ImageDraw, ImageFilter
        t = shine_progress(now - self.shine_t)
        if t is None:
            return None
        s = self.s
        d = self.m + (-5 + 27 * t) * s
        reach = 26 * s
        band = Image.new('L', (self.W, self.H), 0)
        ImageDraw.Draw(band).line([(d - reach, d + reach), (d + reach, d - reach)], fill=230, width=max(2, round(4.5 * s)))
        band = ImageChops.multiply(band.filter(ImageFilter.GaussianBlur(1.6 * s)), self.mask)
        layer = Image.new('RGBA', (self.W, self.H), (255, 255, 255, 0))
        layer.putalpha(band)
        return layer

    def render(self, now):
        from PIL import Image, ImageChops, ImageDraw
        img = self.sprite
        shine = self._shine(now)
        ring = None
        if self.pulse_t is not None:
            t = (now - self.pulse_t) / 0.4
            if t >= 1:
                self.pulse_t = None
            else:
                s, ss = self.s, SS
                size = 2 * self.m * ss
                ring = Image.new('RGBA', (size, size), (0, 0, 0, 0))
                d = ImageDraw.Draw(ring)
                e = 1 - (1 - t) ** 3
                r = (5 + 18 * e) * s * ss
                c = size / 2
                d.ellipse([c - r, c - r, c + r, c + r], fill=LIGHT + (round(46 * (1 - t)),),
                          outline=LIGHT + (round(235 * (1 - t)),), width=max(1, round(1.8 * s * ss)))
                ring = ring.reduce(ss)
        if shine is not None or ring is not None:
            img = Image.new('RGBA', (self.W, self.H), (0, 0, 0, 0))
            if ring is not None:
                img.alpha_composite(ring)
            img.alpha_composite(self.sprite)
            if shine is not None:
                img.alpha_composite(shine)
        r_, g_, b_, a_ = img.split()
        r_, g_, b_ = (ImageChops.multiply(c, a_) for c in (r_, g_, b_))
        data = Image.merge('RGBA', (b_, g_, r_, a_)).tobytes()
        ctypes.memmove(self.bits, data, len(data))
        pos = wintypes.POINT(round(self.pos[0]) - self.m, round(self.pos[1]) - self.m)
        size = wintypes.SIZE(self.W, self.H)
        src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, max(0, min(255, round(255 * self.alpha))), 1)
        self.u32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), ctypes.byref(size), self.mem,
                                     ctypes.byref(src), 0, ctypes.byref(blend), 2)


MARK_IN = 0.12
MARK_OUT = 0.45
FONT = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts', 'seguisb.ttf')


def mark_alpha(elapsed, hold):
    if elapsed < 0:
        return 0.0
    if elapsed < MARK_IN:
        return elapsed / MARK_IN
    if elapsed < MARK_IN + hold:
        return 1.0
    return max(0.0, 1.0 - (elapsed - MARK_IN - hold) / MARK_OUT)


class Mark:
    def __init__(self, u32, g32, k32, s):
        self.u32, self.g32, self.s = u32, g32, s
        self.t0 = None
        self.hold = 0.0
        self.size = (0, 0)
        self.pos = (0, 0)
        self.mem = self.bmp = None
        hinst = k32.GetModuleHandleW(None)
        defproc = ctypes.cast(u32.DefWindowProcW, ctypes.c_void_p).value
        wc = WNDCLASSEXW(ctypes.sizeof(WNDCLASSEXW), 0, defproc, 0, 0, hinst, None, None, None, None,
                         'winfast_mark', None)
        u32.RegisterClassExW(ctypes.byref(wc))
        ex = 0x80000 | 0x8 | 0x80 | 0x08000000 | 0x20
        self.hwnd = u32.CreateWindowExW(ex, 'winfast_mark', 'win-fast mark', 0x80000000, 0, 0, 1, 1,
                                        None, None, hinst, None)
        try:
            u32.SetWindowDisplayAffinity(self.hwnd, 0x11)
        except Exception:
            pass

    def show(self, rect, label, hold):
        from PIL import Image, ImageDraw, ImageFont
        s = self.s
        pad = round(6 * s)
        left, top, right, bottom = (round(v) for v in rect)
        tag = round(22 * s) if label else 0
        x0, y0 = left - pad, top - pad - tag
        w, h = max(1, right - left + 2 * pad), max(1, bottom - top + 2 * pad + tag)
        img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        box = [pad // 2, tag + pad // 2, w - 1 - pad // 2, h - 1 - pad // 2]
        radius = round(8 * s)
        d.rounded_rectangle(box, radius=radius, outline=(255, 255, 255, 70), width=max(3, round(5 * s)))
        d.rounded_rectangle(box, radius=radius, outline=(255, 255, 255, 240), width=max(2, round(2 * s)))
        inner = [box[0] + round(2 * s), box[1] + round(2 * s), box[2] - round(2 * s), box[3] - round(2 * s)]
        d.rounded_rectangle(inner, radius=max(1, radius - 2), outline=(10, 10, 12, 150), width=max(1, round(s)))
        if label:
            try:
                font = ImageFont.truetype(FONT, round(12 * s))
            except OSError:
                font = ImageFont.load_default()
            tw = d.textlength(label, font=font)
            pw, ph = round(tw + 16 * s), round(19 * s)
            d.rounded_rectangle([box[0], 0, box[0] + pw, ph], radius=ph // 2, fill=(10, 10, 12, 235),
                                outline=(255, 255, 255, 60), width=1)
            d.text((box[0] + pw / 2, ph / 2), label, font=font, fill=(255, 255, 255, 245), anchor='mm')
        r_, g_, b_, a_ = img.split()
        from PIL import ImageChops
        r_, g_, b_ = (ImageChops.multiply(ch, a_) for ch in (r_, g_, b_))
        data = Image.merge('RGBA', (b_, g_, r_, a_)).tobytes()
        if self.mem is None:
            hdc = self.u32.GetDC(None)
            self.mem = self.g32.CreateCompatibleDC(hdc)
            self.u32.ReleaseDC(None, hdc)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        bmp = self.g32.CreateDIBSection(self.mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        self.g32.SelectObject(self.mem, bmp)
        if self.bmp:
            self.g32.DeleteObject(self.bmp)
        self.bmp = bmp
        ctypes.memmove(bits, data, len(data))
        self.size, self.pos = (w, h), (x0, y0)
        self.t0, self.hold = time.monotonic(), hold
        self.u32.SetWindowPos(self.hwnd, wintypes.HWND(-1), x0, y0, w, h, 0x0010 | 0x0040)
        self.alpha = -1.0

    def step(self):
        if self.t0 is None:
            return False
        a = mark_alpha(time.monotonic() - self.t0, self.hold)
        if a <= 0 and time.monotonic() - self.t0 > MARK_IN:
            self.t0 = None
            self.u32.ShowWindow(self.hwnd, 0)
            return False
        if abs(a - self.alpha) > 0.004:
            self.alpha = a
            pos = wintypes.POINT(*self.pos)
            size = wintypes.SIZE(*self.size)
            src = wintypes.POINT(0, 0)
            blend = BLENDFUNCTION(0, 0, max(0, min(255, round(255 * a))), 1)
            self.u32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), ctypes.byref(size), self.mem,
                                         ctypes.byref(src), 0, ctypes.byref(blend), 2)
        return True


def _run():
    ghost = Ghost()
    marker = Mark(ghost.u32, ghost.g32, ghost.k32, ghost.s)
    _ready.set()
    msg = wintypes.MSG()
    next_frame = time.monotonic()
    while True:
        busy = ghost.phase != 'hidden' or marker.t0 is not None
        wait = max(0.0, next_frame - time.monotonic()) if busy else 0.25
        try:
            kind, val = _q.get(timeout=wait) if wait > 0 else _q.get_nowait()
            while True:
                if kind == 'to':
                    ghost.goto(*val)
                elif kind == 'track':
                    ghost.follow(*val)
                elif kind == 'pulse':
                    ghost.pulse()
                elif kind == 'mark':
                    try:
                        marker.show(*val)
                    except Exception:
                        pass
                elif kind == 'hide':
                    ghost.hide_at = time.monotonic() + val
                elif kind == 'clear':
                    ghost.clear()
                    _cleared.set()
                kind, val = _q.get_nowait()
        except queue.Empty:
            pass
        while ghost.u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            ghost.u32.TranslateMessage(ctypes.byref(msg))
            ghost.u32.DispatchMessageW(ctypes.byref(msg))
        now = time.monotonic()
        if busy and now < next_frame:
            continue
        next_frame = max(next_frame + 1 / 60, now)
        try:
            ghost.step()
        except Exception:
            pass
        try:
            marker.step()
        except Exception:
            pass


def _start():
    global _thread
    if _thread is None:
        _thread = threading.Thread(target=_run, daemon=True, name='win-fast-cursor')
        _thread.start()
        _ready.wait(3)


def glide(x, y, wait=True, duration=None):
    if not ENABLED:
        return
    try:
        _start()
        now = time.monotonic()
        start = start_point(_last[0], _gone_at[0], now, real_pos())
        dur = glide_time(math.hypot(x - start[0], y - start[1])) if duration is None else duration
        _last[0] = (x, y)
        _gone_at[0] = 0.0
        _q.put(('to', (x, y, dur)))
        if wait and dur:
            time.sleep(dur)
    except Exception:
        pass


def follow(points, duration):
    if not ENABLED or len(points) < 2:
        return
    try:
        _start()
        _last[0] = tuple(points[-1])
        _gone_at[0] = 0.0
        _q.put(('track', (points, duration)))
    except Exception:
        pass


def pulse():
    if ENABLED and _thread is not None:
        _q.put(('pulse', None))


def hide(delay=0.9):
    if ENABLED and _thread is not None and _last[0] is not None and not _gone_at[0]:
        _gone_at[0] = time.monotonic() + delay
        _q.put(('hide', delay))


def clear():
    if ENABLED and _thread is not None:
        _cleared.clear()
        _last[0] = None
        _gone_at[0] = 0.0
        _q.put(('clear', None))
        _cleared.wait(0.3)


def mark(rect, label='', hold=0.6):
    if not ENABLED or not rect:
        return
    left, top, right, bottom = rect
    if right - left < 4 or bottom - top < 4:
        return
    try:
        _start()
        _q.put(('mark', ((left, top, right, bottom), label, hold)))
    except Exception:
        pass
