import ctypes
import json
import math
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PIL import ImageGrab

from win_fast import actions, cursor, uia

OUT = Path(__file__).parent / 'test-output'
OUT.mkdir(exist_ok=True)
LOG = OUT / 'path_log.json'
u32 = ctypes.windll.user32
u32.FindWindowW.restype = wintypes.HWND
u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]


def pos():
    pt = wintypes.POINT()
    u32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def run(steps):
    t0 = time.perf_counter()
    ok, lines, *_ = uia.on_ui_thread(actions.run_steps, steps)
    return ok, lines, round(time.perf_counter() - t0, 2)


def heart(cx, cy, size, count):
    pts = []
    for i in range(count + 1):
        t = 2 * math.pi * i / count
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append([round(cx + x * size / 32, 1), round(cy - y * size / 32, 1)])
    return pts


def read_log():
    for _ in range(40):
        try:
            return json.loads(LOG.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            time.sleep(0.05)
    return {}


def judge(log, sent):
    pts = log.get('points') or []
    gaps = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])]
    turns = []
    for a, b, c in zip(pts, pts[1:], pts[2:]):
        v1, v2 = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        n = math.hypot(*v1) * math.hypot(*v2)
        if n > 4:
            turns.append(abs(math.degrees(math.atan2(v1[0] * v2[1] - v1[1] * v2[0], v1[0] * v2[0] + v1[1] * v2[1]))))
    return {'presses': log.get('presses'), 'releases': log.get('releases'), 'sent_moves': sent,
            'received_points': len(pts), 'longest_gap_px': round(max(gaps), 1) if gaps else None,
            'sharp_turns_over_45_deg': sum(1 for t in turns if t > 45)}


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
home = pos()
report = {}

full = heart(origin.x + 300, origin.y + 190, 300, 160)
ok, lines, seconds = run([{'path': full, 'step': 6}])
time.sleep(0.3)
report['heart_160_points'] = dict(judge(read_log(), lines[0]), ok=ok, seconds=seconds, pointer_back=pos() == home)

few = heart(origin.x + 640, origin.y + 190, 260, 14)[:-1]
ok, lines, seconds = run([{'path': few, 'smooth': True, 'closed': True, 'step': 5}])
time.sleep(0.3)
report['heart_14_points_smooth'] = dict(judge(read_log(), lines[0]), ok=ok, seconds=seconds, pointer_back=pos() == home)

cursor.hide(0.05)
time.sleep(0.5)
ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom), include_layered_windows=True,
               all_screens=True).save(OUT / 'path_heart.png')
bed.terminate()
print(json.dumps(report, ensure_ascii=False, indent=1))
