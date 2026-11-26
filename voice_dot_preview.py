import ctypes
import json
import sys
import threading
import time
import wave
from ctypes import wintypes
from pathlib import Path

ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

from PIL import Image, ImageGrab

from win_fast import dot, voice

OUT = Path(__file__).parent / 'test-output'
OUT.mkdir(exist_ok=True)
report = {}

rec = voice.Recorder()
try:
    rec.start()
    time.sleep(1.5)
    pcm = rec.stop()
    report['real_mic'] = {'seconds': round(len(pcm) / 32000, 2), 'level_rms': round(voice.level(pcm), 5)}
except OSError as exc:
    report['real_mic'] = {'error': str(exc)}

with wave.open(sys.argv[1]) as w:
    SAMPLE = w.readframes(w.getnframes())


class FakeRecorder:
    def __init__(self, on_limit=None):
        self.running = False
        self.level = 0.0

    def start(self):
        self.running = True
        self.t0 = time.monotonic()

    @property
    def level(self):
        return 0.04 if self.running else 0.0

    @level.setter
    def level(self, value):
        pass

    def stop(self):
        self.running = False
        return SAMPLE


FAKE = "import sys\nfor line in sys.stdin:\n    pass\n"
dot.stream_command = lambda config, resume=None: [sys.executable, '-u', '-c', FAKE]
dot.note = lambda *a: None
dot.log = lambda *a: None
dot.load_session = lambda *a: (None, 0.0)
dot.save_session = lambda *a, **k: None
dot.voice.Recorder = FakeRecorder
dot.VOICE = True

u = ctypes.windll.user32
u.FindWindowW.restype = wintypes.HWND
u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
u.FindWindowExW.restype = wintypes.HWND
u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPWSTR]
u.GetForegroundWindow.restype = wintypes.HWND
threading.Thread(target=dot.run, daemon=True).start()
time.sleep(1.5)
hwnd = u.FindWindowW(dot.CLASS, None)
edit = u.FindWindowExW(hwnd, None, 'EDIT', None)
work = wintypes.RECT()
u.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)
s = u.GetDpiForSystem() / 96
box = (int(work.right - 430 * s), int(work.bottom - 74 * s), work.right, work.bottom)
mic = (int(work.right - (16 + 26) * s), int(work.bottom - (16 + 21) * s))
start = wintypes.POINT()
u.GetCursorPos(ctypes.byref(start))
shots = []


def shot():
    shots.append(ImageGrab.grab(bbox=box, include_layered_windows=True, all_screens=True))


def click():
    u.mouse_event(2, 0, 0, 0, 0)
    u.mouse_event(4, 0, 0, 0, 0)


def text():
    buf = ctypes.create_unicode_buffer(500)
    u.SendMessageW(edit, 0x000D, 500, buf)
    return buf.value


u.SetCursorPos(*mic)
time.sleep(1.0)
report['focus'] = u.GetForegroundWindow() == hwnd
for ch in 'Bitte':
    u.PostMessageW(edit, 0x0102, ord(ch), 0)
time.sleep(0.3)
click()
time.sleep(0.6)
shot()
t0 = time.monotonic()
click()
time.sleep(0.15)
shot()
while time.monotonic() - t0 < 20 and 'Rechner' not in text():
    time.sleep(0.05)
report['seconds_until_text'] = round(time.monotonic() - t0, 2)
report['text'] = text()
time.sleep(0.4)
shot()
u.PostMessageW(edit, 0x0100, 0x1B, 0)
u.SetCursorPos(start.x, start.y)
time.sleep(0.3)
u.PostMessageW(hwnd, 0x0010, 0, 0)
time.sleep(0.5)
w, h = shots[0].size
sheet = Image.new('RGB', (w, (h + 6) * len(shots)), (255, 255, 255))
for i, im in enumerate(shots):
    sheet.paste(im, (0, i * (h + 6)))
sheet.save(OUT / 'voice_dot.png')
print(json.dumps(report, ensure_ascii=False, indent=1))
