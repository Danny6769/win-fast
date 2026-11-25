import pytest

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
