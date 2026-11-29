import ctypes
import json
import math
import os
import queue
import threading
import time
from ctypes import wintypes

ENABLED = os.environ.get('WIN_FAST_OVERLAY', '1') != '0'
STATUS_FILE = os.environ.get('WIN_FAST_STATUS_FILE', '')
LABELS = {'working': 'Arbeite am Desktop', 'waiting': 'Warte auf Windows', 'error': 'Schritt fehlgeschlagen'}
COLORS = {'working': (48, 209, 88), 'waiting': (255, 159, 10), 'error': (255, 69, 58)}
FONT = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts', 'segoeuib.ttf')
SS = 3
DESKTOP_CLASS = 'winfast_island'
NOTICE_CLASS = 'winfast_notice'
NOTICE_SECONDS = 1.5

_q = queue.Queue()
_thread = None
_ready = threading.Event()


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [('BlendOp', ctypes.c_ubyte), ('BlendFlags', ctypes.c_ubyte),
                ('SourceConstantAlpha', ctypes.c_ubyte), ('AlphaFormat', ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG), ('biHeight', wintypes.LONG),
                ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', wintypes.LONG),
                ('biYPelsPerMeter', wintypes.LONG), ('biClrUsed', wintypes.DWORD), ('biClrImportant', wintypes.DWORD)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.UINT), ('style', wintypes.UINT), ('lpfnWndProc', ctypes.c_void_p),
                ('cbClsExtra', ctypes.c_int), ('cbWndExtra', ctypes.c_int), ('hInstance', wintypes.HINSTANCE),
                ('hIcon', wintypes.HICON), ('hCursor', wintypes.HANDLE), ('hbrBackground', wintypes.HBRUSH),
                ('lpszMenuName', wintypes.LPCWSTR), ('lpszClassName', wintypes.LPCWSTR), ('hIconSm', wintypes.HICON)]


def _api():
    u32 = ctypes.WinDLL('user32', use_last_error=True)
    g32 = ctypes.WinDLL('gdi32', use_last_error=True)
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    H = wintypes.HANDLE
    u32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    u32.CreateWindowExW.restype = wintypes.HWND
    u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    u32.GetDC.restype = wintypes.HDC
    u32.GetDC.argtypes = [wintypes.HWND]
    u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, wintypes.UINT]
    u32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                        ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                        wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
    u32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
    u32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    g32.CreateCompatibleDC.restype = wintypes.HDC
    g32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    g32.CreateDIBSection.restype = wintypes.HBITMAP
    g32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                     ctypes.POINTER(ctypes.c_void_p), H, wintypes.DWORD]
    g32.SelectObject.restype = H
    g32.SelectObject.argtypes = [wintypes.HDC, H]
    g32.DeleteObject.argtypes = [H]
    g32.DeleteDC.argtypes = [wintypes.HDC]
    k32.GetModuleHandleW.restype = wintypes.HMODULE
    k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    return u32, g32, k32


def ease_out_back(t, s=1.25):
    t -= 1
    return t * t * ((s + 1) * t + s) + 1


def ease_in_cubic(t):
    return t * t * t


def ease_in_out(t):
    return 0.5 - 0.5 * math.cos(math.pi * t)


class Island:
    def __init__(self, brief=False):
        from PIL import ImageFont
        self.brief = brief
        self.u32, self.g32, self.k32 = _api()
        try:
            self.u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        try:
            dpi = self.u32.GetDpiForSystem()
        except Exception:
            dpi = 96
        s = self.s = dpi / 96
        self.h = round(36 * s)
        self.W = round(330 * s)
        self.Hc = self.h + round(4 * s)
        self.font = ImageFont.truetype(FONT, round(14.5 * s) * SS)
        self.text_width = 0
        self.label = ''
        self.state = None
        self.change_t = 0.0
        self.phase = 'hidden'
        self.phase_t = 0.0
        self.hide_at = None
        self.width = self.h
        self.width_from = self.h
        self.alpha = 0.0
        self.shake_t = None
        self._window()

    def target_width(self):
        return round(56 * self.s + self.text_width)

    def fit_label(self, label):
        room = (self.W - round(66 * self.s)) * SS
        if self.font.getlength(label) <= room:
            return label
        while label and self.font.getlength(label + '…') > room:
            label = label[:-1]
        return label.rstrip() + '…'

    def _window(self):
        u32, k32 = self.u32, self.k32
        hinst = k32.GetModuleHandleW(None)
        defproc = ctypes.cast(u32.DefWindowProcW, ctypes.c_void_p).value
        window_class = NOTICE_CLASS if self.brief else DESKTOP_CLASS
        wc = WNDCLASSEXW(ctypes.sizeof(WNDCLASSEXW), 0, defproc, 0, 0, hinst, None, None, None, None,
                         window_class, None)
        u32.RegisterClassExW(ctypes.byref(wc))
        ex = 0x80000 | 0x8 | 0x80 | 0x08000000 | 0x20
        self.hwnd = u32.CreateWindowExW(ex, window_class, 'win-fast', 0x80000000, 0, 0,
                                        self.W, self.Hc, None, None, hinst, None)
        sw = u32.GetSystemMetrics(0)
        self.pos = wintypes.POINT((sw - self.W) // 2, round(8 * self.s))
        hdc = u32.GetDC(None)
        self.mem = self.g32.CreateCompatibleDC(hdc)
        u32.ReleaseDC(None, hdc)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), self.W, -self.Hc, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        self.bmp = self.g32.CreateDIBSection(self.mem, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        self.g32.SelectObject(self.mem, self.bmp)

    def desktop_status_visible(self):
        u32 = self.u32
        handle = u32.FindWindowExW(None, None, DESKTOP_CLASS, None)
        while handle:
            if u32.IsWindowVisible(handle):
                return True
            handle = u32.FindWindowExW(None, handle, DESKTOP_CLASS, None)
        return False

    def set_state(self, state, label):
        now = time.monotonic()
        self.hide_at = None
        if state == 'error' and state != self.state:
            self.shake_t = now
        if self.phase not in ('hidden', 'hiding') and (state, label) == (self.state, self.label):
            return
        self.label = self.fit_label(label)
        self.text_width = self.font.getlength(self.label) / SS
        if self.phase in ('hidden', 'hiding'):
            self.state = state
            self.width_from = self.width if self.phase == 'hiding' else self.h
            self.phase, self.phase_t = 'showing', now
            self.u32.SetWindowPos(self.hwnd, wintypes.HWND(-1), self.pos.x, self.pos.y, self.W, self.Hc, 0x0010 | 0x0040)
            return
        self.state = state
        self.change_t = now
        if self.phase == 'shown':
            self.width_from = self.width

    def schedule_hide(self, delay):
        self.hide_at = time.monotonic() + delay

    def step(self):
        if self.phase == 'hidden':
            return False
        if self.brief and self.desktop_status_visible():
            self.phase = 'hidden'
            self.u32.ShowWindow(self.hwnd, 0)
            return False
        now = time.monotonic()
        if self.hide_at is not None and now >= self.hide_at and self.phase in ('showing', 'shown'):
            self.phase, self.phase_t, self.hide_at = 'hiding', now, None
            self.width_from = self.width
        target = self.target_width()
        if self.phase == 'showing':
            t = min(1.0, (now - self.phase_t) / 0.42)
            e = ease_out_back(t)
            self.width = self.width_from + (target - self.width_from) * e
            self.alpha = min(1.0, t / 0.35)
            if t >= 1:
                self.phase = 'shown'
        elif self.phase == 'shown':
            t = min(1.0, (now - self.change_t) / 0.32)
            self.width = self.width_from + (target - self.width_from) * ease_out_back(t, 0.9)
            self.alpha = 1.0
        elif self.phase == 'hiding':
            t = min(1.0, (now - self.phase_t) / 0.26)
            e = ease_in_cubic(t)
            self.width = self.width_from + (self.h - self.width_from) * e
            self.alpha = 1.0 - e
            if t >= 1:
                self.phase = 'hidden'
                self.u32.ShowWindow(self.hwnd, 0)
                return False
        self.render(now)
        return True

    def render(self, now):
        from PIL import Image, ImageChops, ImageDraw
        s, ss = self.s, SS
        W, H = self.W * ss, self.Hc * ss
        img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        w = max(self.h, self.width) * ss
        h = self.h * ss
        dx = 0
        if self.shake_t is not None:
            st = now - self.shake_t
            if st < 0.45:
                dx = math.sin(st * 42) * 3.2 * s * ss * (1 - st / 0.45)
            else:
                self.shake_t = None
        x0 = (W - w) / 2 + dx
        y0 = 2 * s * ss
        d.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=h / 2, fill=(8, 8, 10, 238),
                            outline=(255, 255, 255, 26), width=max(1, round(s * ss * 0.8)))
        reveal = 0.0
        if self.phase == 'showing':
            reveal = max(0.0, min(1.0, ((now - self.phase_t) - 0.12) / 0.22))
        elif self.phase == 'shown':
            reveal = 1.0
        elif self.phase == 'hiding':
            reveal = max(0.0, 1.0 - (now - self.phase_t) / 0.12)
        if reveal > 0:
            settled = self.phase == 'shown' and now - self.change_t > 0.45
            if settled:
                self._content(d, self.state, x0, y0, h, now, reveal)
            else:
                bx0, bx1 = int(max(0, x0)), int(min(W, x0 + w + 1))
                by0, by1 = int(y0), int(min(H, y0 + h + 1))
                cw, chh = bx1 - bx0, by1 - by0
                content = Image.new('RGBA', (cw, chh), (0, 0, 0, 0))
                cd = ImageDraw.Draw(content)
                self._content(cd, self.state, x0 - bx0, y0 - by0, h, now, reveal)
                inset = 2 * s * ss
                mask = Image.new('L', (cw, chh), 0)
                ImageDraw.Draw(mask).rounded_rectangle([x0 - bx0 + inset, y0 - by0, x0 - bx0 + w - inset, y0 - by0 + h],
                                                       radius=h / 2, fill=255)
                cr, cg, cb, ca = content.split()
                content = Image.merge('RGBA', (cr, cg, cb, ImageChops.multiply(ca, mask)))
                img.alpha_composite(content, (bx0, by0))
        img = img.reduce(ss)
        r, g, b, a = img.split()
        r, g, b = (ImageChops.multiply(c, a) for c in (r, g, b))
        data = Image.merge('RGBA', (b, g, r, a)).tobytes()
        ctypes.memmove(self.bits, data, len(data))
        size = wintypes.SIZE(self.W, self.Hc)
        src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, max(0, min(255, round(255 * self.alpha))), 1)
        self.u32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(self.pos), ctypes.byref(size), self.mem,
                                     ctypes.byref(src), 0, ctypes.byref(blend), 2)

    def _content(self, d, state, x0, y0, h, now, a):
        s, ss = self.s, SS
        alpha = round(255 * a)
        cx = x0 + 16 * s * ss + 6.5 * s * ss
        cy = y0 + h / 2
        r = 6.5 * s * ss
        col = COLORS[state]
        if state == 'working':
            lw = max(1, round(2.2 * s * ss))
            d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col + (round(alpha * 0.22),), width=lw)
            start = (now * 400) % 360
            d.arc([cx - r, cy - r, cx + r, cy + r], start, start + 100, fill=col + (alpha,), width=lw)
        elif state == 'waiting':
            p = 0.5 + 0.5 * math.sin(now * 2 * math.pi / 1.5)
            rr = r * (0.55 + 0.25 * p)
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col + (round(alpha * 0.18 * p),))
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=col + (round(alpha * (0.7 + 0.3 * p)),))
        else:
            rr = r * 0.62
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=col + (alpha,))
        tx = cx + r + 9 * s * ss
        d.text((tx, cy), self.label, font=self.font, fill=(255, 255, 255, alpha), anchor='lm')


def _run(brief):
    island = Island(brief)
    island.u32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    island.u32.FindWindowExW.restype = wintypes.HWND
    island.u32.IsWindowVisible.argtypes = [wintypes.HWND]
    island.u32.IsWindowVisible.restype = wintypes.BOOL
    _ready.set()
    msg = wintypes.MSG()
    next_frame = time.monotonic()
    while True:
        busy = island.phase != 'hidden'
        wait = max(0.0, next_frame - time.monotonic()) if busy else 0.25
        try:
            kind, val = _q.get(timeout=wait) if wait > 0 else _q.get_nowait()
            while True:
                if kind == 'state':
                    island.set_state(*val)
                elif kind == 'hide':
                    island.schedule_hide(val)
                elif kind == 'notice' and not island.desktop_status_visible():
                    island.set_state('working', val)
                    island.schedule_hide(NOTICE_SECONDS)
                kind, val = _q.get_nowait()
        except queue.Empty:
            pass
        while island.u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            island.u32.TranslateMessage(ctypes.byref(msg))
            island.u32.DispatchMessageW(ctypes.byref(msg))
        now = time.monotonic()
        if busy and now < next_frame:
            continue
        next_frame = max(next_frame + 1 / 60, now)
        try:
            island.step()
        except Exception:
            pass


def _start(brief=False):
    global _thread
    if _thread is None:
        _thread = threading.Thread(target=_run, args=(brief,), daemon=True, name='win-fast-island')
        _thread.start()
        _ready.wait(3)


def report(name, label=''):
    if not STATUS_FILE:
        return
    try:
        temporary = STATUS_FILE + '.tmp'
        with open(temporary, 'w', encoding='utf-8') as f:
            json.dump({'state': name, 'label': label, 't': time.time()}, f, ensure_ascii=False)
        os.replace(temporary, STATUS_FILE)
    except OSError:
        pass


def state(name, detail=''):
    if name not in LABELS:
        return
    label = ' '.join(detail.split())[:100] or LABELS[name]
    report(name, label)
    if not ENABLED:
        return
    try:
        _start()
        _q.put(('state', (name, label)))
    except Exception:
        pass


def notice(text):
    label = ' '.join(text.split())[:100]
    if ENABLED and label:
        _start(brief=True)
        _q.put(('notice', label))


def hide(delay=0.6):
    report('idle')
    if ENABLED and _thread is not None:
        _q.put(('hide', delay))


def show(text=''):
    state('working', text)
