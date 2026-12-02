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
    monkeypatch.setattr(uia, 'is_point', lambda target: True)
    monkeypatch.setattr(actions, 'pointer', lambda: (900, 700))
    monkeypatch.setattr(actions, 'mouse_idle', lambda: (900, 700))
    monkeypatch.setattr(actions, 'window_at', lambda x, y, activate=True: 30)
    monkeypatch.setattr(actions, 'root_of', lambda hwnd: hwnd)
    monkeypatch.setattr(actions, 'foreground_root', lambda: 30)
    monkeypatch.setattr(actions, 'message_click', lambda hwnd, x, y, op: log.append(('message', op, x, y)))
    monkeypatch.setattr(actions, 'set_pointer', lambda pos: log.append(('restore',) + tuple(pos)))
    monkeypatch.setattr(cursor, 'glide', lambda x, y, wait=True, duration=None: log.append(('glide', x, y)))
    monkeypatch.setattr(cursor, 'follow', lambda points, duration: log.append(('follow', len(points))))
    monkeypatch.setattr(cursor, 'pulse', lambda: log.append(('pulse',)))
    monkeypatch.setattr(cursor, 'DWELL', 0)
    monkeypatch.setattr(cursor, 'ENABLED', True)
    return log


def test_click_shows_ghost_and_leaves_the_users_mouse_alone(rig):
    for op in ('click', 'dclick', 'rclick'):
        rig.clear()
        assert actions.click([300, 200], op) == f'{op} via message'
        assert rig == [('glide', 300, 200), ('message', op, 300, 200), ('pulse',)]


def test_real_click_presses_and_returns_the_pointer(rig, monkeypatch):
    monkeypatch.setattr(actions, 'mouse_move', lambda x, y: rig.append(('move', x, y)))
    monkeypatch.setattr(actions, 'mouse_button', lambda down, right=False: rig.append(('down' if down else 'up', right)))
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: None)
    assert actions.click([300, 200], 'dclick', real=True) == 'dclick via real mouse'
    assert [e[0] for e in rig] == ['glide', 'move', 'down', 'up', 'down', 'up', 'restore', 'pulse']
    rig.clear()
    actions.click([300, 200], 'rclick', stay=True, real=True)
    assert ('down', True) in rig and not any(e[0] == 'restore' for e in rig)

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


@pytest.fixture
def drag_rig(rig, monkeypatch):
    points = {'start': (100, 100), 'end': (400, 100)}
    monkeypatch.setattr(uia, 'point_for', lambda target: points[target] if isinstance(target, str) else tuple(target))
    monkeypatch.setattr(actions, 'mouse_move', lambda x, y: rig.append(('move', round(x), round(y))))
    monkeypatch.setattr(actions, 'mouse_button', lambda down, right=False: rig.append(('down',) if down else ('up',)))
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: None)
    monkeypatch.setattr(actions.ctypes.windll.user32, 'GetSystemMetrics', lambda key: 4)
    return rig


def test_drag_presses_moves_in_steps_and_releases(drag_rig):
    assert actions.drag('start', 'end') == 'drag 100,100 -> 400,100 via real mouse'
    kinds = [entry[0] for entry in drag_rig]
    assert kinds[:3] == ['glide', 'move', 'down'] and drag_rig[1] == ('move', 100, 100)
    assert kinds.index('down') < kinds.index('up') and kinds[-2:] == ['restore', 'pulse']
    moves = [entry for entry in drag_rig[kinds.index('down'):kinds.index('up')] if entry[0] == 'move']
    assert moves[0][1] > 100 and moves[3][1] >= 105
    assert len(moves) >= 7 and moves[-1] == ('move', 400, 100)
    assert drag_rig[-2] == ('restore', 900, 700)


def test_drag_releases_the_button_even_if_moving_fails(drag_rig, monkeypatch):
    def broken(x, y):
        if x > 200:
            raise OSError('blocked')
        drag_rig.append(('move', round(x), round(y)))

    monkeypatch.setattr(actions, 'mouse_move', broken)
    with pytest.raises(OSError):
        actions.drag('start', 'end')
    assert ('up',) in drag_rig


def test_drag_step_needs_two_targets():
    assert actions.validate_step({'drag': [1, 2], 'to': [30, 40]}) == 'drag'
    assert actions.validate_step({'drag': {'name': 'Regler'}, 'to': [30, 40], 'stay': True}) == 'drag'
    with pytest.raises(UIError):
        actions.validate_step({'drag': [1, 2]})
    with pytest.raises(UIError):
        actions.validate_step({'drag': [1, 2], 'to': 'rechts'})
    with pytest.raises(UIError):
        actions.validate_step({'click': [1, 2], 'to': [3, 4]})


def test_drag_path_is_straight_and_bounded():
    path = actions.drag_path((0, 0), (240, 0))
    assert len(path) == 10 and path[-1] == (240, 0) and path[0] == (24, 0)
    assert len(actions.drag_path((0, 0), (10, 0))) == 6
    assert len(actions.drag_path((0, 0), (9000, 0))) == 60


def test_densify_keeps_corners_and_limits_spacing():
    pts = actions.densify([(0, 0), (30, 0), (30, 12)], 6)
    assert pts[0] == (0, 0) and (30, 0) in pts and pts[-1] == (30, 12)
    assert all(abs(b[0] - a[0]) + abs(b[1] - a[1]) <= 6.001 for a, b in zip(pts, pts[1:]))
    assert len(pts) == 8


def test_smooth_path_passes_through_points_and_closes():
    control = [(0, 0), (100, 0), (100, 100), (0, 100)]
    open_curve = actions.smooth_path(control)
    assert open_curve[0] == (0, 0) and open_curve[-1] == (0, 100)
    assert all(any(abs(p[0] - c[0]) < 1e-6 and abs(p[1] - c[1]) < 1e-6 for p in open_curve) for c in control)
    assert len(open_curve) > 60
    closed = actions.smooth_path(control, closed=True)
    assert abs(closed[-1][0]) < 1e-6 and abs(closed[-1][1]) < 1e-6
    assert actions.smooth_path([(0, 0), (5, 5)]) == [(0, 0), (5, 5)]


def test_plan_path_closes_and_caps_the_number_of_moves(monkeypatch):
    square = actions.plan_path([(0, 0), (60, 0), (60, 60)], step=6, closed=True)
    assert square[0] == (0, 0) and square[-1] == (0, 0)
    monkeypatch.setattr(actions, 'PATH_MAX', 50)
    assert len(actions.plan_path([(0, 0), (10000, 0)], step=1)) <= 52


@pytest.fixture
def path_rig(rig, monkeypatch):
    monkeypatch.setattr(actions, 'mover', lambda: lambda x, y: rig.append(('move', round(x), round(y))))
    monkeypatch.setattr(actions, 'mouse_button', lambda down, right=False: rig.append(('down',) if down else ('up',)))
    monkeypatch.setattr(actions.ctypes.windll.user32, 'GetSystemMetrics', lambda key: 4)
    sleeps = []
    monkeypatch.setattr(actions.time, 'sleep', sleeps.append)
    return rig, sleeps


def test_path_is_one_stroke_with_all_points(path_rig):
    rig, sleeps = path_rig
    result = actions.trace([[100, 100], [160, 100], [160, 160]], step=6)
    kinds = [entry[0] for entry in rig]
    assert kinds.count('down') == 1 and kinds.count('up') == 1
    assert kinds[:3] == ['glide', 'move', 'down'] and rig[1] == ('move', 100, 100)
    stroke = rig[kinds.index('down') + 1:kinds.index('up')]
    moves = [entry for entry in stroke if entry[0] == 'move']
    assert moves[-1] == ('move', 160, 160) and ('move', 160, 100) in moves
    assert kinds[-2:] == ['restore', 'pulse'] and rig[-2] == ('restore', 900, 700)
    assert result == 'path 3 points, 21 moves via real mouse'
    assert sum(sleeps) < 0.5


def test_path_releases_the_button_on_error(path_rig, monkeypatch):
    rig, _ = path_rig

    def broken():
        def move(x, y):
            if x > 130:
                raise UIError('blocked')
            rig.append(('move', round(x), round(y)))
        return move

    monkeypatch.setattr(actions, 'mover', broken)
    with pytest.raises(UIError):
        actions.trace([[100, 100], [200, 100]])
    assert ('up',) in rig


def test_path_step_validation_and_recording_warning():
    assert actions.validate_step({'path': [[1, 2], [30, 40], [5, 6]], 'step': 4, 'smooth': True, 'closed': True}) == 'path'
    for bad in ({'path': [[1, 2]]}, {'path': [[1, 2], 'x']}, {'path': [[1, 2], [3, 4]], 'step': 0},
                {'path': [[1, 2], [3, 4]], 'smooth': 'ja'}, {'path': [[1, 2], [3, 4]], 'to': [5, 6]}):
        with pytest.raises(UIError):
            actions.validate_step(bad)
    step = {'path': [[1, 2], [30, 40]]}
    assert actions.to_selectors(step, 'path') == (step, 'uses screen coordinates; may break if the window moves')
    assert actions.step_selectors(step, 'path') == []


def test_ghost_position_along_a_track():
    points, lengths = [(0, 0), (10, 0), (10, 10)], [0.0, 10.0, 20.0]
    assert cursor.along(points, lengths, 0) == (0, 0)
    assert cursor.along(points, lengths, 0.25) == (5.0, 0.0)
    assert cursor.along(points, lengths, 0.75) == (10.0, 5.0)
    assert cursor.along(points, lengths, 1.5) == (10.0, 10.0)
