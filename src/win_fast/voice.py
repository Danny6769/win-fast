import ctypes
import importlib.util
import os
import threading
import time
from ctypes import wintypes
from pathlib import Path

RATE = 16000
CHUNK = 0.1
MAX_SECONDS = float(os.environ.get('WIN_FAST_VOICE_MAX', '28'))
LANGUAGE = os.environ.get('WIN_FAST_VOICE_LANG', 'de')
MODEL_NAME = 'onnx-community/whisper-small'
MODEL_DIR = Path(os.environ.get('WIN_FAST_VOICE_MODEL') or
                 Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'win-fast' / 'models' / 'whisper-small')
SILENT = 0.0003


def available():
    return importlib.util.find_spec('onnx_asr') is not None and (MODEL_DIR / 'config.json').is_file()


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [('wFormatTag', wintypes.WORD), ('nChannels', wintypes.WORD), ('nSamplesPerSec', wintypes.DWORD),
                ('nAvgBytesPerSec', wintypes.DWORD), ('nBlockAlign', wintypes.WORD), ('wBitsPerSample', wintypes.WORD),
                ('cbSize', wintypes.WORD)]


class WAVEHDR(ctypes.Structure):
    pass


WAVEHDR._fields_ = [('lpData', ctypes.c_void_p), ('dwBufferLength', wintypes.DWORD), ('dwBytesRecorded', wintypes.DWORD),
                    ('dwUser', ctypes.c_size_t), ('dwFlags', wintypes.DWORD), ('dwLoops', wintypes.DWORD),
                    ('lpNext', ctypes.POINTER(WAVEHDR)), ('reserved', ctypes.c_size_t)]


def _winmm():
    w = ctypes.WinDLL('winmm')
    H = wintypes.HANDLE
    w.waveInOpen.argtypes = [ctypes.POINTER(H), wintypes.UINT, ctypes.POINTER(WAVEFORMATEX), ctypes.c_size_t,
                             ctypes.c_size_t, wintypes.DWORD]
    for name in ('waveInPrepareHeader', 'waveInUnprepareHeader', 'waveInAddBuffer'):
        getattr(w, name).argtypes = [H, ctypes.POINTER(WAVEHDR), wintypes.UINT]
    for name in ('waveInStart', 'waveInStop', 'waveInReset', 'waveInClose'):
        getattr(w, name).argtypes = [H]
    w.waveInGetNumDevs.restype = wintypes.UINT
    return w


def level(pcm):
    if not pcm:
        return 0.0
    import array
    a = array.array('h', pcm[len(pcm) - (len(pcm) // 2) * 2:] if len(pcm) % 2 else pcm)
    if not a:
        return 0.0
    step = max(1, len(a) // 400)
    picked = a[::step]
    return (sum(v * v for v in picked) / len(picked)) ** 0.5 / 32768


class Recorder:
    def __init__(self, on_limit=None):
        self.on_limit = on_limit
        self.handle = None
        self.chunks = []
        self.level = 0.0
        self.ready = False
        self.running = False
        self.started = 0.0
        self._thread = None
        self._lock = threading.Lock()

    def start(self):
        w = _winmm()
        if not w.waveInGetNumDevs():
            raise OSError('kein Mikrofon gefunden')
        fmt = WAVEFORMATEX(1, 1, RATE, RATE * 2, 2, 16, 0)
        handle = wintypes.HANDLE()
        rc = w.waveInOpen(ctypes.byref(handle), 0xFFFFFFFF, ctypes.byref(fmt), 0, 0, 0)
        if rc:
            raise OSError(f'Mikrofon laesst sich nicht oeffnen (Fehler {rc})')
        size = int(RATE * 2 * CHUNK)
        self.buffers = [ctypes.create_string_buffer(size) for _ in range(6)]
        self.headers = [WAVEHDR(ctypes.cast(b, ctypes.c_void_p), size, 0, 0, 0, 0, None, 0) for b in self.buffers]
        for h in self.headers:
            w.waveInPrepareHeader(handle, ctypes.byref(h), ctypes.sizeof(WAVEHDR))
            w.waveInAddBuffer(handle, ctypes.byref(h), ctypes.sizeof(WAVEHDR))
        self.w, self.handle = w, handle
        self.chunks, self.level, self.ready = [], 0.0, False
        self.running = True
        self.started = time.monotonic()
        w.waveInStart(handle)
        self._thread = threading.Thread(target=self._loop, daemon=True, name='win-fast-voice-rec')
        self._thread.start()

    def _collect(self, requeue):
        got = False
        for h in self.headers:
            if h.dwFlags & 1:
                data = ctypes.string_at(h.lpData, h.dwBytesRecorded)
                if data:
                    self.ready = True
                    with self._lock:
                        self.chunks.append(data)
                    self.level = level(data)
                    got = True
                h.dwBytesRecorded = 0
                if requeue:
                    self.w.waveInAddBuffer(self.handle, ctypes.byref(h), ctypes.sizeof(WAVEHDR))
        return got

    def _loop(self):
        while self.running:
            self._collect(True)
            if time.monotonic() - self.started >= MAX_SECONDS:
                self.running = False
                if self.on_limit:
                    self.on_limit()
                return
            time.sleep(0.02)

    def stop(self):
        self.running = False
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(1.0)
        if self.handle is None:
            return b''
        w, handle = self.w, self.handle
        self.handle = None
        w.waveInReset(handle)
        self._collect(False)
        for h in self.headers:
            w.waveInUnprepareHeader(handle, ctypes.byref(h), ctypes.sizeof(WAVEHDR))
        w.waveInClose(handle)
        self.level = 0.0
        with self._lock:
            return b''.join(self.chunks)


def to_samples(pcm):
    import numpy as np
    return np.frombuffer(pcm[:len(pcm) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768


class Transcriber:
    def __init__(self):
        self.model = None
        self.error = None
        self._lock = threading.Lock()

    def warm(self):
        threading.Thread(target=self._load, daemon=True, name='win-fast-voice-load').start()

    def _load(self):
        with self._lock:
            if self.model is None and self.error is None:
                try:
                    import onnx_asr
                    self.model = onnx_asr.load_model(MODEL_NAME, str(MODEL_DIR), quantization='int8')
                except Exception as exc:
                    self.error = f'Sprachmodell nicht geladen: {exc}'
        return self.model

    def transcribe(self, pcm):
        samples = to_samples(pcm)
        if len(samples) < RATE * 0.3:
            return ''
        if float((samples * samples).mean()) ** 0.5 < SILENT:
            raise OSError('kein Ton vom Mikrofon (Windows-Datenschutz: Mikrofonzugriff fuer Desktop-Apps pruefen)')
        model = self._load()
        if model is None:
            raise OSError(self.error or 'Sprachmodell nicht geladen')
        options = {} if LANGUAGE == 'auto' else {'language': LANGUAGE}
        return ' '.join(str(model.recognize(samples, sample_rate=RATE, **options)).split())


def join_text(before, spoken, after):
    if not spoken:
        return before + after, len(before)
    lead = '' if not before or before[-1].isspace() else ' '
    tail = '' if not after or after[0].isspace() or after[0] in '.,;:!?' else ' '
    text = before + lead + spoken + tail + after
    return text, len(before + lead + spoken)
