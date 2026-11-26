import ctypes
import json
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageGrab

ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

from win_fast import dot

OUT = Path(__file__).parent / 'test-output'
ANSWER = ('Der Rechner ist offen und zeigt 144. Ich habe 12 mal 12 ueber die Tasten eingegeben und das Ergebnis '
          'abgelesen. Soll ich das Fenster wieder schliessen oder weiterrechnen?')
FAKE = f"""
import json, sys, time
for line in sys.stdin:
    time.sleep(2.0)
    print(json.dumps({{'type': 'assistant', 'message': {{'content': [{{'type': 'text', 'text': {ANSWER!r}}}]}}}}), flush=True)
    time.sleep(1.5)
    print(json.dumps({{'type': 'result', 'subtype': 'success', 'session_id': 'preview', 'result': {ANSWER!r}}}), flush=True)
"""
dot.stream_command = lambda config, resume=None: [sys.executable, '-u', '-c', FAKE]
dot.log = lambda *a: None
dot.note = lambda *a: None
dot.save_session = lambda *a: None
dot.load_session = lambda *a: (None, 0.0)

u32 = ctypes.windll.user32
u32.GetForegroundWindow.restype = wintypes.HWND
u32.FindWindowW.restype = wintypes.HWND
u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u32.FindWindowExW.restype = wintypes.HWND
u32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD), ('dwFlags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


class INPUTUNION(ctypes.Union):
    _fields_ = [('ki', KEYBDINPUT), ('pad', ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [('type', wintypes.DWORD), ('u', INPUTUNION)]


def send(vk=0, scan=0, flags=0):
    for up in (0, 2):
        inp = INPUT(1, INPUTUNION(ki=KEYBDINPUT(vk, scan, flags | up, 0, 0)))
        u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def type_text(text):
    for ch in text:
        if u32.GetForegroundWindow() == hwnd:
            send(scan=ord(ch), flags=4)
        else:
            u32.PostMessageW(u32.FindWindowExW(hwnd, None, 'EDIT', None), 0x0102, ord(ch), 0)
        time.sleep(0.02)


def enter():
    if u32.GetForegroundWindow() == hwnd:
        send(vk=0x0D)
    else:
        u32.PostMessageW(u32.FindWindowExW(hwnd, None, 'EDIT', None), 0x0100, 0x0D, 0)


trace = []
t_start = time.monotonic()
_tick = dot.Dot.tick
_activate = dot.Dot._activate
_last = [None]


def window_name(h):
    buf = ctypes.create_unicode_buffer(80)
    u32.GetClassNameW(wintypes.HWND(h), buf, 80)
    return buf.value


def traced_tick(self):
    _tick(self)
    state = (self.target, self.focused, self.blocked, self.suppress, bool(self.field.text), self.hover_t is not None)
    if state != _last[0]:
        _last[0] = state
        trace.append((round(time.monotonic() - t_start, 2),) + state)


def traced_activate(self):
    fg = u32.GetForegroundWindow()
    _activate(self)
    now_fg = u32.GetForegroundWindow()
    trace.append((round(time.monotonic() - t_start, 2), 'activate', window_name(fg) if fg else None, now_fg == self.hwnd))


dot.Dot.tick = traced_tick
dot.Dot._activate = traced_activate
threading.Thread(target=dot.run, daemon=True).start()
time.sleep(1.2)
hwnd = u32.FindWindowW(dot.CLASS, None)
work = wintypes.RECT()
u32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)
s = u32.GetDpiForSystem() / 96
box = (int(work.right - 440 * s), int(work.bottom - 220 * s), work.right, work.bottom)
dot_xy = (int(work.right - 23 * s), int(work.bottom - 23 * s))
start = wintypes.POINT()
u32.GetCursorPos(ctypes.byref(start))
before = u32.GetForegroundWindow()
shots = []
report = {}


def shot(name):
    shots.append((name, ImageGrab.grab(bbox=box, include_layered_windows=True, all_screens=True)))


u32.SetCursorPos(dot_xy[0] - int(300 * s), dot_xy[1] - int(300 * s))
time.sleep(0.5)
shot('1 idle')
u32.SetCursorPos(*dot_xy)
time.sleep(0.9)
report['focus_after_hover'] = u32.GetForegroundWindow() == hwnd
shot('2 hover')
type_text('Öffne den Rechner und rechne 12 mal 12')
time.sleep(0.35)
shot('3 typed')
enter()
time.sleep(0.6)
report['focus_returned_after_enter'] = u32.GetForegroundWindow() == before
shot('4 working collapsed')
u32.SetCursorPos(dot_xy[0] - int(300 * s), dot_xy[1] - int(300 * s))
time.sleep(0.3)
u32.SetCursorPos(*dot_xy)
time.sleep(0.9)
shot('5 working hover')
u32.SetCursorPos(dot_xy[0] - int(300 * s), dot_xy[1] - int(300 * s))
time.sleep(2.6)
shot('6 answer bubble')
time.sleep(14.5)
shot('7 collapsed')
u32.SetCursorPos(*dot_xy)
time.sleep(1.0)
shot('8 hover shows last answer')
u32.SetCursorPos(start.x, start.y)
u32.PostMessageW(hwnd, 0x0010, 0, 0)
time.sleep(0.4)

w, h = shots[0][1].size
sheet = Image.new('RGB', (w, h * len(shots)), (0, 0, 0))
for i, (_, im) in enumerate(shots):
    sheet.paste(im, (0, i * h))
OUT.mkdir(exist_ok=True)
sheet.save(OUT / 'dot_sheet.png')
report['frames'] = [name for name, _ in shots]
report['trace'] = trace
print(json.dumps(report, ensure_ascii=False))
