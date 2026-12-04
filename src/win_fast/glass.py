import math
import os
from collections import OrderedDict

ENABLED = os.environ.get('WIN_FAST_DOT_GLASS', '1') != '0'
IOR = 1.5
THICK = 0.7
DARK = (10, 12, 16)


_GDI = {}


def _gdi():
    if not _GDI:
        import ctypes
        from ctypes import wintypes
        u32, g32 = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32')
        h = ctypes.c_void_p
        u32.GetDC.argtypes, u32.GetDC.restype = [h], h
        u32.ReleaseDC.argtypes = [h, h]
        g32.CreateCompatibleDC.argtypes, g32.CreateCompatibleDC.restype = [h], h
        g32.CreateDIBSection.argtypes = [h, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), h,
                                         wintypes.DWORD]
        g32.CreateDIBSection.restype = h
        g32.SelectObject.argtypes, g32.SelectObject.restype = [h, h], h
        g32.BitBlt.argtypes = [h, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, h, ctypes.c_int,
                               ctypes.c_int, wintypes.DWORD]
        g32.DeleteObject.argtypes = [h]
        g32.DeleteDC.argtypes = [h]
        _GDI.update(u32=u32, g32=g32)
    return _GDI['u32'], _GDI['g32']


def grab(box):
    import ctypes
    import numpy as np
    from .overlay import BITMAPINFOHEADER
    x, y, w, h = box
    if w <= 0 or h <= 0:
        return None
    u32, g32 = _gdi()
    screen = u32.GetDC(None)
    if not screen:
        return None
    mem = g32.CreateCompatibleDC(screen)
    bits = ctypes.c_void_p()
    info = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    bmp = g32.CreateDIBSection(mem, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
    try:
        if not bmp or not bits.value:
            return None
        old = g32.SelectObject(mem, bmp)
        ok = g32.BitBlt(mem, 0, 0, w, h, screen, x, y, 0x00CC0020)
        g32.SelectObject(mem, old)
        if not ok:
            return None
        raw = np.ctypeslib.as_array((ctypes.c_ubyte * (w * h * 4)).from_address(bits.value)).reshape(h, w, 4)
        return raw[..., 2::-1].astype(np.float32)
    finally:
        if bmp:
            g32.DeleteObject(bmp)
        g32.DeleteDC(mem)
        u32.ReleaseDC(None, screen)


class Backdrop:
    def __init__(self, every=0.25, grabber=grab, threaded=False):
        import threading
        self.box = None
        self.want = None
        self.data = None
        self.t = -1e9
        self.every = every
        self.grabber = grabber
        self.version = 0
        self.threaded = threaded
        self.lock = threading.Lock()
        self.thread = None

    def get(self, box, now):
        if self.threaded:
            self.want = box
            if self.thread is None:
                import threading
                self.thread = threading.Thread(target=self._loop, daemon=True, name='win-fast-glass')
                self.thread.start()
            with self.lock:
                return self.data if self.box == box else None
        if box != self.box or self.data is None or now - self.t >= self.every:
            self.refresh(box, now)
        return self.data if box == self.box else None

    def _loop(self):
        import time
        while True:
            box = self.want
            if box is not None:
                try:
                    self.refresh(box, time.monotonic())
                except Exception:
                    pass
            time.sleep(self.every)

    def refresh(self, box, now):
        import numpy as np
        self.t = now
        data = self.grabber(box)
        if data is None:
            return False
        with self.lock:
            changed = (self.data is None or box != self.box or data.shape != self.data.shape
                       or float(np.abs(data[::2, ::2] - self.data[::2, ::2]).mean()) > 0.6)
            if changed:
                self.data, self.box = data, box
                self.version += 1
        return changed


def readable(bg, base=0.30, most=0.75):
    if bg is None or bg.size == 0:
        return base
    part = bg[::2, ::2]
    lum = (part[..., 0] * 0.299 + part[..., 1] * 0.587 + part[..., 2] * 0.114) / 255
    level, busy = float(lum.mean()), float(lum.std())
    return max(base, min(most, base + max(0.0, level - 0.35) * 0.8 + busy * 0.8))


def _lru(store, key, make, size):
    hit = store.get(key)
    if hit is None:
        hit = store[key] = make()
        while len(store) > size:
            store.popitem(last=False)
    else:
        store.move_to_end(key)
    return hit


_GEO = OrderedDict()
_DONE = OrderedDict()


def _field(ox, oy, bw, bh, rect, radius, bezel, spread, refract):
    import numpy as np
    f = np.float32
    x0, y0, x1, y1 = rect
    xs = np.arange(ox, ox + bw, dtype=f)[None, :] + f(0.5)
    ys = np.arange(oy, oy + bh, dtype=f)[:, None] + f(0.5)
    cx, cy, hx, hy = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    r = min(radius, hx, hy)
    dx, dy = xs - f(cx), ys - f(cy)
    qx = np.broadcast_to(np.abs(dx) - f(hx - r), (bh, bw))
    qy = np.broadcast_to(np.abs(dy) - f(hy - r), (bh, bw))
    ox_, oy_ = np.maximum(qx, 0), np.maximum(qy, 0)
    outer = np.hypot(ox_, oy_)
    d = np.minimum(np.maximum(qx, qy), 0) + outer - f(r)
    cover = np.clip(f(0.5) - d, 0, 1).astype(f)
    shade = np.where(d > 0, np.exp(-np.maximum(d, 0) / f(max(0.5, spread))), 0).astype(f)
    if not refract:
        return None, None, cover, shade
    corner = (qx > 0) & (qy > 0)
    safe = np.where(outer > 1e-4, outer, 1)
    side = qx >= qy
    gx = np.where(corner, ox_ / safe, np.where(side, 1, 0)) * np.sign(np.broadcast_to(dx, (bh, bw)))
    gy = np.where(corner, oy_ / safe, np.where(side, 0, 1)) * np.sign(np.broadcast_to(dy, (bh, bw)))
    thick = THICK * bezel
    t = np.clip(np.maximum(-d, 0) / f(bezel), 0.003, 1.0)
    a = 1 - t
    inner = np.maximum(1 - a * a * a * a, 1e-4)
    height = np.sqrt(np.sqrt(inner))
    slope = f(thick / bezel) * a * a * a / (height * height * height)
    norm = np.sqrt(1 + slope * slope)
    nz = 1 / norm
    eta = f(1 / IOR)
    fac = eta * nz - np.sqrt(np.maximum(1 - eta * eta * (1 - nz * nz), 0))
    rz = -eta + fac * nz
    reach = f(thick) * (f(0.3) + height) / np.maximum(-rz, f(0.1)) * fac * slope / norm
    return (xs - f(0.5) + gx * reach).astype(f), (ys - f(0.5) + gy * reach).astype(f), cover, shade


def _sample(bg, sx, sy):
    import numpy as np
    h, w = bg.shape[:2]
    x = np.clip(sx, 0, w - 1.001)
    y = np.clip(sy, 0, h - 1.001)
    x0, y0 = x.astype(np.int32), y.astype(np.int32)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    i = y0 * w + x0
    flat = bg.reshape(-1, 3)
    top = flat[i] * (1 - fx) + flat[i + 1] * fx
    low = flat[i + w] * (1 - fx) + flat[i + w + 1] * fx
    return top * (1 - fy) + low * fy


def _bands(bx0, by0, bx1, by1, rect, edge):
    x0, y0, x1, y1 = rect
    ix0, iy0 = min(bx1, max(bx0, math.ceil(x0 + edge))), min(by1, max(by0, math.ceil(y0 + edge)))
    ix1, iy1 = max(ix0, min(bx1, math.floor(x1 - edge))), max(iy0, min(by1, math.floor(y1 - edge)))
    inner = (ix0, iy0, ix1, iy1)
    parts = [(bx0, by0, bx1, iy0), (bx0, iy1, bx1, by1), (bx0, iy0, ix0, iy1), (ix1, iy0, bx1, iy1)]
    return inner, [p for p in parts if p[2] > p[0] and p[3] > p[1]]


def pane(bg, x0, y0, x1, y1, radius, tint=DARK, amount=0.0, shadow=0.3, spread=3.0, bezel=None,
         refract=True, version=None):
    import numpy as np
    from PIL import Image
    h, w = bg.shape[:2]
    m = int(math.ceil(spread * 3))
    bx0, by0 = max(0, int(math.floor(x0)) - m), max(0, int(math.floor(y0)) - m)
    bx1, by1 = min(w, int(math.ceil(x1)) + m), min(h, int(math.ceil(y1)) + m)
    if bx1 <= bx0 or by1 <= by0:
        return None, (0, 0)
    q = lambda v: round(v * 4) / 4
    rect = (q(x0), q(y0), q(x1), q(y1))
    radius = q(min(radius, (x1 - x0) / 2, (y1 - y0) / 2))
    bezel = q(max(2.0, min(bezel or 1e9, (x1 - x0) / 2, (y1 - y0) / 2)))
    spread = q(spread)
    tint = tuple(round(c) for c in tint)
    amount = round(amount, 3)

    def build():
        out = np.zeros((by1 - by0, bx1 - bx0, 4), np.float32)
        tone = np.asarray(tint, dtype=np.float32)
        inner, parts = _bands(bx0, by0, bx1, by1, rect, bezel + 1)
        if refract:
            ix0, iy0, ix1, iy1 = inner
            if ix1 > ix0 and iy1 > iy0:
                core = bg[iy0:iy1, ix0:ix1]
                out[iy0 - by0:iy1 - by0, ix0 - bx0:ix1 - bx0, :3] = core * (1 - amount) + tone * amount
                out[iy0 - by0:iy1 - by0, ix0 - bx0:ix1 - bx0, 3] = 1
        else:
            parts = [(bx0, by0, bx1, by1)]
        for px0, py0, px1, py1 in parts:
            key = (px0, py0, px1, py1, rect, radius, bezel, spread, refract)
            sx, sy, cover, shade = _lru(_GEO, key, lambda: _field(px0, py0, px1 - px0, py1 - py0, rect, radius,
                                                                 bezel, spread, refract), 48)
            if refract:
                color = _sample(bg, sx, sy)
            else:
                color = bg[py0:py1, px0:px1]
            color = color * (1 - amount) + tone * amount
            s = shade * shadow
            a = cover + s * (1 - cover)
            region = out[py0 - by0:py1 - by0, px0 - bx0:px1 - bx0]
            region[..., :3] = color * (cover / np.maximum(a, 1e-6))[..., None]
            region[..., 3] = a
        out[..., 3] *= 255
        return Image.fromarray(out.clip(0, 255).astype(np.uint8), 'RGBA')

    if version is None:
        return build(), (bx0, by0)
    key = (version, bx0, by0, bx1, by1, rect, radius, bezel, spread, tint, amount, shadow, refract)
    return _lru(_DONE, key, build, 8), (bx0, by0)


def fade(img, alpha):
    if alpha >= 0.999:
        return img
    img = img.copy()
    img.putalpha(img.getchannel('A').point(lambda v, k=alpha: round(v * k)))
    return img


def clip(img, at, x0, y0, x1, y1, radius):
    from PIL import Image, ImageChops, ImageDraw
    ss = 2
    mask = Image.new('L', (img.width * ss, img.height * ss), 0)
    ImageDraw.Draw(mask).rounded_rectangle([(x0 - at[0]) * ss, (y0 - at[1]) * ss, (x1 - at[0]) * ss, (y1 - at[1]) * ss],
                                           radius=radius * ss, fill=255)
    out = img.copy()
    out.putalpha(ImageChops.multiply(img.getchannel('A'), mask.reduce(ss)))
    return out


class Slot:
    def __init__(self):
        import threading
        self.lock = threading.Lock()
        self.key = None
        self.result = (None, (0, 0))
        self.busy = False
        self.fresh = False

    def get(self, shape, version, make):
        import threading
        with self.lock:
            key, result, busy = self.key, self.result, self.busy
            if key == (shape, version):
                return result
            if not busy:
                self.busy = True

                def work():
                    try:
                        done = make()
                    except Exception:
                        done = (None, (0, 0))
                    with self.lock:
                        self.key, self.result, self.busy, self.fresh = (shape, version), done, False, True

                threading.Thread(target=work, daemon=True, name='win-fast-glass-pane').start()
        return result if key is not None and key[0] == shape else (None, (0, 0))

    def take(self):
        with self.lock:
            fresh, self.fresh = self.fresh, False
        return fresh


def plain(size, at, x0, y0, x1, y1, radius, tint=DARK, amount=0.4):
    from PIL import Image, ImageDraw
    ss = 2
    img = Image.new('RGBA', (size[0] * ss, size[1] * ss), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle([(x0 - at[0]) * ss, (y0 - at[1]) * ss, (x1 - at[0]) * ss, (y1 - at[1]) * ss],
                                          radius=radius * ss, fill=tuple(tint) + (round(255 * amount),))
    return img.reduce(ss)
