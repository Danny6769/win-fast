import base64
import ctypes
import io
import os
import threading
import time
from collections import deque
from ctypes import wintypes

from PIL import Image, ImageGrab

from . import uia


def foreground():
    u32 = ctypes.windll.user32
    u32.GetForegroundWindow.restype = wintypes.HWND
    handle = u32.GetForegroundWindow()
    if not handle or uia.own_overlay(handle):
        return None
    title = ctypes.create_unicode_buffer(1024)
    u32.GetWindowTextW(wintypes.HWND(handle), title, len(title))
    pid = wintypes.DWORD()
    u32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(pid))
    return title.value, uia.process_exe(pid.value)


def grab():
    image = ImageGrab.grab()
    factor = max(image.size) // 1280
    if factor > 1:
        image = image.reduce(factor)
    image.thumbnail((1280, 1280), Image.Resampling.BILINEAR)
    with io.BytesIO() as buf:
        image.convert('RGB').save(buf, 'JPEG', quality=70)
        return buf.getvalue()


class Ambient:
    def __init__(self):
        self.changes = deque(maxlen=12)
        self.image = None
        self.image_t = 0.0
        self.lock = threading.Lock()
        self.refresh = threading.Event()
        self.ready = threading.Event()
        self.stopped = threading.Event()

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name='win-fast-ambient').start()

    def stop(self):
        self.stopped.set()
        self.refresh.set()

    def record(self):
        active = foreground()
        if active:
            with self.lock:
                if not self.changes or self.changes[-1][1:] != active:
                    self.changes.append((time.time(), *active))

    def tick(self):
        try:
            self.record()
            captured = time.monotonic()
            image = grab()
            with self.lock:
                self.image, self.image_t = image, captured
        except Exception:
            pass
        finally:
            self.ready.set()

    def _loop(self):
        while not self.stopped.is_set():
            self.refresh.clear()
            self.tick()
            self.refresh.wait(5)

    def snapshot(self):
        try:
            self.record()
        except Exception:
            pass
        if time.monotonic() - self.image_t > 1.5:
            self.ready.clear()
            self.refresh.set()
            self.ready.wait(0.08)
        with self.lock:
            changes, image = list(self.changes), self.image
        recent = [f"{time.strftime('%H:%M', time.localtime(t))} {process} - {title!r}"
                  for t, title, process in changes]
        context = ('Kontext (automatisch): zuletzt aktiv: ' + '; '.join(recent)
                   + '; jetzt: ' + recent[-1]) if recent else ''
        return context, image


def enabled():
    return os.environ.get('WIN_FAST_DOT_AMBIENT', '1') != '0'


def image_block(image):
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg',
                                       'data': base64.b64encode(image).decode('ascii')}}
