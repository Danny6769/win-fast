import queue

from win_fast import dot


def test_switch_binds_queued_tasks_and_new_chat_to_the_selected_provider(tmp_path, monkeypatch):
    monkeypatch.setattr(dot, 'HOME', tmp_path)
    runner = dot.Runner.__new__(dot.Runner)
    runner.provider = dot.selected_provider()
    runner.running_provider = None
    runner.jobs, runner.chats, runner.current = {}, {}, None
    runner.tasks = queue.Queue()
    runner.on_change = lambda: None
    runner.submit('erste')
    runner.switch()
    assert runner.job is None
    runner.submit('zweite')
    runner.new_chat()
    runner.switch()
    assert runner.job['task'] == 'erste'
    runner._set('zweite', 'done', 'Antwort', provider='Codex')
    assert runner.job['task'] == 'erste'
    runner.switch()
    assert runner.job['result'] == 'Antwort'
    assert dot.selected_provider() == 'Codex'
    assert list(runner.tasks.queue) == [
        ('task', 'erste', 'Claude'), ('task', 'zweite', 'Codex'), ('new', None, 'Codex')]


def test_reset_codex_keeps_legacy_claude_session(tmp_path, monkeypatch):
    monkeypatch.setattr(dot, 'HOME', tmp_path / 'dot')
    dot.save_session('claude-previous', 100.0)
    chat = dot.CodexChat(tmp_path / 'bibble-codex')
    chat.directory.mkdir()
    chat.session.write_text('{"id": "other"}', encoding='utf-8')
    chat.reset()
    chat.reset()
    assert not chat.session.exists()
    assert dot.load_session(now=101)[0] == 'claude-previous'


def test_provider_circle_sits_at_the_left_end_of_the_input():
    for scale in (1, 1.5, 2):
        x, y, r = dot.provider_spot(808, 108, 12, 42 * scale, 380 * scale, scale)
        assert x == 808 - 12 - 380 * scale + 22 * scale and y == 108 - 12 - 21 * scale
        assert x - r > 808 - 12 - 380 * scale and r == 14 * scale
        assert dot.provider_spot(808, 580, 12, 42 * scale, 380 * scale, scale)[1] == 580 - 12 - 21 * scale


def test_provider_colors_are_claude_orange_and_codex_blue():
    assert set(dot.PROVIDER_COLORS) == {'Claude', 'Codex'}
    r, g, b = dot.PROVIDER_COLORS['Claude']
    assert r > g > b
    r, g, b = dot.PROVIDER_COLORS['Codex']
    assert b > g > r


def test_voice_is_off_unless_switched_on():
    assert dot.VOICE is False



def test_codex_streams_status_before_the_turn_finishes(tmp_path, monkeypatch):
    import sys
    from win_fast import codex_chat

    marker = tmp_path / 'keep-going'
    program = r'''
import json, pathlib, sys, time
sys.stdin.read()
def emit(event):
    print(json.dumps(event), flush=True)
emit({'type': 'thread.started', 'thread_id': '9c0aa008-232e-4f85-b29f-a852bff079f1'})
emit({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'STATUS: Ich öffne Workbench'}})
for _ in range(300):
    if pathlib.Path(sys.argv[1]).exists():
        break
    time.sleep(0.01)
else:
    raise SystemExit(4)
emit({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'Workbench ist offen.'}})
emit({'type': 'turn.completed'})
'''
    monkeypatch.setattr(codex_chat, 'command', lambda *args: [sys.executable, '-u', '-c', program, str(marker)])
    seen = []

    def progress(text):
        seen.append(text)
        marker.touch()

    result = codex_chat.CodexChat(tmp_path).ask('Öffne Workbench', {}, '', 5, lambda p: None, lambda p: p.kill(),
                                              lambda: False, progress)
    assert seen == ['Ich öffne Workbench']
    assert result == (True, 'Workbench ist offen.')
