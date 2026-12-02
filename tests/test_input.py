import ctypes
from types import SimpleNamespace

import pytest

from win_fast import actions, cursor, uia
from win_fast.uia import UIError


class Call:
    def __init__(self, fn):
        self.fn = fn

    def __call__(self, *args):
        return self.fn(*args)


@pytest.fixture
def input_rig(monkeypatch):
    events = []

    def client(hwnd, ref):
        ref._obj.x -= {10: 100, 20: 120, 30: 140}[hwnd]
        ref._obj.y -= {10: 50, 20: 60, 30: 70}[hwnd]
        return True

    def forbidden(*args):
        pytest.fail('real pointer input was used')

    u32 = SimpleNamespace(
        WindowFromPoint=Call(lambda pt: 10), GetAncestor=Call(lambda hwnd, flag: 10),
        GetForegroundWindow=Call(lambda: 10), ScreenToClient=Call(client),
        ChildWindowFromPointEx=Call(lambda hwnd, pt, flags: {10: 20, 20: 30, 30: 30}[hwnd]),
        PostMessageW=Call(lambda *args: events.append(('message', *args)) or True),
        SetCursorPos=Call(forbidden), SendInput=Call(forbidden),
        GetSystemMetrics=Call(lambda key: {68: 8, 69: 6, 76: 0, 77: 0, 78: 1920, 79: 1080}[key]),
        GetDoubleClickTime=Call(lambda: 500))
    monkeypatch.setattr(ctypes.windll, 'user32', u32)
    monkeypatch.setattr(uia, 'point_for', lambda target: (300, 200))
    monkeypatch.setattr(cursor, 'glide', lambda x, y, **kw: events.append(('glide', x, y)))
    monkeypatch.setattr(cursor, 'follow', lambda pts, duration: events.append(('follow', list(pts), duration)))
    monkeypatch.setattr(cursor, 'pulse', lambda: events.append(('pulse',)))
    monkeypatch.setattr(actions.time, 'sleep', lambda delay: events.append(('sleep', delay)))
    return events, u32


@pytest.mark.parametrize('name,method', [
    ('Invoke', 'Invoke'), ('Toggle', 'Toggle'), ('SelectionItem', 'Select'),
    ('ExpandCollapse', 'Expand'), ('ExpandCollapse', 'Collapse'),
    ('LegacyIAccessible', 'DoDefaultAction'),
])
@pytest.mark.parametrize('entry', ['click', 'invoke', 'step'])
def test_pattern_click_never_moves_real_pointer(input_rig, monkeypatch, name, method, entry):
    events, _ = input_rig
    pattern = SimpleNamespace(**{method: lambda: events.append(('pattern', method))},
                              ExpandCollapseState=1 if method == 'Collapse' else 0)
    control = SimpleNamespace(GetPattern=lambda pid: pattern if pid == name else None)
    names = ('Invoke', 'Toggle', 'SelectionItem', 'ExpandCollapse', 'LegacyIAccessible')
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(PatternId=SimpleNamespace(**{n + 'Pattern': n for n in names})))
    monkeypatch.setattr(uia, 'control_for', lambda target: (control, None))
    if entry == 'step':
        result = actions.run_step({'click': 1}, 'click')
    else:
        result = getattr(actions, entry)(1)
    assert result == f'click via {name}'
    assert events[0] == ('glide', 300, 200)
    assert ('pattern', method) in events and events[-1] == ('pulse',)
    assert not any(e[0] == 'message' for e in events)


@pytest.mark.parametrize('op,messages', [
    ('click', [0x0200, 0x0201, 0x0202]),
    ('dclick', [0x0200, 0x0201, 0x0202, 0x0203, 0x0202]),
    ('rclick', [0x0200, 0x0204, 0x0205]),
])
def test_message_click_uses_deep_child_and_client_coords(input_rig, op, messages):
    events, _ = input_rig
    assert actions.run_step({op: [300, 200]}, op) == f'{op} via message'
    posted = [e[1:] for e in events if e[0] == 'message']
    assert [e[1] for e in posted] == messages
    assert all(hwnd == 30 for hwnd, *_ in posted)
    assert all(pos == 160 | (130 << 16) for _, msg, _, pos in posted)
    assert posted[1][2] == (2 if op == 'rclick' else 1)
    assert posted[2][2] == 0


def test_message_click_focuses_before_down(input_rig, monkeypatch):
    events, u32 = input_rig
    u32.GetForegroundWindow = Call(lambda: 99)
    monkeypatch.setattr(actions, 'foreground_root', lambda: 10 if ('focus', '10') in events else 99)
    monkeypatch.setattr(uia, 'focus_window', lambda title: events.append(('focus', title)))
    actions.click([300, 200])
    focus = events.index(('focus', '10'))
    down = next(i for i, e in enumerate(events) if e[:3] == ('message', 30, 0x0201))
    assert focus < down


def test_unusable_patterns_fall_back_to_messages(input_rig, monkeypatch):
    monkeypatch.setattr(uia, 'control_for', lambda target: (object(), None))
    assert actions.invoke(1) == 'click via message'


def test_pattern_failure_tries_next_pattern(input_rig, monkeypatch):
    events, _ = input_rig

    def blocked():
        raise RuntimeError('unsupported action')

    patterns = {'Invoke': SimpleNamespace(Invoke=blocked),
                'Toggle': SimpleNamespace(Toggle=lambda: events.append(('toggle',)))}
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(PatternId=SimpleNamespace(InvokePattern='Invoke', TogglePattern='Toggle')))
    monkeypatch.setattr(uia, 'control_for', lambda target: (SimpleNamespace(GetPattern=patterns.get), None))
    assert actions.click(1) == 'click via Toggle'
    assert ('toggle',) in events


def test_message_click_keeps_signed_client_coordinates(input_rig, monkeypatch):
    events, _ = input_rig
    monkeypatch.setattr(uia, 'point_for', lambda target: tuple(target))
    actions.click([-10, -20])
    posted = [e for e in events if e[:3] == ('message', 30, 0x0201)]
    assert posted[0][4] == ((-150 & 0xFFFF) | ((-90 & 0xFFFF) << 16))


@pytest.mark.parametrize('by,msg,delta', [('down', 0x020A, -360), ('right', 0x020E, 360)])
def test_scroll_messages_never_move_real_pointer(input_rig, by, msg, delta):
    events, _ = input_rig
    assert actions.scroll([300, 200], by) == 'wheel via message'
    assert ('message', 30, msg, (delta & 0xFFFF) << 16, 300 | (200 << 16)) in events


@pytest.mark.parametrize('op,flags', [('click', [2, 4]), ('dclick', [2, 4, 2, 4]), ('rclick', [8, 16])])
@pytest.mark.parametrize('enabled', [False, True])
def test_real_click_restores_pointer(input_rig, monkeypatch, op, flags, enabled):
    events, u32 = input_rig
    sent = []
    monkeypatch.setattr(cursor, 'ENABLED', enabled)
    monkeypatch.setattr(actions, 'mouse_idle', lambda: (900, 700))
    monkeypatch.setattr(actions, 'set_pointer', lambda pos: events.append(('restore', pos)))
    monkeypatch.setattr(actions, '_send', lambda inputs: sent.extend(inputs))
    assert actions.click([300, 200], op, real=True) == f'{op} via real mouse'
    assert sent[0].u.mi.dwFlags == 0xC001
    assert sent[0].u.mi.dx == round(300 * 65535 / 1919)
    assert [i.u.mi.dwFlags for i in sent[1:]] == flags
    assert events[-2:] == [('restore', (900, 700)), ('pulse',)]
    assert ('sleep', 0.02) in events and ('sleep', 0.045) in events


def test_real_click_releases_and_restores_after_failure(input_rig, monkeypatch):
    events, _ = input_rig
    monkeypatch.setattr(actions, 'mouse_idle', lambda: (900, 700))
    monkeypatch.setattr(actions, 'mouse_move', lambda *args: None)
    monkeypatch.setattr(actions, 'set_pointer', lambda pos: events.append(('restore', pos)))

    def button(down, right=False):
        events.append(('button', down))
        if down:
            raise UIError('blocked')

    monkeypatch.setattr(actions, 'mouse_button', button)
    with pytest.raises(UIError, match='blocked'):
        actions.click([300, 200], real=True)
    assert events[-2:] == [('button', False), ('restore', (900, 700))]


def test_real_stay_keeps_pointer_at_target(input_rig, monkeypatch):
    monkeypatch.setattr(actions, 'mouse_idle', lambda: (900, 700))
    monkeypatch.setattr(actions, '_send', lambda inputs: None)
    monkeypatch.setattr(actions, 'set_pointer', lambda pos: pytest.fail('stay restored the pointer'))
    assert actions.click([300, 200], real=True, stay=True) == 'click via real mouse'


def test_invoke_step_can_force_real_mouse(input_rig, monkeypatch):
    events, _ = input_rig
    monkeypatch.setattr(actions, 'mouse_idle', lambda: (900, 700))
    monkeypatch.setattr(uia, 'control_for', lambda target: (SimpleNamespace(), None))
    monkeypatch.setattr(actions, '_send', lambda inputs: None)
    monkeypatch.setattr(actions, 'set_pointer', lambda pos: events.append(('restore', pos)))
    assert actions.run_step({'invoke': 1, 'real': True}, 'invoke') == 'invoke click via real mouse'
    assert ('restore', (900, 700)) in events


@pytest.mark.parametrize('keep_moving', [False, True])
def test_mouse_idle_waits_for_stillness_or_deadline(monkeypatch, keep_moving):
    now = [0.0]
    last_change = [0.0]
    pos = [(1, 2)]
    monkeypatch.setattr(actions.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(actions.time, 'sleep', lambda delay: now.__setitem__(0, now[0] + delay))

    def pointer():
        if keep_moving or now[0] < 0.15:
            pos[0] = (pos[0][0] + 1, 2)
            last_change[0] = now[0]
        return pos[0]

    monkeypatch.setattr(actions, 'pointer', pointer)
    assert actions.mouse_idle() == pos[0]
    if keep_moving:
        assert 1.5 <= now[0] < 1.55
    else:
        assert 0.25 <= now[0] - last_change[0] < 0.3


@pytest.mark.parametrize('entry', ['drag', 'path'])
def test_drag_exceeds_threshold_before_path_and_restores(input_rig, monkeypatch, entry):
    events, _ = input_rig
    monkeypatch.setattr(uia, 'point_for', lambda target: tuple(target))
    monkeypatch.setattr(actions, 'mouse_idle', lambda: events.append(('idle',)) or (900, 700))
    move = lambda x, y: events.append(('move', x, y))
    monkeypatch.setattr(actions, 'mouse_move', move)
    monkeypatch.setattr(actions, 'mover', lambda: move)
    monkeypatch.setattr(actions, 'mouse_button', lambda down: events.append(('button', down)))
    monkeypatch.setattr(actions, 'set_pointer', lambda pos: events.append(('restore', pos)))
    step = {'drag': [100, 100], 'to': [400, 100]} if entry == 'drag' else {'path': [[100, 100], [400, 100]]}
    assert actions.run_step(step, entry).endswith('via real mouse')
    follows = [i for i, e in enumerate(events) if e[0] == 'follow']
    lead = [e for e in events[follows[0]:follows[1]] if e[0] == 'move']
    assert len(lead) == 4 and lead[-1][1] - 100 > 8
    assert all(0 < b[1] - a[1] < 8 for a, b in zip(lead, lead[1:]))
    assert sum(e[1] for e in events[follows[0]:follows[1]] if e[0] == 'sleep') == pytest.approx(0.08)
    up = events.index(('button', False))
    assert events[up - 2:up] == [('move', 400, 100), ('sleep', 0.05)]
    assert events[up + 1] == ('restore', (900, 700))
    assert ('idle',) in events[:events.index(('move', 100, 100))]


@pytest.mark.parametrize('entry', ['drag', 'path'])
def test_background_drag_only_posts_to_source_child(input_rig, monkeypatch, entry):
    events, u32 = input_rig
    u32.GetForegroundWindow = Call(lambda: 99)
    monkeypatch.setattr(actions, 'foreground_root', lambda: 99)
    monkeypatch.setattr(uia, 'focus_window', lambda title: pytest.fail('background activated a window'))
    monkeypatch.setattr(uia, 'point_for', lambda target: tuple(target))
    monkeypatch.setattr(actions, 'pointer', lambda: pytest.fail('background read real pointer'))
    step = {'drag': [300, 200], 'to': [500, 300]} if entry == 'drag' else {'path': [[300, 200], [500, 300]]}
    step['background'] = True
    assert actions.run_step(step, entry).endswith('via message')
    posted = [e[1:] for e in events if e[0] == 'message']
    assert all(e[0] == 30 for e in posted)
    assert posted[1] == (30, 0x0201, 1, 160 | (130 << 16))
    assert posted[-1] == (30, 0x0202, 0, 360 | (230 << 16))
    assert len([e for e in posted if e[1] == 0x0200 and e[2] == 1]) > 6


@pytest.mark.parametrize('entry', ['drag', 'path'])
def test_drag_restores_even_if_move_or_release_fails(input_rig, monkeypatch, entry):
    events, _ = input_rig
    monkeypatch.setattr(uia, 'point_for', lambda target: tuple(target))
    monkeypatch.setattr(actions, 'mouse_idle', lambda: (900, 700))
    monkeypatch.setattr(actions, 'set_pointer', lambda pos: events.append(('restore', pos)))

    def move(x, y):
        if x > 120:
            raise UIError('blocked move')

    def button(down):
        events.append(('button', down))
        if not down:
            raise UIError('blocked release')

    monkeypatch.setattr(actions, 'mouse_move', move)
    monkeypatch.setattr(actions, 'mover', lambda: move)
    monkeypatch.setattr(actions, 'mouse_button', button)
    step = {'drag': [100, 100], 'to': [400, 100]} if entry == 'drag' else {'path': [[100, 100], [400, 100]]}
    with pytest.raises(UIError, match='blocked release'):
        actions.run_step(step, entry)
    assert events[-2:] == [('button', False), ('restore', (900, 700))]


@pytest.mark.parametrize('step', [
    {'click': 1, 'real': True}, {'dclick': [1, 2], 'real': False, 'stay': True},
    {'rclick': {'name': 'A'}, 'real': True}, {'invoke': 1, 'real': True},
    {'drag': 1, 'to': 2, 'background': True, 'stay': False},
    {'path': [[1, 2], [3, 4]], 'background': True, 'smooth': True, 'closed': True},
])
def test_new_step_keys_validate_and_survive_recording(step):
    op = actions.validate_step(step)
    if not isinstance(step[op], int) and not isinstance(step.get('to'), int):
        assert actions.to_selectors(step, op)[0] == step
    for key in ('real', 'background'):
        if key in step:
            with pytest.raises(UIError, match=key):
                actions.validate_step({**step, key: 'yes'})


def test_text_fields_get_a_real_focus_click_not_a_pattern(input_rig, monkeypatch):
    events, _ = input_rig
    pattern = SimpleNamespace(DoDefaultAction=lambda: events.append(('pattern', 'legacy')), DefaultAction='')
    control = SimpleNamespace(ControlTypeName='EditControl', GetPattern=lambda pid: pattern)
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(PatternId=SimpleNamespace(LegacyIAccessiblePattern=1)))
    monkeypatch.setattr(uia, 'control_for', lambda target: (control, None))
    assert actions.run_step({'click': 1}, 'click') == 'click via message'
    assert ('pattern', 'legacy') not in events


def test_empty_default_action_is_not_a_click(input_rig, monkeypatch):
    events, _ = input_rig
    pattern = SimpleNamespace(DoDefaultAction=lambda: events.append(('pattern', 'legacy')), DefaultAction='')
    control = SimpleNamespace(ControlTypeName='TextControl',
                              GetPattern=lambda pid: pattern if pid == 'LegacyIAccessible' else None)
    names = ('Invoke', 'Toggle', 'SelectionItem', 'ExpandCollapse', 'LegacyIAccessible')
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(PatternId=SimpleNamespace(**{n + 'Pattern': n for n in names})))
    monkeypatch.setattr(uia, 'control_for', lambda target: (control, None))
    assert actions.run_step({'click': 1}, 'click') == 'click via message'


def test_click_falls_back_to_real_mouse_when_the_window_refuses_focus(input_rig, monkeypatch):
    events, u32 = input_rig
    u32.GetForegroundWindow = Call(lambda: 99)
    monkeypatch.setattr(actions, 'foreground_root', lambda: 99)
    monkeypatch.setattr(uia, 'focus_window', lambda w: (_ for _ in ()).throw(UIError('refused')))
    monkeypatch.setattr(actions, 'real_click', lambda x, y, op, stay: events.append(('real', op)))
    assert actions.run_step({'click': [300, 200]}, 'click') == 'click via real mouse (window did not take focus)'
    assert ('real', 'click') in events and not any(e[0] == 'message' for e in events)
    assert actions.KEY_TARGET[0] == 10


def test_typing_refuses_when_the_clicked_window_lost_focus(monkeypatch):
    sent = []
    monkeypatch.setattr(actions, 'KEY_TARGET', [10])
    monkeypatch.setattr(actions, 'foreground_root', lambda: 77)
    monkeypatch.setattr(actions, 'window_title', lambda hwnd: {10: 'Notepad', 77: 'Claude'}[hwnd])
    monkeypatch.setattr(actions.ctypes.windll.user32, 'IsWindow', lambda hwnd: True)
    monkeypatch.setattr(uia, 'focus_window', lambda w: (_ for _ in ()).throw(UIError('refused')))
    monkeypatch.setattr(actions, 'type_text', sent.append)
    monkeypatch.setattr(actions, 'press', sent.append)
    from win_fast import guard
    monkeypatch.setattr(guard, 'check', lambda target: None)
    with pytest.raises(UIError, match='keyboard focus is on "Claude", not on "Notepad"; nothing was typed'):
        actions.run_step({'type': 'hallo'}, 'type')
    with pytest.raises(UIError, match='nothing was typed'):
        actions.run_step({'key': 'ctrl+s'}, 'key')
    assert sent == []
    monkeypatch.setattr(actions, 'foreground_root', lambda: 10)
    assert actions.run_step({'type': 'hallo'}, 'type') == 'type 5 chars'
    assert sent == ['hallo']


def test_text_field_gets_keyboard_focus_without_any_mouse(input_rig, monkeypatch):
    events, _ = input_rig
    field = SimpleNamespace(ControlTypeName='EditControl', HasKeyboardFocus=False)
    field.SetFocus = lambda: setattr(field, 'HasKeyboardFocus', True) or events.append(('setfocus',))
    monkeypatch.setattr(uia, 'control_for', lambda target: (field, None))
    assert actions.run_step({'click': {'name': 'Nachricht'}}, 'click') == 'click via focus'
    assert ('setfocus',) in events and not any(e[0] == 'message' for e in events)


def test_field_that_ignores_the_message_click_gets_a_real_click(input_rig, monkeypatch):
    events, _ = input_rig
    field = SimpleNamespace(ControlTypeName='EditControl', HasKeyboardFocus=False, SetFocus=lambda: None)
    monkeypatch.setattr(uia, 'control_for', lambda target: (field, None))
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(ControlFromPoint=lambda x, y: field))
    monkeypatch.setattr(actions, 'real_click', lambda x, y, op, stay: events.append(('real', op)))
    assert actions.run_step({'click': {'name': 'Nachricht'}}, 'click') == 'click via real mouse (field did not take focus)'
    assert any(e[0] == 'message' for e in events) and ('real', 'click') in events


def test_fit_keeps_windows_inside_and_only_moves_misplaced_ones():
    work = (0, 0, 1920, 1040)
    assert actions.fit((100, 100, 900, 700), work) is None
    assert actions.fit((1500, 600, 2300, 1200), work) == (1120, 440, 800, 600)
    assert actions.fit((-400, -50, 400, 550), work) == (0, 0, 800, 600)
    assert actions.fit((-10, 0, 3000, 2000), work) == (0, 0, 1920, 1040)
    assert actions.fit((-5, -5, 1925, 1045), work) is None


def test_mark_fades_in_holds_and_fades_out():
    from win_fast.cursor import MARK_IN, MARK_OUT, mark_alpha
    assert mark_alpha(0, 0.6) == 0 and mark_alpha(MARK_IN / 2, 0.6) == pytest.approx(0.5)
    assert mark_alpha(MARK_IN + 0.3, 0.6) == 1
    assert mark_alpha(MARK_IN + 0.6 + MARK_OUT / 2, 0.6) == pytest.approx(0.5)
    assert mark_alpha(MARK_IN + 0.6 + MARK_OUT + 1, 0.6) == 0


def test_web_list_item_gets_a_real_click_not_a_fake_pattern(input_rig, monkeypatch):
    events, _ = input_rig
    legacy = SimpleNamespace(DoDefaultAction=lambda: events.append(('pattern', 'legacy')), DefaultAction='Klicken')
    item = SimpleNamespace(ControlTypeName='ListItemControl', FrameworkId='Chrome',
                           GetPattern=lambda pid: legacy if pid == 'LegacyIAccessible' else None)
    names = ('Invoke', 'Toggle', 'SelectionItem', 'ExpandCollapse', 'LegacyIAccessible')
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(PatternId=SimpleNamespace(**{n + 'Pattern': n for n in names})))
    monkeypatch.setattr(uia, 'control_for', lambda target: (item, None))
    monkeypatch.setattr(actions, 'real_click', lambda x, y, op, stay: events.append(('real', op)))
    assert actions.run_step({'click': {'name': 'David'}}, 'click') == 'click via real mouse (web content ignores messages)'
    assert ('pattern', 'legacy') not in events and ('real', 'click') in events
    assert not any(e[0] == 'message' for e in events)


def test_web_button_still_uses_invoke(input_rig, monkeypatch):
    events, _ = input_rig
    invoke = SimpleNamespace(Invoke=lambda: events.append(('pattern', 'invoke')))
    button = SimpleNamespace(ControlTypeName='ButtonControl', FrameworkId='Chrome',
                             GetPattern=lambda pid: invoke if pid == 'Invoke' else None)
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(PatternId=SimpleNamespace(InvokePattern='Invoke')))
    monkeypatch.setattr(uia, 'control_for', lambda target: (button, None))
    assert actions.run_step({'click': {'name': 'Senden'}}, 'click') == 'click via Invoke'


def test_setting_a_web_field_types_with_soft_line_breaks(monkeypatch):
    field = SimpleNamespace(ControlTypeName='EditControl', FrameworkId='Chrome')
    done = []
    monkeypatch.setattr(uia, 'control_for', lambda target: (field, None))
    monkeypatch.setattr(actions, 'ghost', lambda c, pulse=True: None)
    monkeypatch.setattr(actions, 'show', lambda c, label: None)
    monkeypatch.setattr(actions, 'click', lambda target, *a, **k: done.append(('click',)))
    monkeypatch.setattr(actions, 'ensure_keyboard', lambda: None)
    monkeypatch.setattr(actions, 'press', lambda combo: done.append(('key', combo)))
    monkeypatch.setattr(actions, 'type_text', lambda text: done.append(('type', text)))
    assert actions._set_value(5, 'Zeile eins\nZeile zwei') == 'typed 21 chars (web field)'
    assert done == [('click',), ('key', 'ctrl+a'), ('type', 'Zeile eins'), ('key', 'shift+enter'), ('type', 'Zeile zwei')]


def test_forgiving_step_fields():
    assert actions.validate_step({'key': 'ctrl+v', 'real': True}) == 'key'
    assert actions.validate_step({'type': 'x', 'real': True}) == 'type'
    assert actions.validate_step({'wait_for': {'name': 'Suchen'}, 'timeout': 15}) == 'wait_for'
