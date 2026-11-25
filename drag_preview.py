import ctypes
import json
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageGrab

from win_fast import actions, cursor, uia

OUT = Path(__file__).parent / 'test-output'
OUT.mkdir(exist_ok=True)
LOG = OUT / 'drag_log.json'
u32 = ctypes.windll.user32
u32.FindWindowW.restype = wintypes.HWND
u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]


def pos():
    pt = wintypes.POINT()
    u32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def run(steps):
    ok, lines, *_ = uia.on_ui_thread(actions.run_steps, steps)
    return ok, lines


uia.on_ui_thread(uia.auto)
LOG.unlink(missing_ok=True)
bed = subprocess.Popen([sys.executable, str(Path(__file__).parent / 'testbed_drag.py'), str(LOG)])
hwnd = None
for _ in range(80):
    hwnd = u32.FindWindowW(None, 'win-fast drag test')
    if hwnd and LOG.exists():
        break
    time.sleep(0.1)
time.sleep(0.6)
run([{'focus': 'win-fast drag test'}])
time.sleep(0.3)
origin = wintypes.POINT(0, 0)
u32.ClientToScreen(hwnd, ctypes.byref(origin))
rect = wintypes.RECT()
u32.GetWindowRect(hwnd, ctypes.byref(rect))
box = (rect.left, rect.top, rect.right, rect.bottom)
home = pos()
frames = []
stop = threading.Event()


def grab():
    while not stop.is_set():
        frames.append(ImageGrab.grab(bbox=box, include_layered_windows=True, all_screens=True))
        time.sleep(0.05)


def at(x, y):
    return [origin.x + x, origin.y + y]


th = threading.Thread(target=grab)
th.start()
ok1, lines1 = run([{'drag': at(130, 200), 'to': at(750, 200)}, {'sleep': 0.4}])
slider_y = 380 + 30 + 48
ok2, lines2 = run([{'drag': at(134, slider_y), 'to': at(560, slider_y)}, {'sleep': 0.4}])
cursor.hide()
time.sleep(1.2)
stop.set()
th.join()
end = pos()
log = json.loads(LOG.read_text(encoding='utf-8'))
bed.terminate()
picks = frames[:: max(1, len(frames) // 6)][:6]
if picks:
    w, h = picks[0].width // 2, picks[0].height // 2
    sheet = Image.new('RGB', (w * 3 + 16, h * 2 + 8), (255, 255, 255))
    for i, im in enumerate(picks):
        sheet.paste(im.resize((w, h)), ((i % 3) * (w + 8), (i // 3) * (h + 8)))
    sheet.save(OUT / 'drag_sheet.png')
print(json.dumps({'steps_ok': ok1 and ok2, 'lines': lines1 + lines2, 'log': log, 'pointer_back': end == home,
                  'box_moved_to_target': bool(log.get('box')) and 650 <= log['box'][0] <= 760, 'slider': log.get('slider')},
                 ensure_ascii=False))
