import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('bibble_setup', ROOT / 'installer' / 'bibble_setup.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


def test_codex_block_is_added_once_and_replaced_in_place():
    block = setup.codex_block(Path('C:/X/win-fast'))
    assert 'command = "C:/X/win-fast/.venv/Scripts/python.exe"' in block and 'args = ["-m", "win_fast.server"]' in block
    first = setup.merge_codex('model = "a"\n\n[mcp_servers.other]\ncommand = "o"\n', block)
    assert first.count('[mcp_servers.win-fast]') == 1 and '[mcp_servers.other]' in first
    second = setup.merge_codex(first.replace('C:/X', 'D:/old'), setup.codex_block(Path('C:/Y/win-fast')))
    assert second.count('[mcp_servers.win-fast]') == 1 and 'C:/Y/win-fast' in second and 'D:/old' not in second
    assert second.index('[mcp_servers.other]') < second.index('[mcp_servers.win-fast]')


def test_prompts_fill_in_the_server_path(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, 'bundle_dir', lambda: ROOT / 'installer')
    out = setup.prompts(tmp_path)
    text = out.read_text(encoding='utf-8')
    assert '{SERVER' not in text and str(setup.server_exe(tmp_path)) in text
    assert setup.server_exe(tmp_path).as_posix() in text


def test_session_marks_steps_done_skipped_and_failed(tmp_path):
    session = setup.Session(tmp_path)
    session.on('step', 1)
    session.on('info', 1, '3 Dateien')
    session.on('step', 2)
    session.on('skip', 3)
    steps = session.state()['steps']
    assert [s['state'] for s in steps[:3]] == ['done', 'active', 'skip']
    assert steps[0]['detail'] == '3 Dateien' and steps[2]['detail'] == 'übersprungen'


def test_session_runs_install_and_reports_errors(tmp_path, monkeypatch):
    def broken(target, connect, auto, start, on):
        on('step', 1)
        raise RuntimeError('kaputt')

    monkeypatch.setattr(setup, 'install', broken)
    session = setup.Session(tmp_path)
    session.start({})
    session.finished.wait(5)
    state = session.state()
    assert state['phase'] == 'error' and state['error'] == 'kaputt' and state['steps'][0]['state'] == 'fail'
    session.start({})
    assert session.state()['phase'] == 'error'


def test_local_server_needs_the_key(tmp_path):
    import json
    import threading
    import urllib.error
    import urllib.request

    session = setup.Session(tmp_path)
    server = setup.ThreadingHTTPServer(('127.0.0.1', 0), setup.handler(session, b'<html></html>'))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_address[1]}'
    try:
        assert urllib.request.urlopen(f'{base}/?k={session.key}').read() == b'<html></html>'
        for url, headers in ((f'{base}/?k=falsch', {}), (f'{base}/state', {}), (f'{base}/state', {'X-Key': 'falsch'})):
            try:
                urllib.request.urlopen(urllib.request.Request(url, headers=headers))
                raise AssertionError(url)
            except urllib.error.HTTPError as exc:
                assert exc.code == 404
        try:
            urllib.request.urlopen(urllib.request.Request(f'{base}/start', data=b'{}', method='POST'))
            raise AssertionError('start ohne Schluessel')
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
        assert session.phase == 'idle'
        ok = urllib.request.urlopen(urllib.request.Request(f'{base}/state', headers={'X-Key': session.key}))
        assert json.loads(ok.read())['phase'] == 'idle'
    finally:
        server.shutdown()


def test_browser_open_follows_the_exclusive_lockfile(tmp_path):
    import ctypes
    from ctypes import wintypes

    assert not setup.browser_open(tmp_path)
    lock = tmp_path / 'lockfile'
    lock.write_text('')
    assert not setup.browser_open(tmp_path)
    create = ctypes.windll.kernel32.CreateFileW
    create.restype = wintypes.HANDLE
    handle = create(str(lock), 0x40000000, 0, None, 3, 0x80, None)
    try:
        assert setup.browser_open(tmp_path)
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)
    assert not setup.browser_open(tmp_path)


class _Gone:
    def poll(self):
        return 0


def test_watch_returns_on_close_or_when_the_window_never_comes(tmp_path):
    session = setup.Session(tmp_path)
    session.closing = True
    setup.watch(session, _Gone(), tmp_path, poll=0.01)
    session.closing = False
    started = setup.time.monotonic()
    setup.watch(session, _Gone(), tmp_path, limit=0.1, poll=0.01)
    assert setup.time.monotonic() - started < 2


def test_watch_waits_while_installing(tmp_path, monkeypatch):
    session = setup.Session(tmp_path)
    session.phase = 'running'
    calls = []

    def sleep(_):
        calls.append(1)
        if len(calls) == 5:
            session.phase = 'done'
            session.closing = True

    monkeypatch.setattr(setup.time, 'sleep', sleep)
    setup.watch(session, _Gone(), tmp_path)
    assert len(calls) == 5


def _quiet_install(monkeypatch, tmp_path, claude, codex):
    exe = tmp_path / 'win-fast.exe'
    exe.write_text('')
    monkeypatch.setattr(setup, 'extract', lambda target: 1)
    monkeypatch.setattr(setup, 'ensure_uv', lambda: 'uv')
    import types
    monkeypatch.setattr(setup, 'run', lambda *a, **k: types.SimpleNamespace(returncode=0, stdout='', stderr=''))
    monkeypatch.setattr(setup, 'server_exe', lambda target: exe)
    monkeypatch.setattr(setup, 'prompts', lambda target: tmp_path / 'KI-Prompts.md')
    monkeypatch.setattr(setup, 'start_bibble', lambda target: 'Bibble gestartet')
    monkeypatch.setattr(setup, 'has_claude', lambda: claude)
    monkeypatch.setattr(setup, 'has_codex', lambda: codex)
    events = []
    notes = setup.install(tmp_path, connect=False, auto=False, start=True, on=lambda *e: events.append(e))
    return notes, [e for e in events if e[1] == 7]


def test_bibble_starts_with_only_codex(tmp_path, monkeypatch):
    notes, seven = _quiet_install(monkeypatch, tmp_path, claude=False, codex=True)
    assert ('info', 7, 'Bibble gestartet, mit Codex') in seven and not notes


def test_bibble_needs_claude_or_codex(tmp_path, monkeypatch):
    notes, seven = _quiet_install(monkeypatch, tmp_path, claude=False, codex=False)
    assert ('skip', 7, 'Claude Code oder Codex fehlt') in seven and notes == [setup.NEEDS_AI]


def test_codex_block_gives_win_fast_time(tmp_path):
    block = setup.codex_block(tmp_path)
    assert 'startup_timeout_sec = 60' in block and 'tool_timeout_sec = 300' in block


def test_codex_app_binary_is_found(tmp_path, monkeypatch):
    exe = tmp_path / 'OpenAI' / 'Codex' / 'bin' / 'abc' / 'codex.exe'
    exe.parent.mkdir(parents=True)
    exe.write_text('')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(setup, 'find', lambda *a, **k: None)
    assert setup.codex_app() == exe and setup.has_codex()



def test_locked_server_still_updates_packages(tmp_path, monkeypatch):
    import types
    exe = tmp_path / 'win-fast.exe'
    exe.write_text('')
    calls = []

    def run(cmd, check=True, cwd=None, quiet=False):
        calls.append(cmd)
        locked = len(calls) == 1
        return types.SimpleNamespace(returncode=2 if locked else 0, stdout='',
                                     stderr='error: failed to remove file win-fast.exe (os error 32)' if locked else '')

    monkeypatch.setattr(setup, 'extract', lambda target: 1)
    monkeypatch.setattr(setup, 'ensure_uv', lambda: 'uv')
    monkeypatch.setattr(setup, 'run', run)
    monkeypatch.setattr(setup, 'server_exe', lambda target: exe)
    monkeypatch.setattr(setup, 'prompts', lambda target: tmp_path / 'KI-Prompts.md')
    events = []
    setup.install(tmp_path, connect=False, auto=False, start=False, on=lambda *e: events.append(e))
    assert calls[1][-2:] == ['--no-install-project', '--inexact']
    assert any(e[0] == 'info' and e[1] == 3 and 'Pakete trotzdem' in e[2] for e in events)
