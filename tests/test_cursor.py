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
