import ctypes
import json
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageGrab

ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
u = ctypes.windll.user32
u.GetForegroundWindow.restype = wintypes.HWND
u.FindWindowW.restype = wintypes.HWND
u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
u.FindWindowExW.restype = wintypes.HWND
u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR]
u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
OUT = Path(__file__).parent / 'test-output'


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD), ('dwFlags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG), ('mouseData', wintypes.DWORD),
                ('dwFlags', wintypes.DWORD), ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


class UNION(ctypes.Union):
    _fields_ = [('ki', KEYBDINPUT), ('mi', MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [('type', wintypes.DWORD), ('u', UNION)]


def key(vk):
    for up in (0, 2):
        i = INPUT(type=1)
        i.u.ki = KEYBDINPUT(vk, 0, up, 0, 0)
        u.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))
    time.sleep(0.04)


def click():
    for flag in (2, 4):
        i = INPUT(type=0)
        i.u.mi = MOUSEINPUT(0, 0, 0, flag, 0, 0)
        u.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))
    time.sleep(0.05)


def text_of(h):
    buf = ctypes.create_unicode_buffer(400)
    u.GetWindowTextW(h, buf, 400)
    return buf.value


def edit_text(h):
    buf = ctypes.create_unicode_buffer(400)
    u.SendMessageW(h, 0x000D, 400, buf)
    return buf.value


def windows():
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(h, _):
        if u.IsWindowVisible(h):
            c = ctypes.create_unicode_buffer(80)
            u.GetClassNameW(h, c, 80)
            found.append((int(h), c.value, text_of(h)[:40]))
        return True

    u.EnumWindows(proc(cb), 0)
    return found


dot = u.FindWindowW('winfast_dot', None)
if not dot:
    print(json.dumps({'error': 'dot is not running'}))
    sys.exit(1)
edit = u.FindWindowExW(dot, None, 'EDIT', None)
work = wintypes.RECT()
u.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)
s = u.GetDpiForSystem() / 96
box = (int(work.right - 430 * s), int(work.bottom - 74 * s), work.right, work.bottom)
start = wintypes.POINT()
u.GetCursorPos(ctypes.byref(start))
report = {'edit_child_found': bool(edit)}
shots = []


def shot():
    shots.append(ImageGrab.grab(bbox=box, include_layered_windows=True, all_screens=True))


u.SetCursorPos(int(work.right - 29 * s), int(work.bottom - 22 * s))
deadline = time.monotonic() + 2
while time.monotonic() < deadline and u.GetForegroundWindow() != dot:
    time.sleep(0.05)
report['focus_after_hover'] = u.GetForegroundWindow() == dot
time.sleep(0.5)
if report['focus_after_hover']:
    for vk in (0x48, 0x41, 0x4C, 0x4C, 0x4F):
        key(vk)
    time.sleep(0.3)
    report['typed_text'] = edit_text(edit)
    shot()
    u.SendMessageW(edit, 0x000C, 0, 'hallo das kam wie beim Diktieren von aussen')
    time.sleep(0.4)
    report['text_set_from_outside'] = edit_text(edit)
    shot()
    before = {w[0] for w in windows()}
    u.SetCursorPos(int(work.right - (16 + 26) * s), int(work.bottom - (16 + 21) * s))
    time.sleep(0.3)
    click()
    time.sleep(2.5)
    new = [w for w in windows() if w[0] not in before]
    report['new_windows_after_mic_click'] = [w[1:] for w in new][:5]
    report['dot_still_open_and_focused'] = u.GetForegroundWindow() == dot
    full = ImageGrab.grab(include_layered_windows=True, all_screens=False)
    full.resize((full.width // 3, full.height // 3)).save(OUT / 'voice_screen.png')
    shot()
    key(0x1B)
    time.sleep(0.4)
    u.SendMessageW(edit, 0x000C, 0, '')
    if u.GetForegroundWindow() != dot:
        u.SetCursorPos(int(work.right - 60 * s), int(work.bottom - (16 + 21) * s))
        time.sleep(0.3)
    key(0x1B)
u.SetCursorPos(start.x, start.y)
if shots:
    w, h = shots[0].size
    sheet = Image.new('RGB', (w, (h + 6) * len(shots)), (255, 255, 255))
    for i, im in enumerate(shots):
        sheet.paste(im, (0, i * (h + 6)))
    sheet.save(OUT / 'voice_sheet.png')
print(json.dumps(report, ensure_ascii=False, indent=1))
