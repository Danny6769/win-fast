import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('bibble_setup', ROOT / 'installer' / 'bibble_setup.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


def test_codex_block_is_added_once_and_replaced_in_place():
    block = setup.codex_block(Path('C:/X/win-fast'))
    assert 'command = "C:/X/win-fast/.venv/Scripts/win-fast.exe"' in block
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
