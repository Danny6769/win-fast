import ctypes
import json
import threading
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageGrab

from win_fast import actions, cursor, uia

OUT = Path(__file__).parent / 'test-output'
u32 = ctypes.windll.user32
frames = []
track = []
stop = threading.Event()
box = [None]


def pos():
    pt = wintypes.POINT()
    u32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def grab():
    while not stop.is_set():
        t = time.perf_counter()
        track.append(pos())
        if box[0]:
            frames.append(ImageGrab.grab(bbox=box[0], include_layered_windows=True, all_screens=True))
        time.sleep(max(0, 1 / 25 - (time.perf_counter() - t)))


def one(*names):
    return [{'name': n, 'type': 'Button', 'window': '$new'} for n in names]


def run(steps):
    ok, lines, _, _, _ = uia.on_ui_thread(actions.run_steps, steps)
    return ok, lines


def window_box():
    root = uia.resolve_window('$new')
    r = root.BoundingRectangle
    return r.left - 20, r.top - 20, r.right + 90, r.bottom + 60


restores = []
_set = actions.set_pointer


def traced_set(p):
    _set(p)
    restores.append((tuple(p), pos()))


actions.set_pointer = traced_set
uia.on_ui_thread(uia.auto)
home = pos()
ok1, lines1 = run([{'run': 'calc'}, {'wait_for': {'type': 'Button', 'window': '$new', 'timeout': 15}}, {'sleep': 0.8}])
found = uia.on_ui_thread(window_box)
if not ok1 or not isinstance(found, tuple):
    print(json.dumps({'error': 'calculator window not found', 'lines': lines1, 'box': str(found)}, ensure_ascii=False))
    raise SystemExit(1)
box[0] = found
th = threading.Thread(target=grab)
th.start()
ok2, lines2 = run([{'click': one('Sieben', 'Seven')}, {'sleep': 0.25},
                   {'click': one('Multiplizieren mit', 'Multiply by')}, {'sleep': 0.25},
                   {'click': one('Sechs', 'Six')}, {'sleep': 0.25},
                   {'invoke': one('Gleich', 'Equals')}, {'sleep': 0.5}])
cursor.hide()
time.sleep(1.4)
stop.set()
th.join()
ok3, lines3 = run([{'wait_for': [{'name': '42', 'window': '$new', 'timeout': 3}]}])
end = pos()
run([{'focus': '$new'}, {'key': 'alt+f4'}])

moved = sorted({p for p in track if p != home})
OUT.mkdir(exist_ok=True)
picks = [frames[i] for i in range(0, len(frames), max(1, len(frames) // 8))][:8]
if picks:
    scale = 0.5
    w, h = int(picks[0].width * scale), int(picks[0].height * scale)
    sheet = Image.new('RGB', (w * 4, h * 2), (0, 0, 0))
    for i, im in enumerate(picks):
        sheet.paste(im.resize((w, h)), ((i % 4) * w, (i // 4) * h))
    sheet.save(OUT / 'cursor_sheet.png')
print(json.dumps({'steps_ok': ok1 and ok2, 'result_42': ok3, 'home': home, 'end': end, 'pointer_back': end == home,
                  'restores': restores, 'restores_exact': all(a == b for a, b in restores),
                  'samples': len(track), 'samples_away_from_home': len([p for p in track if p != home]),
                  'away_positions': moved[:6], 'lines': lines2 + lines3}, ensure_ascii=False))
