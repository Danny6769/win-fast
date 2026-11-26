import ctypes
import json
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

from PIL import Image, ImageGrab

from win_fast import dot

OUT = Path(__file__).parent / 'test-output'
OUT.mkdir(exist_ok=True)
CHOICE = dot.HOME / 'provider.txt'
saved = CHOICE.read_text(encoding='utf-8') if CHOICE.exists() else None
FAKE = """
import json, sys, time
for line in sys.stdin:
    time.sleep(2.5)
    print(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Erledigt.'}]}}), flush=True)
    time.sleep(0.3)
    print(json.dumps({'type': 'result', 'subtype': 'success', 'session_id': 'preview', 'result': 'Erledigt.'}), flush=True)
"""
dot.stream_command = lambda config, resume=None: [sys.executable, '-u', '-c', FAKE]
dot.note = lambda *a: None
dot.log = lambda *a, **k: None
dot.load_session = lambda *a, **k: (None, 0.0)
dot.save_session = lambda *a, **k: None

u = ctypes.windll.user32
u.FindWindowW.restype = wintypes.HWND
u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
u.FindWindowExW.restype = wintypes.HWND
u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
report = {'provider_before': saved}
try:
    if saved and saved.strip() != 'Claude':
        CHOICE.write_text('Claude', encoding='utf-8')
    threading.Thread(target=dot.run, daemon=True).start()
    time.sleep(1.5)
    hwnd = u.FindWindowW(dot.CLASS, None)
    edit = u.FindWindowExW(hwnd, None, 'EDIT', None)
    work = wintypes.RECT()
    u.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)
    s = u.GetDpiForSystem() / 96
    box = (int(work.right - 430 * s), int(work.bottom - 74 * s), work.right, work.bottom)
    capsule = (int(work.right - 29 * s), int(work.bottom - 22 * s))
    circle = (int(work.right - 374 * s), int(work.bottom - 37 * s))
    away = (capsule[0] - int(10 * s), capsule[1] - int(200 * s))
    start = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(start))
    shots = []

    def shot(label):
        shots.append((label, ImageGrab.grab(bbox=box, include_layered_windows=True, all_screens=True)))

    def click():
        u.mouse_event(2, 0, 0, 0, 0)
        u.mouse_event(4, 0, 0, 0, 0)

    u.SetCursorPos(*away)
    time.sleep(0.6)
    shot('zu')
    u.SetCursorPos(*capsule)
    time.sleep(0.12)
    shot('klappt auf')
    time.sleep(0.9)
    shot('offen, Claude')
    u.SetCursorPos(*circle)
    time.sleep(0.2)
    click()
    time.sleep(0.6)
    report['after_first_click'] = CHOICE.read_text(encoding='utf-8').strip() if CHOICE.exists() else None
    shot('offen, Codex')
    click()
    time.sleep(0.6)
    report['after_second_click'] = CHOICE.read_text(encoding='utf-8').strip() if CHOICE.exists() else None
    for ch in 'Test':
        u.PostMessageW(edit, 0x0102, ord(ch), 0)
    time.sleep(0.2)
    u.PostMessageW(edit, 0x0100, 0x0D, 0)
    time.sleep(0.4)
    u.SetCursorPos(*capsule)
    time.sleep(0.9)
    shot('arbeitet, Claude')
    u.SetCursorPos(*away)
    time.sleep(0.6)
    shot('arbeitet, zu')
    time.sleep(3.0)
    u.SetCursorPos(start.x, start.y)
    u.PostMessageW(hwnd, 0x0010, 0, 0)
    time.sleep(0.6)
finally:
    if saved is None:
        CHOICE.unlink(missing_ok=True)
    else:
        CHOICE.write_text(saved, encoding='utf-8')
    report['provider_restored'] = CHOICE.read_text(encoding='utf-8') if CHOICE.exists() else None

w, h = shots[0][1].size
sheet = Image.new('RGB', (w, (h + 6) * len(shots)), (255, 255, 255))
for i, (_, im) in enumerate(shots):
    sheet.paste(im, (0, i * (h + 6)))
sheet.save(OUT / 'provider_circle.png')
report['frames'] = [label for label, _ in shots]
print(json.dumps(report, ensure_ascii=False, indent=1))
