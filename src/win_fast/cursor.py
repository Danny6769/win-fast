import ctypes
import math
import os
import queue
import threading
import time
from ctypes import wintypes

from .overlay import BITMAPINFOHEADER, BLENDFUNCTION, FONT, SS, WNDCLASSEXW, _api

ENABLED = os.environ.get('WIN_FAST_CURSOR', '1') != '0'
GLIDE = float(os.environ.get('WIN_FAST_CURSOR_GLIDE', '0.14'))
DWELL = 0.03
LABEL = 'Claude'
COLOR = (48, 209, 88)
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
        from PIL import ImageFont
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
        s = self.s = dpi / 96
        self.m = round(26 * s)
        self.font = ImageFont.truetype(FONT, round(11.5 * s) * SS)
        self.tag_w = self.font.getlength(LABEL) / SS + 17 * s
        self.W = max(2 * self.m, round(self.m + 12 * s + self.tag_w + 6 * s))
        self.H = max(2 * self.m, round(self.m + 17 * s + 21 * s + 6 * s))
        self.sprite = self._sprite()
        self.pos = self.src = self.dst = (0.0, 0.0)
        self.t0 = 0.0
        self.dur = 0.0
        self.alpha = 0.0
        self.phase = 'hidden'
        self.phase_t = 0.0
        self.hide_at = None
        self.pulse_t = None
        self.pulse_pending = False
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
        from PIL import Image, ImageDraw
        s, ss = self.s, SS
        u = s * ss
        img = Image.new('RGBA', (self.W * ss, self.H * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        o = self.m * ss
        pts = [(o + x * u, o + y * u) for x, y in ARROW]
        d.polygon(pts, fill=COLOR + (255,))
        d.line(pts + [pts[0], pts[1]], fill=(8, 8, 10, 255), width=max(1, round(1.5 * u)), joint='curve')
        x0, y0 = o + 12 * u, o + 17 * u
        x1, y1 = x0 + self.tag_w * ss, y0 + 20 * u
        d.rounded_rectangle([x0, y0, x1, y1], radius=10 * u, fill=(8, 8, 10, 238),
                            outline=(255, 255, 255, 32), width=max(1, round(0.8 * u)))
        d.text(((x0 + x1) / 2, (y0 + y1) / 2), LABEL, font=self.font, fill=(255, 255, 255, 255), anchor='mm')
        return img.reduce(ss)

    def goto(self, x, y, dur):
        now = time.monotonic()
        self.hide_at = None
        if self.phase == 'hidden':
            pt = wintypes.POINT()
            self.u32.GetCursorPos(ctypes.byref(pt))
            self.pos = (float(pt.x), float(pt.y))
            self.phase, self.phase_t = 'showing', now
            self.u32.SetWindowPos(self.hwnd, wintypes.HWND(-1), int(self.pos[0]) - self.m, int(self.pos[1]) - self.m,
                                  self.W, self.H, 0x0010 | 0x0040)
        elif self.phase == 'hiding':
            self.phase, self.phase_t = 'showing', now - self.alpha * 0.12
        self.src, self.dst = self.pos, (float(x), float(y))
        self.t0, self.dur = now, dur
        if dur <= 0:
            self.pos = self.dst

    def pulse(self):
        if self.phase == 'hidden':
            return
        if self.dur > 0:
            self.pulse_pending = True
        else:
            self.pulse_t = time.monotonic()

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
        if self.dur > 0:
            t = min(1.0, (now - self.t0) / self.dur)
            e = ease(t)
            self.pos = (self.src[0] + (self.dst[0] - self.src[0]) * e, self.src[1] + (self.dst[1] - self.src[1]) * e)
            if t >= 1:
                self.dur = 0.0
        if self.dur <= 0 and self.pulse_pending:
            self.pulse_pending = False
            self.pulse_t = now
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

    def render(self, now):
        from PIL import Image, ImageChops, ImageDraw
        img = self.sprite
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
                d.ellipse([c - r, c - r, c + r, c + r], fill=COLOR + (round(70 * (1 - t)),),
                          outline=COLOR + (round(235 * (1 - t)),), width=max(1, round(2.2 * s * ss)))
                img = Image.new('RGBA', (self.W, self.H), (0, 0, 0, 0))
                img.alpha_composite(ring.reduce(ss), (0, 0))
                img.alpha_composite(self.sprite)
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


def _run():
    ghost = Ghost()
    _ready.set()
    msg = wintypes.MSG()
    next_frame = time.monotonic()
    while True:
        busy = ghost.phase != 'hidden'
        wait = max(0.0, next_frame - time.monotonic()) if busy else 0.25
        try:
            kind, val = _q.get(timeout=wait) if wait > 0 else _q.get_nowait()
            while True:
                if kind == 'to':
                    ghost.goto(*val)
                elif kind == 'pulse':
                    ghost.pulse()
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


def _start():
    global _thread
    if _thread is None:
        _thread = threading.Thread(target=_run, daemon=True, name='win-fast-cursor')
        _thread.start()
        _ready.wait(3)


def glide(x, y, wait=True):
    if not ENABLED:
        return
    try:
        _start()
        now = time.monotonic()
        start = start_point(_last[0], _gone_at[0], now, real_pos())
        dur = glide_time(math.hypot(x - start[0], y - start[1]))
        _last[0] = (x, y)
        _gone_at[0] = 0.0
        _q.put(('to', (x, y, dur)))
        if wait and dur:
            time.sleep(dur)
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
