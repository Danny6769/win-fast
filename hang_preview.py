import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
u = ctypes.windll.user32
u.FindWindowW.restype = wintypes.HWND
u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
u.GetForegroundWindow.restype = wintypes.HWND
u.IsHungAppWindow.argtypes = [wintypes.HWND]
u.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT,
                                  wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
BED = """
import ctypes, time, tkinter as tk
ctypes.windll.user32.DisableProcessWindowsGhosting()
root = tk.Tk()
root.title('win-fast hang test')
root.geometry('520x260+300+240')
tk.Label(root, text='Dieses Fenster haengt absichtlich.', font=('Segoe UI', 14)).pack(expand=True)
root.after(1500, lambda: time.sleep(45))
root.lift()
root.focus_force()
root.mainloop()
"""
LOG = Path(os.environ['APPDATA']) / 'win-fast' / 'dot' / 'dot.log'


def alive(hwnd):
    out = ctypes.c_size_t()
    return bool(u.SendMessageTimeoutW(hwnd, 0, 0, 0, 0x0002, 1500, ctypes.byref(out)))


dot = u.FindWindowW('winfast_dot', None)
if not dot:
    print(json.dumps({'error': 'dot is not running'}))
    sys.exit(1)
before = len(LOG.read_text(encoding='utf-8', errors='replace').splitlines()) if LOG.exists() else 0
bed = subprocess.Popen([sys.executable, '-c', BED])
hwnd = None
for _ in range(60):
    hwnd = u.FindWindowW(None, 'win-fast hang test')
    if hwnd:
        break
    time.sleep(0.1)
time.sleep(1.0)
u.SetForegroundWindow(hwnd)
report = {}
deadline = time.monotonic() + 15
while time.monotonic() < deadline and not u.IsHungAppWindow(hwnd):
    time.sleep(0.5)
report['test_window_hung'] = bool(u.IsHungAppWindow(hwnd))
report['test_window_foreground'] = u.GetForegroundWindow() == hwnd
work = wintypes.RECT()
u.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)
s = u.GetDpiForSystem() / 96
start = wintypes.POINT()
u.GetCursorPos(ctypes.byref(start))
u.SetCursorPos(int(work.right - 29 * s), int(work.bottom - 22 * s))
time.sleep(3.0)
report['dot_responds_after_hover'] = alive(dot)
report['dot_marked_hung'] = bool(u.IsHungAppWindow(dot))
report['dot_has_focus'] = u.GetForegroundWindow() == dot
u.SetCursorPos(start.x, start.y)
bed.kill()
time.sleep(2.5)
report['dot_responds_after_test_window_closed'] = alive(dot)
lines = LOG.read_text(encoding='utf-8', errors='replace').splitlines()[before:]
report['log'] = [line[20:110] for line in lines if 'activate' in line or 'self click' in line or 'focus gained' in line][-5:]
print(json.dumps(report, ensure_ascii=False, indent=1))
