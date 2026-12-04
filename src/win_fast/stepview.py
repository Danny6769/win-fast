import base64
import ctypes
import io
import json
import os
import time
from ctypes import wintypes

from . import glass
from .overlay import BITMAPINFOHEADER, BLENDFUNCTION, COLORS, DESKTOP_CLASS, SS, WNDCLASSEXW, ease_out_back
from .steps import THINK, server_step

CLASS = 'winfast_steps'
OWN = {'winfast_dot', 'winfast_cursor', 'winfast_notice', 'winfast_island', CLASS}
FONT_TEXT = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts', 'segoeui.ttf')
FONT_SEMI = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts', 'seguisb.ttf')
WHITE = (255, 255, 255, 235)
SHOW_TIME = 3
FADE_IN = 0.16
FADE_OUT = 0.3
MORPH = 0.32
CROSS = 0.26
HOVER_ALPHA = 0.12
HOVER_FADE = 0.15
EXCLUDE_FROM_CAPTURE = 0x11
ACTIVE = ('working', 'waiting', 'error')
RED = COLORS['error'] + (245,)
ALERT_HOLD = 1.8
AGAIN = 'nochmal: '
REPEATS = ('click', 'type', 'key', 'run', 'edit')


def ease(t):
    return 1 - (1 - t) ** 3


def _title(u32, hwnd):
    n = u32.GetWindowTextLengthW(wintypes.HWND(hwnd))
    if n <= 0:
        return ''
    buf = ctypes.create_unicode_buffer(n + 1)
    u32.GetWindowTextW(wintypes.HWND(hwnd), buf, n + 1)
    return buf.value.strip()


def _class(u32, hwnd):
    buf = ctypes.create_unicode_buffer(256)
    u32.GetClassNameW(wintypes.HWND(hwnd), buf, 256)
    return buf.value


_user32 = None


def _u32():
    global _user32
    if _user32 is None:
        u32 = ctypes.WinDLL('user32', use_last_error=True)
        u32.GetForegroundWindow.restype = wintypes.HWND
        u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u32.IsWindow.argtypes = [wintypes.HWND]
        u32.IsWindowVisible.argtypes = [wintypes.HWND]
        u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        _user32 = u32
    return _user32


def window_title(window):
    u32 = _u32()
    if window in ('', 'focused'):
        hwnd = u32.GetForegroundWindow()
        return _title(u32, hwnd) if hwnd and _class(u32, hwnd) not in OWN else ''
    if window.isdigit():
        return _title(u32, int(window)) if u32.IsWindow(wintypes.HWND(int(window))) else ''
    if window.startswith('pid:') and window[4:].isdigit():
        pid, found = int(window[4:]), []
        proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def each(hwnd, _):
            owner = wintypes.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid and u32.IsWindowVisible(hwnd) and (title := _title(u32, hwnd)):
                found.append(title)
                return False
            return True

        u32.EnumWindows(proc(each), 0)
        return found[0] if found else ''
    return ''


class StatusFile:
    def __init__(self, path):
        self.path = str(path)
        self.stamp = None
        self.value = None

    def read(self):
        try:
            stamp = os.stat(self.path).st_mtime_ns
        except OSError:
            return None
        if stamp != self.stamp:
            self.stamp = stamp
            try:
                with open(self.path, encoding='utf-8') as f:
                    self.value = json.load(f)
            except (OSError, ValueError):
                self.value = None
        return self.value


def effective(live, status):
    if live is None:
        return None
    if (isinstance(status, dict) and status.get('state') in ACTIVE and isinstance(status.get('t'), (int, float))
            and status['t'] >= live.wall - 0.05 and status.get('label')):
        return server_step(status['state'], status['label'], live.step.where)
    return live.step


class Review:
    def __init__(self):
        self.key = None
        self.task = None
        self.done = set()
        self.result = None
        self.alert = None
        self.alert_t = 0.0

    def step(self, now, live):
        if live is None:
            self.key = self.task = self.result = self.alert = None
            self.done = set()
            return None
        task = (live.task, live.start)
        if task != self.task:
            self.task, self.done, self.alert = task, set(), None
        key = (live.t, live.step)
        if key != self.key:
            self.key = key
            step = live.step
            plain = step.icon in REPEATS and step.image is None and not step.alert and not step.text.startswith(AGAIN)
            if plain and step.text in self.done:
                step = step._replace(text=AGAIN + step.text, alert=True)
            elif plain:
                self.done.add(step.text)
            if step.alert:
                self.alert, self.alert_t = step, now
            self.result = step
        if self.result == THINK and self.alert is not None and now - self.alert_t < ALERT_HOLD:
            return self.alert
        return self.result


def fit_line(text, room, measure):
    text = ' '.join(text.split())
    if measure(text) <= room:
        return text
    while text and measure(text + '…') > room:
        text = text[:-1]
    return text.rstrip() + '…'


def arrow(cx, cy, r):
    points = [(0, 0), (0, 14), (3.8, 10.6), (6.6, 16.6), (9, 15.5), (6.3, 9.8), (11.3, 9.8)]
    k = 2 * r / 16.6
    return [(cx - r * 0.55 + x * k, cy - r + y * k) for x, y in points]


def draw_icon(d, kind, cx, cy, r, col, lw):
    box = [cx - r, cy - r * 0.8, cx + r, cy + r * 0.8]
    if kind == 'think':
        for i in (-1, 0, 1):
            x = cx + i * r * 0.72
            d.ellipse([x - r * 0.2, cy - r * 0.2, x + r * 0.2, cy + r * 0.2], fill=col)
    elif kind == 'image':
        d.ellipse([cx - r, cy - r * 0.62, cx + r, cy + r * 0.62], outline=col, width=lw)
        d.ellipse([cx - r * 0.32, cy - r * 0.32, cx + r * 0.32, cy + r * 0.32], fill=col)
    elif kind == 'write':
        for y, length in ((-0.6, 1.9), (0, 1.9), (0.6, 1.1)):
            d.line([cx - r, cy + y * r, cx - r + length * r, cy + y * r], fill=col, width=lw)
    elif kind == 'edit':
        d.line([cx - r * 0.75, cy + r * 0.45, cx + r * 0.55, cy - r * 0.85], fill=col, width=round(lw * 2.2))
        d.line([cx - r, cy + r * 0.95, cx + r, cy + r * 0.95], fill=col, width=lw)
    elif kind == 'read':
        d.rounded_rectangle([cx - r * 0.72, cy - r, cx + r * 0.72, cy + r], radius=r * 0.2, outline=col, width=lw)
        for y in (-0.35, 0.05, 0.45):
            d.line([cx - r * 0.38, cy + y * r, cx + r * 0.38, cy + y * r], fill=col, width=lw)
    elif kind == 'search':
        d.ellipse([cx - r * 0.85, cy - r * 0.85, cx + r * 0.35, cy + r * 0.35], outline=col, width=lw)
        d.line([cx + r * 0.2, cy + r * 0.2, cx + r, cy + r], fill=col, width=round(lw * 1.4))
    elif kind == 'web':
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col, width=lw)
        d.ellipse([cx - r * 0.42, cy - r, cx + r * 0.42, cy + r], outline=col, width=lw)
        d.line([cx - r, cy, cx + r, cy], fill=col, width=lw)
    elif kind == 'run':
        d.rounded_rectangle(box, radius=r * 0.25, outline=col, width=lw)
        d.line([cx - r * 0.55, cy - r * 0.3, cx - r * 0.15, cy, cx - r * 0.55, cy + r * 0.3], fill=col, width=lw,
               joint='curve')
        d.line([cx + r * 0.05, cy + r * 0.32, cx + r * 0.55, cy + r * 0.32], fill=col, width=lw)
    elif kind == 'agent':
        d.ellipse([cx - r * 0.38, cy - r, cx + r * 0.38, cy - r * 0.24], outline=col, width=lw)
        d.arc([cx - r * 0.85, cy + r * 0.02, cx + r * 0.85, cy + r * 1.7], 180, 360, fill=col, width=lw)
    elif kind == 'chat':
        d.rounded_rectangle([cx - r, cy - r * 0.85, cx + r, cy + r * 0.4], radius=r * 0.4, outline=col, width=lw)
        d.line([cx - r * 0.35, cy + r * 0.4, cx - r * 0.6, cy + r, cx + r * 0.1, cy + r * 0.4], fill=col, width=lw,
               joint='curve')
    elif kind == 'wait':
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col, width=lw)
        d.line([cx, cy - r * 0.58, cx, cy, cx + r * 0.42, cy], fill=col, width=lw, joint='curve')
    elif kind == 'click':
        d.polygon(arrow(cx, cy, r), fill=col)
    elif kind == 'type':
        d.rounded_rectangle([cx - r, cy - r * 0.62, cx + r, cy + r * 0.62], radius=r * 0.2, outline=col, width=lw)
        for i in range(4):
            x = cx - r * 0.55 + i * r * 0.37
            d.ellipse([x - lw * 0.6, cy - r * 0.22 - lw * 0.6, x + lw * 0.6, cy - r * 0.22 + lw * 0.6], fill=col)
        d.line([cx - r * 0.4, cy + r * 0.25, cx + r * 0.4, cy + r * 0.25], fill=col, width=lw)
    elif kind == 'key':
        d.rounded_rectangle([cx - r * 0.85, cy - r * 0.85, cx + r * 0.85, cy + r * 0.85], radius=r * 0.3,
                            outline=col, width=lw)
        d.line([cx - r * 0.4, cy + r * 0.4, cx + r * 0.4, cy + r * 0.4], fill=col, width=lw)
    elif kind == 'window':
        d.rounded_rectangle(box, radius=r * 0.2, outline=col, width=lw)
        d.line([cx - r, cy - r * 0.32, cx + r, cy - r * 0.32], fill=col, width=lw)
    elif kind == 'error':
        red = COLORS['error'] + (col[3],)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=red, width=lw)
        k = r * 0.38
        d.line([cx - k, cy - k, cx + k, cy + k], fill=red, width=lw)
        d.line([cx - k, cy + k, cx + k, cy - k], fill=red, width=lw)
    else:
        d.line([cx - r * 0.35, cy - r, cx - r * 0.35, cy - r * 0.45], fill=col, width=lw)
        d.line([cx + r * 0.35, cy - r, cx + r * 0.35, cy - r * 0.45], fill=col, width=lw)
        d.rounded_rectangle([cx - r * 0.72, cy - r * 0.45, cx + r * 0.72, cy + r * 0.3], radius=r * 0.25,
                            outline=col, width=lw)
        d.line([cx, cy + r * 0.3, cx, cy + r], fill=col, width=lw)


def thumbnail(data, max_w, max_h):
    from PIL import Image
    img = Image.open(io.BytesIO(base64.b64decode(data))).convert('RGB')
    k = min(max_w / img.width, max_h / img.height)
    return img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)


class StepStrip:
    def __init__(self, u32, g32, k32, s):
        self.u32, self.g32 = u32, g32
        u32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
        u32.FindWindowExW.restype = wintypes.HWND
        u32.IsWindowVisible.argtypes = [wintypes.HWND]
        self.setup(s)
        self.backdrop = glass.Backdrop(every=0.3, threaded=True) if glass.ENABLED else None
        self.glass_seen = 0
        self.slot = glass.Slot()
        self.paint_pos = None
        self.settled = True
        self.step = None
        self.layer = self.prev = None
        self.shown_card = self.prev_card = None
        self.layer_key = None
        self.thumb = None
        self.thumb_data = None
        self.review = Review()
        self.alpha = 0.0
        self.fade = 1.0
        self.goal = 0.0
        self.width = self.width_from = self.width_to = float(self.h1)
        self.width_t = -1.0
        self.change_t = -1.0
        self.key = None
        self.shown = None
        self.visible = False
        self.last = 0.0
        self.island_t = 0.0
        self.below = 0
        self.pos = (0, 0)
        self._window(k32)

    def setup(self, s):
        from PIL import Image, ImageDraw, ImageFont
        self.s = s
        self.W = round(520 * s)
        self.h1 = 2 * round(14 * s)
        self.top = round(3 * s)
        self.thumb_w = round(420 * s)
        self.thumb_h = round(250 * s)
        self.card_gap = round(6 * s)
        self.H = self.h1 + self.card_gap + self.thumb_h + round(10 * s)
        self.font = ImageFont.truetype(FONT_SEMI, round(12.5 * s) * SS)
        self.font_time = ImageFont.truetype(FONT_TEXT, round(11 * s) * SS)
        h, ss = self.h1, SS
        ref = Image.new('RGBA', (2 * h * ss, h * ss), (0, 0, 0, 0))
        ImageDraw.Draw(ref).rounded_rectangle([0, 0, 2 * h * ss - 1, h * ss - 1], radius=h * ss / 2,
                                              fill=(8, 8, 10, 238), outline=(255, 255, 255, 26),
                                              width=max(1, round(0.8 * s * ss)))
        ref = ref.reduce(ss)
        self.half = h // 2
        self.cap_l = ref.crop((0, 0, self.half, h))
        self.cap_r = ref.crop((2 * h - self.half, 0, 2 * h, h))
        self.mid = ref.crop((h, 0, h + 1, h))

    def _window(self, k32):
        u32, g32 = self.u32, self.g32
        hinst = k32.GetModuleHandleW(None)
        defproc = ctypes.cast(u32.DefWindowProcW, ctypes.c_void_p).value
        wc = WNDCLASSEXW(ctypes.sizeof(WNDCLASSEXW), 0, defproc, 0, 0, hinst, None, None, None, None, CLASS, None)
        u32.RegisterClassExW(ctypes.byref(wc))
        ex = 0x80000 | 0x8 | 0x80 | 0x08000000 | 0x20
        self.hwnd = u32.CreateWindowExW(ex, CLASS, 'win-fast steps', 0x80000000, 0, 0, self.W, self.H,
                                        None, None, hinst, None)
        u32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        self.hidden_from_capture = bool(u32.SetWindowDisplayAffinity(self.hwnd, EXCLUDE_FROM_CAPTURE))
        hdc = u32.GetDC(None)
        self.dc = g32.CreateCompatibleDC(hdc)
        u32.ReleaseDC(None, hdc)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), self.W, -self.H, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        self.bmp = g32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        g32.SelectObject(self.dc, self.bmp)

    def has_image(self, step):
        return self.thumb is not None and step.image is not None

    def mark_width(self, step):
        return 14 * self.s

    def card(self, data):
        from PIL import Image, ImageDraw
        ss, u = SS, self.s * SS
        img = thumbnail(data, self.thumb_w, self.thumb_h).convert('RGBA')
        size = (img.width * ss, img.height * ss)
        mask = Image.new('L', size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius=10 * u, fill=255)
        img.putalpha(mask.reduce(ss))
        ring = Image.new('RGBA', size, (0, 0, 0, 0))
        ImageDraw.Draw(ring).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius=10 * u,
                                               outline=(255, 255, 255, 46), width=max(1, round(u)))
        img.alpha_composite(ring.reduce(ss))
        return img

    def layout(self, step):
        s, ss = self.s, SS
        fixed = 12 * s + self.mark_width(step) + 8 * s + 10 * s + self.font_time.getlength('000 s') / ss + 14 * s
        room = max(40.0, self.W - fixed) * ss
        text = fit_line(step.text, room, self.font.getlength)
        width = min(self.W, fixed + self.font.getlength(text) / ss)
        return text, float(round(width)), float(self.h1)

    def content(self, step, secs):
        from PIL import Image, ImageDraw
        s, ss = self.s, SS
        u = s * ss
        text, width, h = self.layout(step)
        w = int(width)
        img = Image.new('RGBA', (w * ss, self.h1 * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        cy = self.h1 * ss / 2
        mark = 12 * u
        draw_icon(d, step.icon, mark + 7 * u, cy, 6 * u, WHITE, max(1, round(1.3 * u)))
        x = mark + self.mark_width(step) * ss + 8 * u
        d.text((x, cy), text, font=self.font, fill=RED if step.alert else (255, 255, 255, 240), anchor='lm')
        if secs:
            d.text((w * ss - 14 * u, cy), f'{secs} s', font=self.font_time, fill=(255, 255, 255, 140), anchor='rm')
        return img.reduce(ss)

    def _morph(self, now, target):
        if target != self.width_to:
            self.width_from, self.width_to, self.width_t = self.width, target, now

    def frame(self, now, live, status, show, cursor=None):
        reviewed = self.review.step(now, live)
        step = effective(live._replace(step=reviewed) if live is not None else None, status)
        start = live.start if live is not None else now
        secs = int(now - start) if step is not None and now - start >= SHOW_TIME else 0
        if step is not None and step != self.step:
            if step.image is not None and step.image is not self.thumb_data:
                try:
                    self.thumb = self.card(step.image)
                except Exception:
                    self.thumb = None
                self.thumb_data = step.image
            fresh = self.step is None or self.alpha <= 0
            if fresh:
                self.width = self.width_to = float(self.h1)
                self.prev = self.prev_card = None
            else:
                self.prev, self.prev_card = self.layer, self.shown_card
            self.shown_card = self.thumb if self.has_image(step) else None
            self.step, self.change_t = step, now
            self.layer, self.layer_key = self.content(step, secs), (step, secs)
            self._morph(now, self.layout(step)[1])
        elif step is not None and (step, secs) != self.layer_key:
            self.layer, self.layer_key = self.content(step, secs), (step, secs)
            self._morph(now, self.layout(step)[1])
        goal = 1.0 if step is not None and show else 0.0
        if goal != self.goal:
            self.goal = goal
            if goal == 0:
                self._morph(now, float(self.h1))
            elif self.step is not None:
                self._morph(now, self.layout(self.step)[1])
        dt = min(1 / 30, max(0.0, now - self.last))
        self.last = now
        animating = False
        if self.alpha != goal:
            rate = dt / (FADE_IN if goal else FADE_OUT)
            self.alpha = min(goal, self.alpha + rate) if goal > self.alpha else max(goal, self.alpha - rate)
            animating = True
        if self.step is None or (self.alpha <= 0 and goal == 0):
            if self.visible:
                self.u32.ShowWindow(self.hwnd, 0)
                self.visible = False
                self.shown = None
            if goal == 0 and self.alpha <= 0:
                self.step = self.layer = self.prev = self.shown_card = self.prev_card = None
                self.layer_key = None
            return animating
        t = min(1.0, (now - self.width_t) / MORPH)
        self.width = self.width_from + (self.width_to - self.width_from) * ease_out_back(t, 0.9)
        r = min(1.0, (now - self.change_t) / CROSS)
        pos = self._place(now)
        over = False
        if cursor is not None:
            w = max(self.h1, round(self.width))
            x0 = pos[0] + (self.W - w) // 2
            margin = round(6 * self.s)
            over = (x0 - margin <= cursor[0] <= x0 + w + margin
                    and pos[1] - margin <= cursor[1] <= pos[1] + self.h1 + margin)
            card = self.shown_card
            if card is not None and not over:
                cx0 = pos[0] + (self.W - card.width) // 2
                cy0 = pos[1] + self.h1 + self.card_gap
                over = cx0 <= cursor[0] <= cx0 + card.width and cy0 <= cursor[1] <= cy0 + card.height
        fade_goal = HOVER_ALPHA if over else 1.0
        if self.fade != fade_goal:
            rate = dt / HOVER_FADE
            self.fade = min(fade_goal, self.fade + rate) if fade_goal > self.fade else max(fade_goal, self.fade - rate)
            animating = True
        animating = animating or t < 1 or r < 1
        key = (id(self.layer), id(self.prev), id(self.shown_card), id(self.prev_card), round(self.width), round(r, 3))
        self.paint_pos, self.settled = pos, t >= 1
        backdrop = getattr(self, 'backdrop', None)
        if backdrop is not None and backdrop.version != self.glass_seen:
            self.glass_seen = backdrop.version
            self.key = None
        if backdrop is not None and self.slot.take():
            self.key = None
        if key != self.key:
            self.key = key
            self._paint(r)
        shown = (pos, round(self.alpha * self.fade, 3), key)
        if shown != self.shown:
            self.shown = shown
            self._show(pos)
        return animating

    def _place(self, now):
        u32 = self.u32
        if now - self.island_t > 0.5:
            self.island_t = now
            self.below = 0
            handle = u32.FindWindowExW(None, None, DESKTOP_CLASS, None)
            while handle:
                if u32.IsWindowVisible(handle):
                    self.below = round(50 * self.s)
                    break
                handle = u32.FindWindowExW(None, handle, DESKTOP_CLASS, None)
        width = u32.GetSystemMetrics(0)
        self.pos = ((width - self.W) // 2, self.top + self.below)
        return self.pos

    def _glass_box(self, pos):
        return (pos[0], pos[1], self.W, self.h1 + round(12 * self.s))

    def _glass(self):
        backdrop, pos = getattr(self, 'backdrop', None), getattr(self, 'paint_pos', None)
        if backdrop is None or pos is None:
            return None
        try:
            return backdrop.get(self._glass_box(pos), time.monotonic())
        except Exception:
            return None

    def _paint(self, r):
        from PIL import Image
        h, half = self.h1, self.half
        w = max(2 * half + 1, round(self.width))
        img = Image.new('RGBA', (self.W, self.H), (0, 0, 0, 0))
        x0 = (self.W - w) // 2
        bg = self._glass()
        pane = None
        if bg is not None:
            full = max(w, round(getattr(self, 'width_to', w)))
            fx0 = (self.W - full) // 2
            dark = round(glass.readable(bg[:h, fx0:fx0 + full], base=0.55, most=0.8) * 20) / 20
            pane, at = self.slot.get((fx0, full), (self.backdrop.version, dark), lambda: glass.pane(
                bg, fx0, 0, fx0 + full, h, h / 2, amount=dark, shadow=0.3, spread=2 * self.s))
            if pane is None:
                at = (fx0, 0)
                pane = glass.plain((full, h), at, fx0, 0, fx0 + full, h, h / 2, amount=dark)
            if pane is not None and full != w:
                pane = glass.clip(pane, at, x0, 0, x0 + w, h, h / 2)
        if pane is not None:
            img.alpha_composite(pane, at)
        else:
            img.paste(self.cap_l, (x0, 0))
            img.paste(self.mid.resize((w - 2 * half, h)), (x0 + half, 0))
            img.paste(self.cap_r, (x0 + w - half, 0))
        clip = max(0, w - round(4 * self.s))
        old = 1 - ease(min(1.0, r * 1.7))
        new = ease(max(0.0, (r - 0.35) / 0.65))
        for layer, a in ((self.prev, old), (self.layer, new)):
            if layer is None or a <= 0.003:
                continue
            part = layer.crop((0, 0, min(layer.width, clip), h))
            if a < 1:
                part.putalpha(part.getchannel('A').point(lambda v, k=a: round(v * k)))
            img.alpha_composite(part, (x0, 0))
        cards = ((self.shown_card, 1.0),) if self.prev_card is self.shown_card else (
            (self.prev_card, old), (self.shown_card, new))
        for card, a in cards:
            if card is None or a <= 0.003:
                continue
            if a < 1:
                card = card.copy()
                card.putalpha(card.getchannel('A').point(lambda v, k=a: round(v * k)))
            drop = round((1 - a) * 8 * self.s)
            img.alpha_composite(card, ((self.W - card.width) // 2, h + self.card_gap - drop))
        data = img.tobytes('raw', 'BGRa')
        ctypes.memmove(self.bits, data, len(data))

    def _show(self, pos):
        u32 = self.u32
        if not self.visible:
            u32.SetWindowPos(self.hwnd, wintypes.HWND(-1), pos[0], pos[1], self.W, self.H, 0x0010 | 0x0040)
            self.visible = True
        point = wintypes.POINT(*pos)
        size = wintypes.SIZE(self.W, self.H)
        src = wintypes.POINT(0, 0)
        level = ease(self.alpha) * self.fade
        blend = BLENDFUNCTION(0, 0, max(0, min(255, round(255 * level))), 1)
        u32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(point), ctypes.byref(size), self.dc,
                                ctypes.byref(src), 0, ctypes.byref(blend), 2)
