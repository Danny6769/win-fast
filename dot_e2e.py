import ctypes
import json
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageGrab

ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

TASK = sys.argv[1] if len(sys.argv) > 1 else 'Öffne den Windows-Rechner'
WAIT = float(sys.argv[2]) if len(sys.argv) > 2 else 240
WATCH = sys.argv[3] if len(sys.argv) > 3 else ''
OUT = Path(__file__).parent / 'test-output'
LOG = Path(os.environ['APPDATA']) / 'win-fast' / 'dot' / 'tasks.log'

u32 = ctypes.windll.user32
u32.GetForegroundWindow.restype = wintypes.HWND
u32.FindWindowW.restype = wintypes.HWND
u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]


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


hwnd = u32.FindWindowW('winfast_dot', None)
if not hwnd:
    print(json.dumps({'error': 'dot is not running'}))
    sys.exit(1)
work = wintypes.RECT()
u32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)
s = u32.GetDpiForSystem() / 96
box = (int(work.right - 440 * s), int(work.bottom - 90 * s), work.right, work.bottom)
dot_xy = (int(work.right - 23 * s), int(work.bottom - 23 * s))
away = (dot_xy[0] - int(300 * s), dot_xy[1] - int(300 * s))
start = wintypes.POINT()
u32.GetCursorPos(ctypes.byref(start))
lines_before = len(LOG.read_text(encoding='utf-8').splitlines()) if LOG.exists() else 0
shots = []
report = {'task': TASK}


def shot():
    shots.append(ImageGrab.grab(bbox=box, include_layered_windows=True, all_screens=True))


u32.SetCursorPos(*dot_xy)
deadline = time.monotonic() + 2.0
while time.monotonic() < deadline and u32.GetForegroundWindow() != hwnd:
    time.sleep(0.05)
report['focus_after_hover'] = u32.GetForegroundWindow() == hwnd
if not report['focus_after_hover']:
    u32.SetCursorPos(start.x, start.y)
    print(json.dumps(report, ensure_ascii=False))
    sys.exit(1)
time.sleep(0.4)
for ch in TASK:
    if u32.GetForegroundWindow() != hwnd:
        break
    send(scan=ord(ch), flags=4)
    time.sleep(0.015)
time.sleep(0.3)
shot()
t0 = time.monotonic()
if u32.GetForegroundWindow() == hwnd:
    send(vk=0x0D)
u32.SetCursorPos(*away)
result = None
while time.monotonic() - t0 < WAIT:
    if WATCH and 'window_seconds' not in report and u32.FindWindowW(None, WATCH):
        report['window_seconds'] = round(time.monotonic() - t0, 1)
    lines = LOG.read_text(encoding='utf-8').splitlines() if LOG.exists() else []
    if len(lines) > lines_before:
        result = lines[-1].split('\t')
        break
    time.sleep(0.1)
report['seconds'] = round(time.monotonic() - t0, 1)
report['log'] = result
time.sleep(0.8)
shot()
u32.SetCursorPos(start.x, start.y)
w, h = shots[0].size
sheet = Image.new('RGB', (w, h * len(shots)), (0, 0, 0))
for i, im in enumerate(shots):
    sheet.paste(im, (0, i * h))
OUT.mkdir(exist_ok=True)
sheet.save(OUT / 'dot_e2e.png')
print(json.dumps(report, ensure_ascii=False))
