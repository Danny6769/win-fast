import ctypes
import threading
import time
from pathlib import Path

from PIL import Image, ImageGrab

from win_fast import overlay

OUT = Path(__file__).parent / 'test-output'
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
sw = ctypes.windll.user32.GetSystemMetrics(0)
box = (sw // 2 - 330, 0, sw // 2 + 330, 110)
frames = []
stop = threading.Event()


def grab():
    while not stop.is_set():
        t = time.perf_counter()
        frames.append((time.perf_counter(), ImageGrab.grab(bbox=box, all_screens=True)))
        time.sleep(max(0, 1 / 30 - (time.perf_counter() - t)))


overlay.state('working')
time.sleep(0.3)
th = threading.Thread(target=grab)
t0 = time.perf_counter()
th.start()
time.sleep(1.6)
overlay.state('waiting')
time.sleep(1.8)
overlay.state('working')
time.sleep(1.2)
overlay.state('error')
overlay.hide(1.8)
time.sleep(2.6)
stop.set()
th.join()

imgs = [f for _, f in frames]
dur = int(1000 * (frames[-1][0] - frames[0][0]) / max(1, len(frames) - 1))
imgs[0].save(OUT / 'island.gif', save_all=True, append_images=imgs[1:], duration=dur, loop=0)
picks = [0.1, 0.9, 1.7, 2.1, 3.2, 3.6, 4.6, 4.75, 5.9, 6.15]
sheet = Image.new('RGB', (box[2] - box[0], (box[3] - box[1]) * len(picks)), 'white')
for i, p in enumerate(picks):
    f = min(frames, key=lambda fr: abs(fr[0] - t0 - p))[1]
    sheet.paste(f, (0, i * (box[3] - box[1])))
sheet.save(OUT / 'island_sheet.png')
print(len(frames), 'frames, avg', dur, 'ms')
