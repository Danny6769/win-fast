import numpy as np
import pytest

from win_fast import dot, glass


def stripes(h=120, w=640):
    bg = np.zeros((h, w, 3), np.float32)
    bg[:, ::20] = 255
    bg[::15, :] = 200
    return bg


def test_clear_glass_keeps_the_middle_and_bends_the_edge():
    bg = stripes()
    img, (ox, oy) = glass.pane(bg, 20, 20, 600, 82, 31)
    a = np.asarray(img)
    assert tuple(a[51 - oy, 310 - ox]) == (0, 0, 0, 255)
    assert a[0, 0, 3] == 0
    assert 0 < a[84 - oy, 310 - ox, 3] < 120
    assert tuple(a[23 - oy, 100 - ox, :3]) != tuple(bg[23, 100].astype(int))


def test_tint_colors_the_whole_pane_evenly():
    bg = np.full((60, 120, 3), 100, np.float32)
    img, (ox, oy) = glass.pane(bg, 10, 10, 110, 50, 20, tint=(48, 209, 88), amount=0.5)
    a = np.asarray(img).astype(int)
    for x, y in ((60, 30), (40, 25), (90, 35)):
        assert abs(a[y - oy, x - ox, 1] - round(100 * 0.5 + 209 * 0.5)) <= 2


def test_finished_panes_are_reused_until_the_backdrop_changes():
    bg = stripes()
    first, _ = glass.pane(bg, 20, 20, 600, 82, 31, version=7)
    again, _ = glass.pane(bg, 20, 20, 600, 82, 31, version=7)
    other, _ = glass.pane(bg, 20, 20, 600, 82, 31, version=8)
    assert first is again and other is not first


def test_fast_pane_during_animation_has_no_refraction():
    bg = stripes()
    img, (ox, oy) = glass.pane(bg, 20, 20, 600, 82, 31, refract=False)
    a = np.asarray(img)
    assert tuple(a[23 - oy, 100 - ox, :3]) == tuple(bg[23, 100].astype(int))


def test_backdrop_only_reports_real_changes():
    frames = [np.zeros((10, 10, 3), np.float32), np.zeros((10, 10, 3), np.float32), np.full((10, 10, 3), 90, np.float32)]
    backdrop = glass.Backdrop(grabber=lambda box: frames.pop(0))
    assert backdrop.refresh((0, 0, 10, 10), 0.0) and backdrop.version == 1
    assert not backdrop.refresh((0, 0, 10, 10), 1.0) and backdrop.version == 1
    assert backdrop.refresh((0, 0, 10, 10), 2.0) and backdrop.version == 2


def test_text_gets_more_tint_on_bright_backgrounds():
    assert glass.readable(np.zeros((8, 8, 3), np.float32)) == 0.30
    assert glass.readable(np.full((8, 8, 3), 255, np.float32)) == 0.75
    busy = np.zeros((8, 8, 3), np.float32)
    busy[::2] = 255
    assert glass.readable(busy) > 0.6


def test_provider_dot_is_flat_without_glow(monkeypatch):
    pytest.importorskip('PIL')
    monkeypatch.setattr(glass, 'ENABLED', True)
    panel = dot.Dot.__new__(dot.Dot)
    panel.s = 1.0
    layer = panel._light_layer(5.2 * dot.SS, 5.2 * dot.SS, 'idle', 0.0, 0.0, dot.PROVIDER_COLORS['Claude'], 1.0)
    small = layer.reduce(dot.SS)
    cx, cy = small.width // 2, small.height // 2
    assert small.getpixel((cx, cy)) == (217, 119, 87, 255)
    assert small.getpixel((0, 0))[3] == 0 and small.getpixel((cx, 1))[3] == 0
    resting = panel._light_layer(7 * dot.SS, 1.5 * dot.SS, 'idle', 0.0, 0.0, dot.PROVIDER_COLORS['Claude'], 0.0)
    assert resting.getbbox() is None
