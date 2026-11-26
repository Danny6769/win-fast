import pytest
from types import SimpleNamespace

from win_fast import actions, macros, uia
from win_fast.uia import Rec, Registry, UIError


def rec(kind='Button', name='Save', aid='', runtime=(1, 2), rect=(0, 0, 100, 20), **kw):
    return Rec(kind=kind, name=name, rect=rect, aid=aid, runtime=runtime, **kw)


def test_line_format_and_truncation():
    r = rec(name='a|b ' + 'x' * 80, value='v' * 60, toggle=1, focus=True)
    r.id = 7
    line = r.line()
    assert line.startswith('7|Button|a/b ')
    assert '|50,10|v=' in line and line.endswith('|on|focus')
    assert len(line.split('|')[2]) == 60


def test_registry_ids_stable_and_selector():
    reg = Registry()
    a = rec(aid='btnSave')
    b = rec(name='Cancel', runtime=(9,))
    assert reg.add(a, 100, 'Editor') == 1
    assert reg.add(b, 100, 'Editor') == 2
    assert reg.add(rec(runtime=(1, 2), aid='btnSave'), 100, 'Editor') == 1
    assert reg.add(rec(runtime=(1, 2)), 200, 'Other') == 3
    assert reg.add(rec(runtime=()), 100, 'Editor') == 0
    assert reg.selector(1) == {'type': 'Button', 'aid': 'btnSave', 'name': 'Save', 'window': 'Editor'}
    with pytest.raises(UIError):
        reg.get(99)


def test_match_prefers_exact_then_substring_and_index():
    recs = [rec(name='Save as'), rec(name='Save'), rec(kind='Edit', name='Save'), rec(name='Autosave', aid='x')]
    assert uia.match(recs, {'name': 'save', 'type': 'Button'}).name == 'Save'
    assert uia.match(recs, {'name': 'sav', 'type': 'button'}).name == 'Save as'
    assert uia.match(recs, {'name': 'sav', 'type': 'Button', 'index': 2}).name == 'Autosave'
    assert uia.match(recs, {'aid': 'x'}).name == 'Autosave'
    assert uia.match(recs, {'name': 'nope'}) is None


@pytest.mark.parametrize('sel', [{}, {'window': 'x'}, {'name': 1}, {'name': 'a', 'index': -1}, {'name': 'a', 'foo': 1}, 'Save'])
def test_bad_selectors(sel):
    with pytest.raises(UIError):
        uia.validate_selector(sel)


def test_choose_window_prefers_foreground_then_exact():
    titles = ['notes.txt – Notepad', 'Notepad', 'Unbenannt – Notepad', 'Claude']
    assert uia.choose(titles, 'notepad') == 1
    assert uia.choose(titles, 'notepad', foreground_index=2) == 2
    assert uia.choose(titles, 'notepad', foreground_index=3) == 1
    assert uia.choose(titles, 'unbenannt') == 2
    assert uia.choose(titles, 'word') is None


def test_alternatives_and_points():
    assert uia.as_alternatives({'name': 'A'}) == [{'name': 'A'}]
    assert uia.as_alternatives([{'name': 'A'}, {'name': 'B'}]) == [{'name': 'A'}, {'name': 'B'}]
    assert uia.as_alternatives([1, 2]) is None and uia.as_alternatives([]) is None
    assert uia.is_point([1, 2.5]) and not uia.is_point([{'name': 'A'}, {'name': 'B'}])


def test_validate_alternatives_optional_and_wait_list():
    assert actions.validate_step({'invoke': [{'name': 'Titel und Inhalt'}, {'name': 'Inhalt'}]}) == 'invoke'
    assert actions.validate_step({'click': [{'name': 'A'}, {'type': 'Button'}], 'optional': True}) == 'click'
    assert actions.validate_step({'wait_for': [{'name': 'A', 'timeout': 2}, {'type': 'Edit', 'window': 'X'}]}) == 'wait_for'
    with pytest.raises(UIError):
        actions.validate_step({'key': 'enter', 'optional': 'yes'})
    with pytest.raises(UIError):
        actions.validate_step({'invoke': [{'name': 'A'}, {'foo': 1}]})
    sels, timeout = actions.wait_selectors([{'name': 'A', 'timeout': 2}, {'type': 'Edit', 'timeout': 7}])
    assert sels == [{'name': 'A'}, {'type': 'Edit'}] and timeout == 7
    assert actions.step_selectors({'type': 'x', 'into': [{'name': 'A'}, {'name': 'B'}]}, 'type') == [{'name': 'A'}, {'name': 'B'}]


def test_similar_suggestions():
    recs = [rec(kind='Image', name='Titeltextfeld'), rec(kind='Image', name='Untertitel-Textfeld'),
            rec(kind='ListItem', name='Inhalt'), rec(kind='Button', name='Speichern')]
    names = [r.name for r in uia.similar('Inhaltsplatzhalter', recs)]
    assert 'Inhalt' in names and 'Speichern' not in names
    assert uia.similar('Titel und Inhalt', recs, 'ListItem')[0].name == 'Inhalt'


def test_pick_new_window():
    baseline = {1, 2}
    wins = [(1, 'Tabelle_alt.docx - Word', 900, False, False),
            (4, 'Dokument1 - Word', 1000, False, False),
            (3, 'powershell.exe', 3000, False, False),
            (5, 'Speichern unter', 500, True, False),
            (6, 'Tooltip', 2000, False, True),
            (7, '', 5000, False, False)]
    assert uia.pick_new(wins, baseline) == 4
    assert uia.pick_new(wins[:1], baseline) == 0
    uia.NEW.update(baseline=None, handle=0)
    with pytest.raises(UIError, match='run step'):
        uia.resolve_new()


def test_act_resume_flow(monkeypatch):
    from win_fast import server
    calls = []

    def fake_run(steps, window='focused', record=False, allow_id=True, start_no=1):
        calls.append((list(steps), start_no))
        if len(calls) == 1:
            return False, [f'ok {start_no} a', f'step {start_no + 1} failed: x'], [{'key': 'a'}], [], 1
        return True, [f'ok {start_no + i} s' for i in range(len(steps))], [{'key': 'fixed'}, {'key': 'c'}], [], None

    saved = {}
    monkeypatch.setattr(server.actions, 'run_steps', fake_run)
    monkeypatch.setattr(server.macros, 'save', lambda name, steps, desc, params: saved.update(name=name, steps=steps) or 'saved')
    monkeypatch.setattr(server.macros, 'show', lambda steps: '')
    plan = [{'key': 'a'}, {'key': 'b'}, {'key': 'c'}]
    out = server._act(plan, 'focused', False, 'm1', None, shot=False)
    assert 'act_resume' in out and server.PENDING['no'] == 2
    assert server.PENDING['steps'] == [{'key': 'b'}, {'key': 'c'}]
    out = server._resume([{'key': 'fixed'}], False, False)
    assert calls[1] == ([{'key': 'fixed'}, {'key': 'c'}], 2)
    assert saved == {'name': 'm1', 'steps': [{'key': 'a'}, {'key': 'fixed'}, {'key': 'c'}]}
    assert not server.PENDING
    with pytest.raises(UIError, match='nothing to resume'):
        server._resume(None, False, False)


def test_guard_decisions():
    from win_fast import guard
    popup = [rec(kind='Text', name='example.com möchte: Benachrichtigungen anzeigen'),
             rec(kind='Button', name='Zulassen'), rec(kind='Button', name='Blockieren'), rec(kind='Button', name='Schließen')]
    kind, b = guard.decide(popup, popup=True)
    assert kind == 'permission' and b.name == 'Blockieren'
    only_close = [popup[0], rec(kind='Button', name='Zulassen'), rec(kind='Button', name='Schließen')]
    assert guard.decide(only_close, popup=True)[1].name == 'Schließen'
    assert guard.decide(popup, popup=False) is None
    cookies = [rec(kind='Text', name='Wir verwenden Cookies'), rec(kind='Button', name='Alle akzeptieren'),
               rec(kind='Button', name='Alle ablehnen')]
    kind, b = guard.decide(cookies, popup=False)
    assert kind == 'cookies' and b.name == 'Alle ablehnen'
    assert guard.decide([rec(kind='Text', name='Cookies'), rec(kind='Button', name='Alle akzeptieren')], False) is None
    save = [rec(kind='Text', name='Möchten Sie die Änderungen speichern?'), rec(kind='Button', name='Nicht speichern'),
            rec(kind='Button', name='Schließen')]
    assert guard.decide(save, popup=True) is None
    app_window = [rec(kind='Text', name='Protokoll: Benachrichtigung=blockiert Cookies=abgelehnt'),
                  rec(kind='Button', name='Uebernehmen'), rec(kind='Button', name='Schließen'),
                  rec(kind='Button', name='Ablehnen')]
    assert guard.decide(app_window, popup=True) is None
    assert guard.decide(app_window, popup=False) is None


def test_parse_key():
    assert actions.parse_key('ctrl+shift+s') == [0x11, 0x10, ord('S')]
    assert actions.parse_key('F5') == [0x74]
    for bad in ['', 's+ctrl', 'ctrl+ctrl', 'hyper+x']:
        with pytest.raises(UIError):
            actions.parse_key(bad)


@pytest.mark.parametrize('names,vk', [
    ('plus add numplus', 0x6B), ('minus subtract numminus', 0x6D), ('multiply', 0x6A),
    ('divide', 0x6F), ('decimal', 0x6E), ('printscreen prtsc', 0x2C), ('pause', 0x13),
    ('capslock', 0x14), ('numlock', 0x90), ('scrolllock', 0x91), ('volumeup', 0xAF),
    ('volumedown', 0xAE), ('volumemute', 0xAD), ('playpause', 0xB3), ('nexttrack', 0xB0),
    ('prevtrack', 0xB1), ('browserback', 0xA6), ('browserforward', 0xA7), ('menu', 0x5D),
    ('pgup', 0x21), ('pgdn', 0x22),
] + [(f'num{i}', 0x60 + i) for i in range(10)] + [(f'f{i}', 0x6F + i) for i in range(13, 25)])
def test_key_names(names, vk):
    for name in names.split():
        assert actions.parse_key(name.upper()) == [vk]


@pytest.mark.parametrize('combo,char,value,expected', [
    ('=', '=', 0x0130, [0x10, 0x30]), ('+', '+', 0x00BB, [0xBB]),
    ('ctrl++', '+', 0x00BB, [0x11, 0xBB]), ('#', '#', 0x00BF, [0xBF]),
    ('/', '/', 0x0137, [0x10, 0x37]), ('?', '?', 0x01DB, [0x10, 0xDB]),
    ('<', '<', 0x00E2, [0xE2]), ('shift+=', '=', 0x0130, [0x10, 0x30]),
    ('ctrl+alt+@', '@', 0x0651, [0x11, 0x12, 0x51]),
    ('Ä', 'Ä', 0x01DE, [0x10, 0xDE]), ('€', '€', 0x0745, [0x10, 0x11, 0x12, 0x45]),
])
def test_layout_keys(monkeypatch, combo, char, value, expected):
    calls = []
    monkeypatch.setattr(actions.ctypes.windll.user32, 'VkKeyScanW', lambda c: calls.append(c) or value)
    assert actions.parse_key(combo) == expected
    assert calls == [char]


def test_legacy_keys_and_unknown_message(monkeypatch):
    monkeypatch.setattr(actions.ctypes.windll.user32, 'VkKeyScanW', lambda c: -1)
    for char, vk in [('a', 0x41), ('7', 0x37), (',', 0xBC), ('.', 0xBE), ('-', 0xBD)]:
        assert actions.parse_key(char) == [vk]
    for key in ['hyper', '?']:
        with pytest.raises(UIError) as exc:
            actions.parse_key(key)
        message = str(exc.value)
        assert message.startswith(f'unknown key "{key}"; valid names: ')
        assert message.split(';')[1] == ' valid names: ' + ','.join(sorted(actions.KEYS.keys() | actions.ZOOM.keys()))
        assert message.endswith('any single printable character works') and '\n' not in message


@pytest.mark.parametrize('alias,key', [('zoomin', 0x6B), ('zoomout', 0x6D), ('zoomreset', 0x30)])
def test_zoom_aliases(alias, key):
    assert actions.parse_key(alias) == [0x11, key]
    assert actions.parse_key('ctrl+' + alias) == [0x11, key]
    assert actions.parse_key('shift+' + alias.upper()) == [0x10, 0x11, key]
    with pytest.raises(UIError):
        actions.parse_key(alias + '+s')


def test_unknown_key_names_reach_act_result(monkeypatch):
    monkeypatch.setattr(actions, '_guard_events', lambda: [])
    monkeypatch.setattr(uia, 'diagnose', lambda sels: [])
    ok, lines, _, _, _ = actions.run_steps([{'key': 'hyper'}])
    assert not ok and 'zoomreset' in lines[0]
    assert lines[0].endswith('any single printable character works')


@pytest.mark.parametrize('rect,expected', [
    ((-32000, -32000, -31000, -31000), False), ((-5000, 0, -4000, 1000), False),
    ((-1000, 0, -500, 500), True), ((1900, 0, 2000, 500), True), ((0, 0, 0, 0), False),
])
def test_on_screen_uses_monitor_intersection(monkeypatch, rect, expected):
    def get_rect(handle, out):
        out._obj.left, out._obj.top, out._obj.right, out._obj.bottom = rect
        return True
    def monitor(out, flags):
        assert flags == 0
        r = out._obj
        return int(r.right > -1920 and r.left < 1920 and r.bottom > 0 and r.top < 1080)
    monkeypatch.setattr(uia.ctypes.windll.user32, 'GetWindowRect', get_rect)
    monkeypatch.setattr(uia.ctypes.windll.user32, 'MonitorFromRect', monitor)
    assert uia.on_screen(1) is expected


def test_process_window_and_resolution(monkeypatch):
    wins = [(h, '', area, False, False) for h, area in [(1, 50), (2, 100), (3, 500), (4, 900), (5, 1000)]]
    monkeypatch.setattr(uia, '_top_windows', lambda: wins)
    monkeypatch.setattr(uia, 'window_pid', lambda h: 42 if h != 5 else 99)
    monkeypatch.setattr(uia, 'cloaked', lambda h: h == 3)
    monkeypatch.setattr(uia, 'on_screen', lambda h: h != 4)
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(ControlFromHandle=lambda h: ('control', h)))
    monkeypatch.setattr(uia.ctypes.windll.user32, 'IsWindow', lambda h: h in range(1, 6))
    for window in ['pid:42', ' PID:42 ', '2', '0x2']:
        assert uia.resolve_window(window) == ('control', 2)
    for window in ['pid:', 'pid:no', 'pid:-1', 'pid:0', 'pid:4294967296']:
        with pytest.raises(UIError, match='positive decimal process id'):
            uia.resolve_window(window)
    with pytest.raises(UIError, match='no visible window for pid:7'):
        uia.resolve_window('pid:7')


def test_pid_falls_back_to_a_minimized_window(monkeypatch):
    wins = [(7, 'Paint', 300, False, False), (8, 'Tool', 40, False, False)]
    monkeypatch.setattr(uia, '_top_windows', lambda: wins)
    monkeypatch.setattr(uia, 'window_pid', lambda h: 42)
    monkeypatch.setattr(uia, 'cloaked', lambda h: False)
    monkeypatch.setattr(uia, 'on_screen', lambda h: False)
    monkeypatch.setattr(uia.ctypes.windll.user32, 'IsIconic', lambda h: h == 8)
    assert uia.process_window(42) == 8


@pytest.mark.parametrize('window', ['Editor', '2', '0x2', 'pid:42'])
def test_focus_window_accepts_all_forms(monkeypatch, window):
    from win_fast import server
    focused = []
    control = SimpleNamespace(NativeWindowHandle=2, Name='Editor')
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(
        GetForegroundWindow=lambda: 2, SetForegroundWindow=focused.append, ControlFromHandle=lambda h: control))
    monkeypatch.setattr(uia, 'pick_window', lambda title: control)
    monkeypatch.setattr(uia, 'process_window', lambda pid: 2)
    monkeypatch.setattr(uia.ctypes.windll.user32, 'IsWindow', lambda h: True)
    monkeypatch.setattr(uia.ctypes.windll.user32, 'IsIconic', lambda h: False)
    monkeypatch.setattr(server, 'ui', lambda label, fn, *args: fn(*args))
    assert server.focus_window(window) == 'win 2 "Editor"'
    assert focused == [2]


@pytest.mark.parametrize('foreground,expected', [(1, 3), (2, 3), (3, 3), (4, 4), (99, 3)])
def test_pick_window_prefers_on_screen(monkeypatch, foreground, expected):
    wins = [(h, title, 100, False, False) for h, title in [(1, 'Editor'), (2, 'Editor'), (3, 'Editor'), (4, 'Editor - notes')]]
    monkeypatch.setattr(uia, '_top_windows', lambda: wins)
    monkeypatch.setattr(uia, 'cloaked', lambda h: h == 2)
    monkeypatch.setattr(uia, 'on_screen', lambda h: h != 1)
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(GetForegroundWindow=lambda: foreground, ControlFromHandle=lambda h: h))
    assert uia.pick_window('editor') == expected


@pytest.mark.parametrize('window_class', ['winfast_dot', 'winfast_cursor', 'winfast_notice', 'winfast_island'])
def test_focused_skips_overlays(monkeypatch, window_class):
    classes = {1: 'Application', 2: window_class, 3: 'winfast_cursor', 4: 'Cloaked', 5: 'Offscreen', 6: 'Application'}
    def get_class(handle, buf, size):
        buf.value = classes[handle.value]
        return len(buf.value)
    monkeypatch.setattr(uia.ctypes.windll.user32, 'GetClassNameW', get_class)
    monkeypatch.setattr(uia.ctypes.windll.user32, 'IsWindow', lambda h: True)
    monkeypatch.setattr(uia, '_top_windows', lambda: [(h, '', 100, False, False) for h in classes])
    monkeypatch.setattr(uia, 'cloaked', lambda h: h == 4)
    monkeypatch.setattr(uia, 'on_screen', lambda h: h != 5)
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(GetForegroundWindow=lambda: 2, ControlFromHandle=lambda h: h))
    assert uia.resolve_window('focused') == 6
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(GetForegroundWindow=lambda: 1, ControlFromHandle=lambda h: h))
    assert uia.resolve_window('focused') == 1


def test_windows_listing(monkeypatch):
    from win_fast import server
    wins = [(h, title, 100, False, False) for h, title in [(1, 'Report|Editor'), (2, 'Other'), (3, 'Hidden')]]
    calls = []
    monkeypatch.setattr(uia, '_top_windows', lambda: wins)
    monkeypatch.setattr(uia, 'focused_handle', lambda: 1)
    monkeypatch.setattr(uia, 'window_pid', lambda h: 42)
    monkeypatch.setattr(uia, 'process_exe', lambda pid: calls.append(pid) or 'editor.exe')
    monkeypatch.setattr(uia, 'cloaked', lambda h: h == 3)
    monkeypatch.setattr(uia, 'on_screen', lambda h: h == 1)
    monkeypatch.setattr(uia, 'on_ui_thread', lambda fn, *args: fn(*args))
    assert server.windows('EDITOR.EXE') == '1|42|editor.exe|Report/Editor|on-screen|focused\n2|42|editor.exe|Other|off-screen'
    assert calls == [42]
    assert server.windows('REPORT') == '1|42|editor.exe|Report/Editor|on-screen|focused'
    assert server.windows('missing') == ''


def test_validate_step():
    assert actions.validate_step({'click': 3}) == 'click'
    assert actions.validate_step({'click': [10, 20]}) == 'click'
    assert actions.validate_step({'click': {'name': 'OK'}}) == 'click'
    assert actions.validate_step({'type': 'hi', 'into': {'type': 'Edit'}, 'clear': True}) == 'type'
    assert actions.validate_step({'wait_for': {'name': 'Saved', 'timeout': 2}}) == 'wait_for'
    for bad in [{'click': 1, 'key': 'a'}, {'invoke': [1, 2]}, {'sleep': 9}, {'type': 'x', 'foo': 1},
                {'wait_for': {}}, {'click': True}, 'click']:
        with pytest.raises(UIError):
            actions.validate_step(bad)
    with pytest.raises(UIError):
        actions.validate_step({'click': 3}, allow_id=False)


def test_to_selectors_converts_ids(monkeypatch):
    reg = Registry()
    reg.add(rec(name='Datei', kind='MenuItem', runtime=(5,)), 1, 'Editor')
    monkeypatch.setattr(uia, 'registry', reg)
    s, warn = actions.to_selectors({'click': 1}, 'click')
    assert s == {'click': {'type': 'MenuItem', 'name': 'Datei', 'window': 'Editor'}} and warn is None
    s, warn = actions.to_selectors({'type': 'x', 'into': 1}, 'type')
    assert s['into']['name'] == 'Datei'
    _, warn = actions.to_selectors({'click': [1, 2]}, 'click')
    assert 'coordinates' in warn


def test_placeholders_and_substitute():
    steps = [{'type': 'Hello {who}, file {file}'}, {'click': {'name': '{btn}', 'type': 'Button'}}]
    assert macros.placeholders(steps) == {'who', 'file', 'btn'}
    out = macros.substitute(steps, {'who': 'Leo', 'file': 'a.txt', 'btn': 'OK'})
    assert out == [{'type': 'Hello Leo, file a.txt'}, {'click': {'name': 'OK', 'type': 'Button'}}]


def test_macro_store_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv('WIN_FAST_MACROS', str(tmp_path / 'm.json'))
    assert macros.listing() == 'no macros saved'
    steps = [{'focus': 'Editor'}, {'type': '{text}'}, {'key': 'ctrl+s'}]
    assert 'saved macro note(text)' in macros.save('note', steps, 'write note', ['text'])
    assert macros.listing() == 'note(text) - write note - 3 steps'
    assert macros.expand('note', {'text': 'hi'})[1] == {'type': 'hi'}
    with pytest.raises(UIError, match='needs: text'):
        macros.expand('note', {})
    with pytest.raises(UIError, match='no macro'):
        macros.expand('other', {})
    assert macros.delete('note') == 'deleted macro note'
    assert macros.listing() == 'no macros saved'


def test_macro_validation(tmp_path, monkeypatch):
    monkeypatch.setenv('WIN_FAST_MACROS', str(tmp_path / 'm.json'))
    with pytest.raises(UIError, match='selectors'):
        macros.save('bad', [{'click': 4}])
    with pytest.raises(UIError, match='not declared'):
        macros.save('bad', [{'type': '{x}'}])
    with pytest.raises(UIError, match='macro name'):
        macros.save('bad name!', [{'key': 'enter'}])


def test_parametrize_recorded():
    from win_fast.server import _parametrize
    out = _parametrize([{'type': 'C:/tmp/report.pdf'}, {'click': {'name': 'report.pdf'}}], {'file': 'report.pdf'})
    assert out == [{'type': 'C:/tmp/{file}'}, {'click': {'name': '{file}'}}]


def test_desktop_progress_names_steps_and_hides_typed_content(monkeypatch):
    from win_fast import server

    shown = []
    monkeypatch.setattr(server, '_activity', ('working', '', ''))
    monkeypatch.setattr(server, '_step_number', '')
    monkeypatch.setattr(server.overlay, 'state', lambda mode, label: shown.append((mode, label)))
    server._progress(1, 3, 'run', {'run': r'C:\Windows\System32\notepad.exe', 'args': 'geheim'})
    server._progress(2, 3, 'wait_for', {'wait_for': [{'name': 'Speichern unter', 'timeout': 2}]})
    server._waiting(False)
    server._progress(3, 3, 'type', {'type': 'geheim', 'into': {'name': 'Dateiname'}})
    server._waiting(True)
    server._waiting(False)
    assert shown == [
        ('working', '1/3 · Öffne notepad.exe'),
        ('waiting', '2/3 · Warte auf Speichern unter'),
        ('working', '3/3 · Tippe Text: Dateiname'),
        ('waiting', '3/3 · Warte auf Dateiname'),
        ('working', '3/3 · Tippe Text: Dateiname'),
    ]


@pytest.mark.parametrize('kind,pats,readonly,expected', [
    ('Document', (), False, True), ('Document', (), True, False),
    ('Edit', (), True, True), ('Button', (), False, True),
    ('StatusBar', ('Value',), True, False), ('Group', ('Value',), True, False),
    ('Text', ('Value',), True, False), ('Text', ('Value',), False, True),
    ('Group', ('Scroll', 'RangeValue'), False, False),
] + [('Custom', (p,), True, True) for p in ('Invoke', 'Toggle', 'ExpandCollapse', 'SelectionItem')])
def test_is_interactive(kind, pats, readonly, expected):
    assert uia.is_interactive(kind, frozenset(pats), readonly) is expected


def test_noise_and_root_exception():
    row = rec(kind='ListItem')
    cell = rec(kind='Edit', parent=row)
    assert uia.noise(cell) and not uia.noise(cell, row)
    cell.focus = True
    assert not uia.noise(cell)
    for kind in ('Text', 'Image'):
        assert uia.noise(rec(kind=kind, parent=rec(kind='DataItem')))
    assert not uia.noise(rec(kind='Button', parent=row))
    bar = rec(kind='ScrollBar')
    assert uia.noise(rec(parent=bar)) and not uia.noise(rec(parent=bar), bar)
    assert not uia.noise(rec())


def test_line_states_preserve_old_output():
    assert rec().line() == '0|Button|Save|50,10'
    assert rec(value='ok', toggle=0, focus=True).line() == '0|Button|Save|50,10|v=ok|off|focus'
    assert rec(toggle=1, expand=1, selected=True, focus=True, enabled=False).line() == (
        '0|Button|Save|50,10|on|open|sel|focus|disabled')
    assert rec(expand=2).line().endswith('|open')
    assert rec(expand=0).line().endswith('|closed')
    assert rec(expand=3).line() == rec().line()


def test_outline_wrapper_chain_minimum_indent_and_limit():
    outer = rec(kind='Window', name='', id=1, interactive=False)
    wrapper = rec(kind='Pane', name='Wrapper', id=2, parent=outer, interactive=False)
    group = rec(kind='Group', name='Main|tools', id=3, parent=wrapper, interactive=False)
    nested = rec(kind='ToolBar', name='Nested', id=4, parent=group, interactive=False)
    buttons = [rec(id=i + 5, parent=nested) for i in range(3)]
    extra = rec(id=8, parent=group)
    recs = [outer, wrapper, group, nested, *buttons, extra]
    assert uia.outline_lines(recs) == ['3|Group|Main/tools|n=4', ' 4|ToolBar|Nested|n=3']
    assert uia.outline_lines(recs, min_count=4) == ['3|Group|Main/tools|n=4']
    assert uia.outline_lines(recs, min_count=5) == []
    assert uia.outline_lines(recs, limit=1) == ['3|Group|Main/tools|n=4']
    assert uia.outline_lines(recs, limit=0) == []
    wrapper.name = group.name = nested.name = ''
    assert uia.outline_lines(recs) == ['3|Group||n=4', ' 4|ToolBar||n=3']
    row = rec(kind='ListItem', parent=group)
    assert uia.outline_lines([group, row, rec(kind='Edit', parent=row)]) == []


def test_ui_tree_filters_and_regions(monkeypatch):
    root = SimpleNamespace(NativeWindowHandle=9, Name='Editor',
                           BoundingRectangle=SimpleNamespace(width=lambda: 100, height=lambda: 80))
    group = rec(kind='Group', name='Tools', id=1, interactive=False)
    recs = [group, rec(kind='Button', name='Save', parent=group, id=2),
            rec(kind='Button', name='Save as', parent=group, id=3),
            rec(kind='Text', name='Save status', parent=group, id=4, interactive=False),
            rec(kind='ListItem', name='Saved row', parent=group, id=5)]
    recs.append(rec(kind='Edit', name='SAVE cell', parent=recs[-1], id=6))
    calls = []
    monkeypatch.setattr(uia, 'resolve_window', lambda w: root)
    monkeypatch.setattr(uia, 'scan', lambda c, interactive_only, **kw: calls.append((interactive_only, kw)) or (c, recs))
    monkeypatch.setattr(uia.ctypes.windll.user32, 'IsIconic', lambda h: False)
    out = uia.ui_tree(name='SaVe', type='BUTTONControl', max_items=1)
    assert out.splitlines() == ['win 9 "Editor" 100x80 2 matches', recs[1].line(), '... +1 more']
    assert calls[-1] == (False, {'deep': False})
    assert 'SAVE cell' in uia.ui_tree(name='save', type='edit')
    assert 'Save status' in uia.ui_tree(name='status')
    assert 'Saved row' in uia.ui_tree(type='ListItemControl')
    assert calls[-1] == (False, {'deep': True})
    out = uia.ui_tree(max_items=1)
    assert 'SAVE cell' not in out and 'Save status' not in out
    assert out.endswith('... +2 more\nregions (list one with ui_tree(root=id)):\n1|Group|Tools|n=3')
    assert uia.ui_tree(outline=True).splitlines() == ['win 9 "Editor" 100x80', '1|Group|Tools|n=3']
    assert 'SAVE cell' in uia.ui_tree(interactive_only=False)


def test_ui_tree_region_uses_registry_window_and_minimized_hint(monkeypatch):
    row = rec(kind='ListItem', name='Row', id=1)
    cell = rec(kind='Edit', parent=row, id=2)
    control = SimpleNamespace(NativeWindowHandle=0, Name='Row')
    reg = Registry()
    reg.add(row, 42, 'Window')
    monkeypatch.setattr(uia, 'registry', reg)
    monkeypatch.setattr(uia, 'control_for', lambda target: (control, row))
    calls = []
    monkeypatch.setattr(uia, 'scan', lambda c, *args, **kw: calls.append(kw) or (c, [row, cell]))
    assert uia.ui_tree(root={'name': 'Row'}).splitlines() == [
        'win 42 "Window" root 1|ListItem|Row', row.line(), cell.line()]
    assert calls == [{'deep': False, 'window': (42, 'Window')}]
    monkeypatch.setattr(uia, 'scan', lambda c, *args, **kw: (c, []))
    monkeypatch.setattr(uia.ctypes.windll.user32, 'IsIconic', lambda h: h == 42)
    assert uia.ui_tree(root=1).endswith('hint: window is minimized; positions are not valid and elements may be missing until focus_window')


def cached_element(kind, name='', **kw):
    values = {'type': kind, 'name': name, 'rect': (0, 0, 100, 20), 'runtime': (kind, name), 'enabled': True}
    values.update(kw)
    return SimpleNamespace(GetCachedPropertyValue=lambda pid: values.get(next(k for k, v in uia.PROPS.items() if v == pid), False))


def test_scan_builds_all_parents_states_and_hidden_records(monkeypatch):
    root = SimpleNamespace(NativeWindowHandle=0, Name='Inner')
    els = [(cached_element(1, 'Root'), None), (cached_element(2, 'Skipped', rect=(0, 0, 0, 0)), 0),
           (cached_element(3, 'Row', ExpandCollapse=True, expand=2, selected=True, enabled=False), 1),
           (cached_element(4, 'Cell', Value=True, readonly=True), 2),
           (cached_element(4, 'Hidden', rect=(0, 0, 0, 0), offscreen=True), 2)]
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(ControlTypeNames={1: 'PaneControl', 2: 'GroupControl', 3: 'ListItemControl', 4: 'EditControl'}))
    calls = []
    monkeypatch.setattr(uia, '_elements', lambda *args, **kw: calls.append(kw) or iter(els))
    reg = Registry()
    monkeypatch.setattr(uia, 'registry', reg)
    _, all_recs = uia.scan(root, False, window=(42, 'Editor'))
    top, row, cell = all_recs
    assert row.parent is top and cell.parent is row
    assert not top.interactive and row.interactive and cell.interactive
    assert row.expand == 2 and row.selected and not row.enabled
    assert cell.readonly and cell.expand is None and cell.patterns == frozenset({'Value'})
    assert all(e.window == 42 and e.title == 'Editor' for e in reg.entries.values())
    assert len(reg.entries) == 3
    assert [r.name for r in uia.scan(root)[1]] == ['Row']
    _, hidden = uia.scan(root, False, hidden=True)
    assert len(hidden) == 5 and hidden[-1].rect == (0, 0, 0, 0)
    assert hidden[2].parent is hidden[1]
    assert calls[-1]['hidden'] is True
    assert 'Scroll' not in uia.PATTERNS and 'RangeValue' not in uia.PATTERNS


def test_elements_breadth_first_parent_sequences_and_hidden_descent(monkeypatch):
    def element(kind, name, children=(), **kw):
        el = cached_element(kind, name, **kw)
        el.BuildUpdatedCache = lambda cache: el
        el.FindAllBuildCache = lambda *args: SimpleNamespace(Length=len(children), GetElement=children.__getitem__)
        return el
    off = element(2, 'Off', [element(4, 'Hidden')], offscreen=True)
    pane = element(2, 'Pane', [element(4, 'Visible')])
    grid = element(3, 'Grid', [element(4, 'Cell')])
    root = SimpleNamespace(Element=element(1, 'Root', [off, pane, grid]))
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(ControlTypeNames={1: 'WindowControl', 2: 'PaneControl', 3: 'DataGridControl', 4: 'EditControl'}))
    monkeypatch.setattr(uia, '_client', lambda: SimpleNamespace(CreateTrueCondition=lambda: True))
    monkeypatch.setattr(uia, '_cache', lambda: object())
    def names(**kw):
        return [(el.GetCachedPropertyValue(uia.PROPS['name']), parent) for el, parent in uia._elements(root, **kw)]
    assert names() == [('Root', None), ('Off', 0), ('Pane', 0), ('Grid', 0), ('Visible', 2)]
    assert names(hidden=True) == [('Root', None), ('Off', 0), ('Pane', 0), ('Grid', 0), ('Hidden', 1), ('Visible', 2)]
    assert names(hidden=True, deep=True)[-1] == ('Cell', 3)
    assert names(limit=2) == [('Root', None), ('Off', 0), ('Pane', 0)]


def test_scroll_view_hidden_lookup_through_control_for_and_find(monkeypatch):
    calls, viewed = [], []
    c = PatternControl({'ScrollItem': SimpleNamespace(ScrollIntoView=lambda wait: viewed.append(wait))})
    hidden = rec(kind='ListItem', name='Hidden', runtime=(9,))
    reg = Registry()
    reg.add(hidden, 42, 'Editor', c)
    root = SimpleNamespace(NativeWindowHandle=42)
    monkeypatch.setattr(uia, 'registry', reg)
    monkeypatch.setattr(uia, 'resolve_window', lambda window: root)
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(
        Control=SimpleNamespace(CreateControlFromElement=lambda el: el),
        PatternId=SimpleNamespace(ScrollItemPattern='ScrollItem')))
    monkeypatch.setattr(uia, 'scan', lambda root, only, deep, **kw: calls.append((only, deep, kw)) or (root, [hidden]))
    assert actions.scroll({'name': 'Hidden', 'window': 'Editor'}, 'view') == 'ScrollItem.ScrollIntoView'
    assert calls == [(False, True, {'hidden': True})] and viewed == [0]


def test_ui_tree_does_not_treat_first_child_as_missing_scan_root(monkeypatch):
    root = SimpleNamespace(NativeWindowHandle=42, Name='Editor', GetRuntimeId=lambda: (99,),
                           BoundingRectangle=SimpleNamespace(width=lambda: 100, height=lambda: 80))
    row = rec(kind='ListItem', runtime=(1,))
    cell = rec(kind='Edit', name='Cell', parent=row, runtime=(2,))
    monkeypatch.setattr(uia, 'resolve_window', lambda window: root)
    monkeypatch.setattr(uia, 'scan', lambda *args, **kw: (root, [row, cell]))
    assert uia.ui_tree().splitlines() == ['win 42 "Editor" 100x80', row.line()]


@pytest.mark.parametrize('step', [
    {'set': 'text', 'into': 1}, {'set': True, 'into': {'name': 'Check'}},
    {'set': 3.5, 'into': [{'name': 'A'}, {'name': 'B'}], 'optional': True},
    {'scroll': 1}, {'scroll': [10, 20], 'by': 'left', 'amount': 1.5},
    {'scroll': [{'name': 'List'}], 'by': 'view'},
] + [{'scroll': {'type': 'List'}, 'by': by, 'amount': 20} for by in ('up', 'down', 'right', 'top', 'bottom')])
def test_validate_set_scroll_good(step):
    assert actions.validate_step(step) in ('set', 'scroll')


@pytest.mark.parametrize('step', [
    {'set': 'x'}, {'set': [], 'into': 1}, {'set': None, 'into': 1}, {'set': 'x', 'into': [1, 2]},
    {'set': 'x', 'into': 1, 'clear': True}, {'set': 1, 'into': True},
    {'scroll': 1, 'by': 'sideways'}, {'scroll': 1, 'amount': 0}, {'scroll': 1, 'amount': 21},
    {'scroll': 1, 'amount': True}, {'scroll': 1, 'amount': '2'}, {'scroll': 1, 'amount': float('nan')},
    {'scroll': [1, 2], 'by': 'view'}, {'scroll': 1, 'into': 2}, {'scroll': True},
])
def test_validate_set_scroll_bad(step):
    with pytest.raises(UIError):
        actions.validate_step(step)


class PatternControl:
    def __init__(self, patterns=None, parent=None, children=(), name='', kind='ListItemControl'):
        self.patterns, self.parent, self.children = patterns or {}, parent, children
        self.Name, self.ControlTypeName = name, kind

    def GetPattern(self, pid):
        if pid not in self.patterns:
            raise RuntimeError('unsupported pattern')
        return self.patterns[pid]

    def GetParentControl(self):
        return self.parent

    def GetChildren(self):
        return self.children


def pattern_environment(monkeypatch, control):
    names = (*uia.PATTERNS, 'RangeValue', 'Scroll', 'ScrollItem')
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(PatternId=SimpleNamespace(**{n + 'Pattern': n for n in names})))
    calls = []
    monkeypatch.setattr(uia, 'control_for', lambda target, **kw: calls.append((target, kw)) or (control, rec()))
    monkeypatch.setattr(actions, 'ghost', lambda c, pulse=True: None)
    return calls


def test_set_toggle_reaches_state_or_refuses(monkeypatch):
    p = SimpleNamespace(ToggleState=0)
    calls = []
    def toggle(wait):
        calls.append(wait)
        p.ToggleState = {0: 2, 2: 1, 1: 0}[p.ToggleState]
    p.Toggle = toggle
    pattern_environment(monkeypatch, PatternControl({'Toggle': p}))
    assert actions.set_value(1, True) == 'Toggle on' and calls == [0, 0]
    assert actions.set_value(1, True) == 'Toggle on' and calls == [0, 0]
    assert actions.set_value(1, False) == 'Toggle off' and calls == [0, 0, 0]
    p.Toggle = lambda wait: calls.append(wait)
    with pytest.raises(UIError, match='cannot reach'):
        actions.set_value(1, True)
    assert len(calls) == 6


def test_set_range_text_numeric_fallback_and_readonly(monkeypatch):
    calls = []
    c = PatternControl({'RangeValue': SimpleNamespace(SetValue=lambda v, wait: calls.append((v, wait)))})
    pattern_environment(monkeypatch, c)
    assert actions.set_value(1, 12) == 'RangeValue.SetValue' and calls == [(12.0, 0)]
    c.patterns = {'Value': SimpleNamespace(IsReadOnly=False, SetValue=lambda v, wait: calls.append((v, wait)))}
    assert actions.set_value(1, 'hello') == 'Value.SetValue 5 chars'
    assert actions.set_value(1, 3.5) == 'Value.SetValue 3 chars'
    assert calls[-2:] == [('hello', 0), ('3.5', 0)]
    c.patterns['Value'].IsReadOnly = True
    with pytest.raises(UIError, match='no settable value'):
        actions.set_value(1, 'refused')
    assert len(calls) == 3
    with pytest.raises(UIError, match='no on/off state'):
        actions.set_value(1, True)


@pytest.mark.parametrize('pattern,value,method', [
    ('SelectionItem', True, 'Select'), ('SelectionItem', False, 'RemoveFromSelection'),
    ('ExpandCollapse', True, 'Expand'), ('ExpandCollapse', False, 'Collapse'),
])
def test_set_bool_selection_and_expansion(monkeypatch, pattern, value, method):
    calls = []
    pattern_environment(monkeypatch, PatternControl({pattern: SimpleNamespace(**{method: lambda wait: calls.append(wait)})}))
    assert actions.set_value(1, value) == f'{pattern}.{method}' and calls == [0]


def test_set_combo_exact_before_substring_and_collapse(monkeypatch):
    calls = []
    option = lambda name, pattern, method: PatternControl(
        {pattern: SimpleNamespace(**{method: lambda wait: calls.append((name, wait))})}, name=name)
    c = PatternControl({'ExpandCollapse': SimpleNamespace(
        Expand=lambda wait: calls.append(('expand', wait)), Collapse=lambda wait: calls.append(('collapse', wait)))},
        children=[option('Alpha beta', 'SelectionItem', 'Select'),
                  PatternControl(children=[option('BETA', 'Invoke', 'Invoke')], kind='GroupControl')])
    pattern_environment(monkeypatch, c)
    assert actions.set_value(1, 'beta') == 'select BETA'
    assert calls == [('expand', 0), ('BETA', 0), ('collapse', 0)]
    assert actions.set_value(1, 'alpha') == 'select Alpha beta'
    with pytest.raises(UIError, match="no option 'missing'"):
        actions.set_value(1, 'missing')
    assert calls[-1] == ('collapse', 0)


def test_scroll_pattern_directions_and_view(monkeypatch):
    calls = []
    p = SimpleNamespace(VerticallyScrollable=True, HorizontallyScrollable=True,
                        VerticalScrollPercent=50, HorizontalScrollPercent=25,
                        Scroll=lambda h, v, wait: calls.append(('scroll', h, v, wait)),
                        SetScrollPercent=lambda h, v, wait: calls.append(('percent', h, v, wait)))
    c = PatternControl(parent=PatternControl({'Scroll': p}))
    lookups = pattern_environment(monkeypatch, c)
    assert actions.scroll(1, amount=2) == 'Scroll.down now 50%'
    assert calls == [('scroll', 2, 3, 0), ('scroll', 2, 3, 0)]
    assert actions.scroll(1, 'bottom') == 'Scroll.bottom now 50%'
    assert calls[-1] == ('percent', -1, 100, 0)
    assert actions.scroll(1, 'top') == 'Scroll.top now 50%'
    assert calls[-1] == ('percent', -1, 0, 0)
    for by, expected in [('up', (2, 0)), ('left', (0, 2)), ('right', (3, 2))]:
        assert actions.scroll(1, by, 1.2).startswith(f'Scroll.{by} now ')
        assert calls[-2:] == [('scroll', *expected, 0)] * 2
    c.patterns['ScrollItem'] = SimpleNamespace(ScrollIntoView=lambda wait: calls.append(('view', wait)))
    assert actions.scroll({'name': 'Hidden'}, 'view') == 'ScrollItem.ScrollIntoView'
    assert calls[-1] == ('view', 0) and lookups[-1] == ({'name': 'Hidden'}, {'hidden': True})
    c.patterns.clear()
    p.VerticalViewSize = 25
    c.IsOffscreen = True
    def percent(h, v, wait):
        calls.append(('percent', h, v, wait))
        c.IsOffscreen = v < 40
    p.SetScrollPercent = percent
    assert actions.scroll(1, 'view') == 'Scroll to 40% (in view)'
    assert [call[2] for call in calls[-3:]] == [0.0, 20.0, 40.0]
    c.parent = None
    with pytest.raises(UIError, match='cannot scroll into view'):
        actions.scroll(1, 'view')


@pytest.mark.parametrize('by,amount,flags,delta', [
    ('down', 2, 0x0800, -720), ('up', 1, 0x0800, 360),
    ('left', 1, 0x1000, -360), ('right', 1, 0x1000, 360),
    ('top', 1, 0x0800, 7200), ('bottom', 1, 0x0800, -7200),
])
def test_scroll_wheel_and_pointer_restore(monkeypatch, by, amount, flags, delta):
    import ctypes
    pattern_environment(monkeypatch, PatternControl())
    moved, sent = [], []
    monkeypatch.setattr(actions, 'pointer', lambda: (3, 4))
    monkeypatch.setattr(actions, 'set_pointer', moved.append)
    monkeypatch.setattr(uia, 'point_for', lambda target: (10, 20))
    monkeypatch.setattr(actions, '_send', lambda inputs: sent.extend(inputs))
    monkeypatch.setattr(actions.time, 'sleep', lambda s: None)
    assert actions.scroll(1, by, amount) == 'wheel'
    assert moved == [(10, 20), (3, 4)]
    assert sent[0].u.mi.dwFlags == flags and ctypes.c_int32(sent[0].u.mi.mouseData).value == delta
    moved.clear()
    def fail(inputs):
        raise UIError('blocked')
    monkeypatch.setattr(actions, '_send', fail)
    with pytest.raises(UIError, match='blocked'):
        actions.scroll([10, 20], by, amount)
    assert moved == [(10, 20), (3, 4)]


def test_set_scroll_recording_dispatch_and_progress(monkeypatch):
    from win_fast import server
    reg = Registry()
    reg.add(rec(name='Amount', kind='Edit'), 42, 'Editor')
    monkeypatch.setattr(uia, 'registry', reg)
    assert actions.to_selectors({'set': 7, 'into': 1}, 'set')[0] == {
        'set': 7, 'into': {'type': 'Edit', 'name': 'Amount', 'window': 'Editor'}}
    assert actions.to_selectors({'scroll': 1}, 'scroll')[0]['scroll']['name'] == 'Amount'
    with pytest.raises(UIError):
        actions.validate_step({'set': 7, 'into': 1}, allow_id=False)
    with pytest.raises(UIError):
        actions.validate_step({'scroll': 1}, allow_id=False)
    monkeypatch.setattr(actions, 'set_value', lambda t, v: f'{t}={v}')
    monkeypatch.setattr(actions, 'scroll', lambda t, by, amount: f'{t} {by} {amount}')
    assert actions.run_step({'set': 7, 'into': 1}, 'set') == 'set 1=7'
    assert actions.run_step({'scroll': 1}, 'scroll') == 'scroll 1 down 1'
    shown = []
    monkeypatch.setattr(server.overlay, 'state', lambda mode, label: shown.append(label))
    monkeypatch.setattr(server, '_activity', ('working', '', ''))
    monkeypatch.setattr(server, '_step_number', '')
    server._progress(1, 1, 'set', {'set': 'secret', 'into': 1})
    server._progress(1, 1, 'scroll', {'scroll': 1})
    assert shown == ['Setze Amount', 'Scrolle Amount']
