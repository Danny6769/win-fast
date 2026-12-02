import pytest

from win_fast import layout, uia
from win_fast.uia import UIError


def test_slots_split_the_work_area():
    work = (0, 0, 2000, 1000)
    assert layout.slots(1, work) == [work]
    assert layout.slots(2, work) == [(0, 0, 1000, 1000), (1000, 0, 2000, 1000)]
    assert layout.slots(3, work) == [(0, 0, 1000, 1000), (1000, 0, 2000, 500), (1000, 500, 2000, 1000)]
    assert layout.slots(4, work)[3] == (1000, 500, 2000, 1000)
    assert len(layout.slots(5, work)) == 5


def test_outer_rect_adds_the_invisible_frame():
    assert layout.outer_rect((0, 0, 1000, 800), (7, 0, 7, 7)) == (-7, 0, 1014, 807)


def test_remember_keeps_recent_unique_windows(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(layout.time, 'monotonic', lambda: clock[0])
    layout.OPENED.clear()
    layout.remember(5)
    layout.remember(6)
    layout.remember(5)
    assert layout.recent() == [6, 5]
    clock[0] += layout.FRESH + 1
    assert layout.recent() == []
    layout.OPENED.clear()


@pytest.fixture
def desk(monkeypatch):
    log = []
    titles = {1: 'Aufgabe.pdf', 2: 'Visual Studio', 3: 'Hilfe - Aurum', 4: 'Notizen'}
    monkeypatch.setattr(layout, 'handle_of', lambda w: {'Aufgabe': 1, 'Visual': 2}[w])
    monkeypatch.setattr(layout, 'window_title', lambda h: titles[h])
    monkeypatch.setattr(layout, 'close', lambda h: log.append(('close', h)) or 'closed')
    monkeypatch.setattr(layout, 'place', lambda h, rect, alone=False: log.append(('place', h, rect, alone)))
    monkeypatch.setattr(uia, 'own_overlay', lambda h: False)
    monkeypatch.setattr(uia, 'focus_window', lambda w: log.append(('focus', w)))
    monkeypatch.setattr('win_fast.actions.work_area', lambda h: (0, 0, 2000, 1000))
    monkeypatch.setattr(layout.ctypes.windll.user32, 'GetWindowRect', lambda h, r: False)
    layout.OPENED.clear()
    yield log
    layout.OPENED.clear()


def test_tidy_closes_only_helpers_it_opened_and_arranges_the_result(desk):
    for handle in (2, 3, 1):
        layout.remember(handle)
    result = layout.tidy(['Visual', 'Aufgabe'])
    assert ('close', 3) in desk and ('close', 4) not in desk
    assert not any(e[0] == 'close' and e[1] in (1, 2) for e in desk)
    assert ('place', 2, (0, 0, 1000, 1000), False) in desk and ('place', 1, (1000, 0, 2000, 1000), False) in desk
    assert [e for e in desk if e[0] == 'focus'][-1] == ('focus', '2')
    assert 'closed: "Hilfe - Aurum"' in result and 'side by side' in result
    assert layout.OPENED == []


def test_tidy_with_one_window_maximizes_and_rejects_bad_keep(desk):
    layout.tidy(['Aufgabe'], close_opened=False)
    assert ('place', 1, (0, 0, 2000, 1000), True) in desk
    with pytest.raises(UIError):
        layout.tidy('Aufgabe')
