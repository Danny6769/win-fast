import ctypes
import time
from ctypes import wintypes

from . import cursor, uia
from .uia import UIError

OPENED = []
FRESH = 20 * 60
GAP = 0


def remember(handle):
    handle = int(handle)
    OPENED[:] = [(h, t) for h, t in OPENED if h != handle] + [(handle, time.monotonic())]


def recent():
    now = time.monotonic()
    return [h for h, t in OPENED if now - t < FRESH]


def slots(n, work):
    left, top, right, bottom = work
    w, h = right - left, bottom - top
    if n <= 1:
        return [work]
    if n == 2:
        half = w // 2
        return [(left, top, left + half, bottom), (left + half, top, right, bottom)]
    if n == 3:
        half, mid = w // 2, h // 2
        return [(left, top, left + half, bottom), (left + half, top, right, top + mid),
                (left + half, top + mid, right, bottom)]
    cols = 2 if n == 4 else 3
    rows = -(-n // cols)
    cw, ch = w // cols, h // rows
    return [(left + (i % cols) * cw, top + (i // cols) * ch, left + (i % cols + 1) * cw, top + (i // cols + 1) * ch)
            for i in range(n)]


def frame_margins(handle):
    u32 = ctypes.windll.user32
    outer = wintypes.RECT()
    inner = wintypes.RECT()
    if not u32.GetWindowRect(wintypes.HWND(handle), ctypes.byref(outer)):
        return 0, 0, 0, 0
    try:
        ok = ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(handle), 9, ctypes.byref(inner),
                                                        ctypes.sizeof(inner)) == 0
    except Exception:
        ok = False
    if not ok:
        return 0, 0, 0, 0
    return inner.left - outer.left, inner.top - outer.top, outer.right - inner.right, outer.bottom - inner.bottom


def outer_rect(rect, margins):
    left, top, right, bottom = rect
    ml, mt, mr, mb = margins
    return left - ml, top - mt, right - left + ml + mr, bottom - top + mt + mb


def place(handle, rect, alone=False):
    u32 = ctypes.windll.user32
    hwnd = wintypes.HWND(handle)
    if alone:
        u32.ShowWindow(hwnd, 3)
        return
    if u32.IsIconic(hwnd) or u32.IsZoomed(hwnd):
        u32.ShowWindow(hwnd, 9)
    x, y, w, h = outer_rect(rect, frame_margins(handle))
    u32.SetWindowPos(hwnd, None, x, y, w, h, 0x0004 | 0x0010 | 0x0040)


def close(handle, wait=1.5):
    u32 = ctypes.windll.user32
    hwnd = wintypes.HWND(handle)
    if not u32.IsWindow(hwnd):
        return 'gone'
    before = {w[0] for w in uia._top_windows()}
    u32.PostMessageW(hwnd, 0x0010, 0, 0)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if not u32.IsWindow(hwnd) or not u32.IsWindowVisible(hwnd):
            return 'closed'
        time.sleep(0.05)
    asked = [w[0] for w in uia._top_windows() if w[0] not in before and w[1]]
    for dialog in asked:
        u32.PostMessageW(wintypes.HWND(dialog), 0x0010, 0, 0)
    return 'left open (it asks to save)' if asked else 'left open'


def handle_of(window):
    return int(uia.resolve_window(str(window)).NativeWindowHandle)


def tidy(keep, close_opened=True):
    if not isinstance(keep, list):
        raise UIError('keep must be a list of windows (title substring, hwnd or "pid:N")')
    kept = []
    for window in keep:
        handle = handle_of(window)
        if handle not in kept:
            kept.append(handle)
    lines = []
    if close_opened:
        for handle in recent():
            if handle in kept or uia.own_overlay(handle):
                continue
            title = window_title(handle)
            state = close(handle)
            if state != 'gone':
                lines.append(f'{state}: "{uia.clean(title, 60)}"')
    OPENED.clear()
    if kept:
        from .actions import work_area
        areas = slots(len(kept), work_area(kept[0]))
        for handle, rect in zip(kept, areas):
            place(handle, rect, alone=len(kept) == 1)
        for handle in reversed(kept):
            try:
                uia.focus_window(str(handle))
            except UIError:
                pass
        for handle in kept:
            r = wintypes.RECT()
            if ctypes.windll.user32.GetWindowRect(wintypes.HWND(handle), ctypes.byref(r)):
                cursor.mark((r.left, r.top, r.right, r.bottom), 'Fertig', 0.5)
        names = ', '.join(f'"{uia.clean(window_title(h), 40)}"' for h in kept)
        lines.append(('maximized ' if len(kept) == 1 else f'arranged {len(kept)} side by side: ') + names)
    return '\n'.join(lines) or 'nothing to tidy'


def window_title(handle):
    buf = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetWindowTextW(wintypes.HWND(handle), buf, 256)
    return buf.value
