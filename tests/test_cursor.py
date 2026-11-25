import pytest

from win_fast import actions, cursor, uia
from win_fast.uia import UIError


class FakeAuto:
    def __init__(self, log):
        self.log = log

    def Click(self, x, y, waitTime=0):
        self.log.append(('click', x, y))

    def RightClick(self, x, y, waitTime=0):
        self.log.append(('rclick', x, y))


@pytest.fixture
def rig(monkeypatch):
    log = []
    monkeypatch.setattr(uia, 'auto', lambda: FakeAuto(log))
    monkeypatch.setattr(uia, 'point_for', lambda target: (300, 200))
    monkeypatch.setattr(actions, 'pointer', lambda: (900, 700))
    monkeypatch.setattr(actions, 'set_pointer', lambda pos: log.append(('restore',) + tuple(pos)))
    monkeypatch.setattr(cursor, 'glide', lambda x, y, wait=True: log.append(('glide', x, y)))
    monkeypatch.setattr(cursor, 'pulse', lambda: log.append(('pulse',)))
    monkeypatch.setattr(cursor, 'DWELL', 0)
    monkeypatch.setattr(cursor, 'ENABLED', True)
    return log


def test_click_shows_ghost_and_returns_pointer(rig):
    actions.click([300, 200])
    assert rig == [('glide', 300, 200), ('click', 300, 200), ('pulse',), ('restore', 900, 700)]


def test_double_and_right_click_restore_once(rig):
    actions.click([300, 200], 'dclick')
    assert rig == [('glide', 300, 200), ('click', 300, 200), ('click', 300, 200), ('pulse',), ('restore', 900, 700)]
    rig.clear()
    actions.click([300, 200], 'rclick')
    assert rig == [('glide', 300, 200), ('rclick', 300, 200), ('pulse',), ('restore', 900, 700)]


def test_stay_keeps_pointer_on_target(rig):
    actions.click([300, 200], stay=True)
    assert ('restore', 900, 700) not in rig and ('click', 300, 200) in rig


def test_disabled_cursor_keeps_old_behaviour(rig, monkeypatch):
    monkeypatch.setattr(cursor, 'ENABLED', False)
    actions.click([300, 200])
    assert not any(entry[0] == 'restore' for entry in rig)


def test_stay_is_only_valid_on_clicks():
    assert actions.validate_step({'click': [1, 2], 'stay': True}) == 'click'
    assert actions.validate_step({'rclick': [1, 2], 'stay': False}) == 'rclick'
    with pytest.raises(UIError):
        actions.validate_step({'click': [1, 2], 'stay': 'yes'})
    with pytest.raises(UIError):
        actions.validate_step({'key': 'enter', 'stay': True})


def test_glide_time_and_start_point():
    assert cursor.glide_time(0) == 0
    assert cursor.glide_time(2000) == pytest.approx(cursor.GLIDE)
    assert cursor.glide_time(20) == pytest.approx(cursor.GLIDE * 0.45)
    assert cursor.start_point((5, 5), 0.0, 10.0, (1, 1)) == (5, 5)
    assert cursor.start_point((5, 5), 12.0, 10.0, (1, 1)) == (5, 5)
    assert cursor.start_point((5, 5), 9.0, 10.0, (1, 1)) == (1, 1)
    assert cursor.start_point(None, 0.0, 10.0, (1, 1)) == (1, 1)
    assert cursor.ease(0) == 0 and cursor.ease(1) == pytest.approx(1) and cursor.ease(0.5) == pytest.approx(0.5)


def test_shine_sweeps_once_per_period():
    assert cursor.shine_progress(0) == 0
    assert cursor.shine_progress(cursor.SHINE_TIME / 2) == pytest.approx(0.5)
    assert cursor.shine_progress(cursor.SHINE_TIME + 0.1) is None
    assert cursor.shine_progress(cursor.SHINE_EVERY + cursor.SHINE_TIME / 2) == pytest.approx(0.5)


class FakeClock:
    def __init__(self, frames):
        self.now, self.frames, self.calls = 0.0, frames, 0

    def clock(self):
        return self.now

    def pause(self, seconds):
        self.now += seconds

    def signature(self):
        frame = self.frames[min(self.calls, len(self.frames) - 1)]
        self.calls += 1
        return frame


def run_settle(seconds, frames, monkeypatch, smart=True):
    monkeypatch.setattr(actions, 'SMART_SLEEP', smart)
    fake = FakeClock(frames)
    took, early = actions.settle(seconds, fake.signature, fake.clock, fake.pause)
    return round(took, 2), early, round(fake.now, 2)


def test_long_sleep_ends_when_screen_is_quiet(monkeypatch):
    quiet = bytes(16)
    took, early, _ = run_settle(3, [quiet], monkeypatch)
    assert early and 1.0 <= took <= 1.2


def test_sleep_runs_full_time_while_screen_changes(monkeypatch):
    frames = [bytes([i * 20 % 250]) * 16 for i in range(40)]
    assert run_settle(3, frames, monkeypatch)[:2] == (3, False)


def test_sleep_waits_for_quiet_after_a_change(monkeypatch):
    busy, quiet = bytes([200]) * 16, bytes(16)
    frames = [busy, bytes([90]) * 16, bytes([10]) * 16, bytes([120]) * 16, quiet]
    took, early, _ = run_settle(3, frames, monkeypatch)
    assert early and took >= 0.6 + actions.QUIET - 0.01


def test_short_or_disabled_sleep_is_plain(monkeypatch):
    assert run_settle(0.5, [bytes(16)], monkeypatch) == (0.5, False, 0.5)
    assert run_settle(3, [bytes(16)], monkeypatch, smart=False) == (3, False, 3)
    assert run_settle(3, [None], monkeypatch)[:2] == (3, False)


def test_small_pixel_noise_is_not_a_change():
    assert not actions.differs(bytes([100]) * 16, bytes([106]) * 16)
    assert actions.differs(bytes([100]) * 16, bytes([100] * 15 + [140]))
    assert actions.differs(None, bytes(16)) and actions.differs(bytes(4), bytes(16))


def test_named_window_is_chosen_from_titles_without_ui_walk(monkeypatch):
    class Auto:
        def GetForegroundWindow(self):
            return 30

        def ControlFromHandle(self, handle):
            return ('control', handle)

        def GetRootControl(self):
            raise AssertionError('slow UI walk must not run when a title matches')

    monkeypatch.setattr(uia, 'auto', lambda: Auto())
    monkeypatch.setattr(uia, 'titled_windows', lambda: [(10, 'Rechner', 5, False, False), (20, 'WhatsApp', 5, False, False),
                                                        (30, 'Claude', 5, False, False), (40, 'WhatsApp Web - Brave', 5, False, False)])
    assert uia.pick_window('whatsapp') == ('control', 20)
    assert uia.pick_window('Brave') == ('control', 40)
    assert uia.pick_window('clau') == ('control', 30)
