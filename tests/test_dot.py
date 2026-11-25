import json
import sys

from win_fast import dot
from win_fast.dot import TextField, fit, pill_rect


def test_textfield_insert_move_delete():
    f = TextField()
    f.insert('Hallo Welt')
    assert (f.text, f.caret) == ('Hallo Welt', 10)
    f.move(-4)
    f.insert('schöne ')
    assert f.text == 'Hallo schöne Welt'
    f.backspace()
    assert f.text == 'Hallo schöneWelt'
    f.delete()
    assert f.text == 'Hallo schöneelt'
    f.home()
    f.backspace()
    assert f.text == 'Hallo schöneelt' and f.caret == 0
    f.end()
    f.move(5)
    assert f.caret == len(f.text)


def test_textfield_word_backspace_and_clear():
    f = TextField()
    f.insert('öffne den Rechner  ')
    f.backspace(word=True)
    assert f.text == 'öffne den '
    f.backspace(word=True)
    assert f.text == 'öffne '
    f.clear()
    assert (f.text, f.caret) == ('', 0)


def test_textfield_filters_control_chars_and_newlines():
    f = TextField()
    f.insert('a\r\nb\tc\x00\x7f')
    assert f.text == 'a  b c'
    for code in (8, 13, 22, 27, 127):
        f.char(code)
    assert f.text == 'a  b c'
    f.char(ord('ß'))
    assert f.text.endswith('ß')


def test_textfield_surrogate_pair_and_limit():
    f = TextField()
    f.char(0xD83D)
    f.char(0xDE00)
    assert f.text == '\U0001F600' and f.caret == 1
    f.char(0xDE00)
    assert f.text == '\U0001F600'
    f.insert('x' * (dot.MAX_TEXT + 50))
    assert len(f.text) == dot.MAX_TEXT


def test_pill_rect_anchored_bottom_right():
    assert pill_rect(0, 1000, 800, 14, 380, 42) == (986, 786, 1000, 800)
    assert pill_rect(1, 1000, 800, 14, 380, 42) == (620, 758, 1000, 800)
    x0, y0, x1, y1 = pill_rect(1.02, 1000, 800, 14, 380, 42)
    assert x0 < 620 and y0 == 758 and (x1, y1) == (1000, 800)


def test_fit_adds_ellipsis():
    measure = len
    assert fit('kurz', 10, measure) == 'kurz'
    assert fit('ein langer Text', 8, measure) == 'ein lan…'
    assert fit('abc', 0, measure) == ''


def test_stream_events_are_read_correctly():
    line = json.loads(dot.user_line('öffne den Rechner'))
    assert line == {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': 'öffne den Rechner'}]}}
    said = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Der Rechner\nist offen.'}]}}
    assert dot.final_text(said) == 'Der Rechner ist offen.'
    acting = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Ich klicke.'},
                                                           {'type': 'tool_use', 'name': 'act'}]}}
    assert dot.final_text(acting) == ''
    assert dot.final_text({'type': 'assistant', 'message': {'content': [{'type': 'thinking'}]}}) == ''
    assert dot.final_text(dict(said, parent_tool_use_id='toolu_1')) == ''
    assert dot.result_of({'type': 'result', 'subtype': 'success', 'result': ' fertig ', 'session_id': 's1'}) == (True, 'fertig', 's1')
    assert dot.result_of({'type': 'result', 'is_error': True, 'result': 'ging nicht'}) == (False, 'ging nicht', None)
    assert dot.result_of({'type': 'result', 'subtype': 'error_max_turns'}) == (False, 'failed', None)


FAKE_CLAUDE = r"""
import json, sys, time
mode = sys.argv[1]
if mode == 'dead':
    sys.exit(3)
n = 0
for line in sys.stdin:
    n += 1
    task = json.loads(line)['message']['content'][0]['text']
    def emit(obj):
        print(json.dumps(obj), flush=True)
    emit({'type': 'system', 'subtype': 'init'})
    if mode == 'tools':
        emit({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Ich schaue nach.'}]}})
        emit({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'act'}]}})
        emit({'type': 'user', 'message': {'content': [{'type': 'tool_result'}]}})
    if mode == 'crash':
        emit({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'act'}]}})
        sys.exit(1)
    emit({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': f'Antwort {n} auf {task}'}]}})
    time.sleep(0.9)
    emit({'type': 'result', 'subtype': 'success', 'result': f'Antwort {n} auf {task}', 'session_id': 'sid-7'})
"""


def fake_engine(tmp_path, monkeypatch, mode):
    monkeypatch.setattr(dot, 'HOME', tmp_path)
    monkeypatch.setattr(dot, 'note', lambda *a: None)
    monkeypatch.setattr(dot, 'tie_to_parent', lambda proc: False)
    monkeypatch.setattr(dot, 'stream_command', lambda config, resume=None: [sys.executable, '-u', '-c', FAKE_CLAUDE, mode])
    engine = dot.Engine()
    engine.start()
    return engine


def test_engine_keeps_one_process_for_several_tasks(tmp_path, monkeypatch):
    engine = fake_engine(tmp_path, monkeypatch, 'plain')
    try:
        early, back = [], []
        pid = engine.proc.pid
        assert engine.ask('eins', early.append, lambda: back.append(1)) == (True, 'Antwort 1 auf eins', 'sid-7')
        assert engine.ask('zwei', early.append, lambda: back.append(1)) == (True, 'Antwort 2 auf zwei', 'sid-7')
        assert early == ['Antwort 1 auf eins', 'Antwort 2 auf zwei'] and not back
        assert engine.alive() and engine.proc.pid == pid
    finally:
        engine.stop()


def test_engine_does_not_show_narration_before_tool_calls_as_answer(tmp_path, monkeypatch):
    engine = fake_engine(tmp_path, monkeypatch, 'tools')
    try:
        early = []
        assert engine.ask('eins', early.append, lambda: None)[1] == 'Antwort 1 auf eins'
        assert early == ['Antwort 1 auf eins']
    finally:
        engine.stop()


def test_engine_reports_lost_process(tmp_path, monkeypatch):
    engine = fake_engine(tmp_path, monkeypatch, 'dead')
    assert engine.ask('eins', lambda text: None, lambda: None) is None
    engine = fake_engine(tmp_path, monkeypatch, 'crash')
    assert engine.ask('eins', lambda text: None, lambda: None) == (False, 'Claude wurde unterbrochen', None)
    engine.stop()


class StubEngine:
    def __init__(self, replies):
        self.replies, self.starts, self.running = replies, [], False

    def alive(self):
        return self.running

    def start(self, resume=None):
        self.starts.append(resume)
        self.running = True

    def ask(self, task, on_answer, on_working):
        reply = self.replies.pop(0)
        if reply is None:
            self.running = False
        return reply


def make_runner(tmp_path, monkeypatch, replies):
    monkeypatch.setattr(dot, 'HOME', tmp_path)
    monkeypatch.setattr(dot, 'note', lambda *a: None)
    runner = dot.Runner.__new__(dot.Runner)
    runner.engine = StubEngine(replies)
    runner.session, runner.session_t, runner.cancelled, runner.busy = None, 0.0, False, False
    runner.job, runner.on_change = None, lambda: None
    return runner


def test_runner_remembers_session_and_restarts_lost_engine(tmp_path, monkeypatch):
    runner = make_runner(tmp_path, monkeypatch, [(True, 'eins', 'sid-1'), None, (True, 'drei', 'sid-2')])
    assert runner._run('a') == (True, 'eins')
    assert runner.engine.starts == [None] and dot.load_session()[0] == 'sid-1'
    assert runner._run('b') == (True, 'drei')
    assert runner.engine.starts == [None, None] and runner.session == 'sid-2'


def test_runner_starts_new_session_after_memory_expired(tmp_path, monkeypatch):
    runner = make_runner(tmp_path, monkeypatch, [(True, 'ok', 'sid-9')])
    runner.engine.running = True
    runner.session, runner.session_t = 'alt', 1.0
    assert runner._run('a') == (True, 'ok')
    assert runner.engine.starts == [None] and runner.session == 'sid-9'


def test_cancelled_task_is_not_retried(tmp_path, monkeypatch):
    runner = make_runner(tmp_path, monkeypatch, [None])
    runner.engine.running = True
    runner.cancelled = True
    assert runner._run('a') == (False, 'stopped')
    assert runner.engine.starts == []


def test_wrap_breaks_words_and_limits_lines():
    assert dot.wrap('eins zwei drei vier', 9, len) == ['eins zwei', 'drei vier']
    assert dot.wrap('Donaudampfschiff ab', 6, len) == ['Donaud', 'ampfsc', 'hiff', 'ab']
    lines = dot.wrap(' '.join(['wort'] * 40), 9, len, max_lines=3)
    assert len(lines) == 3 and lines[-1].endswith('…') and all(len(line) <= 9 for line in lines)
    assert dot.wrap('', 9, len) == []


def test_peek_seconds_grows_with_answer_length():
    assert dot.peek_seconds('ok') == 5.0
    assert dot.peek_seconds('x' * 160) == 13.0
    assert dot.peek_seconds('x' * 5000) == 20.0


def test_session_is_remembered_until_memory_expires(tmp_path, monkeypatch):
    monkeypatch.setattr(dot, 'HOME', tmp_path)
    assert dot.load_session() == (None, 0.0)
    dot.save_session('abc-1', 1000.0)
    assert dot.load_session(now=1000.0 + dot.MEMORY - 1) == ('abc-1', 1000.0)
    assert dot.load_session(now=1000.0 + dot.MEMORY + 1) == (None, 0.0)
    (tmp_path / 'session.json').write_text('kaputt', encoding='utf-8')
    assert dot.load_session() == (None, 0.0)


def test_stream_command_limits_tools_and_can_resume(tmp_path):
    cmd = dot.stream_command(tmp_path / 'mcp.json')
    assert cmd[1] == '-p' and '--verbose' in cmd
    assert cmd[cmd.index('--input-format') + 1] == 'stream-json'
    assert cmd[cmd.index('--output-format') + 1] == 'stream-json'
    assert cmd[cmd.index('--allowedTools') + 1] == 'mcp__win-fast'
    assert '--strict-mcp-config' in cmd
    assert cmd[cmd.index('--mcp-config') + 1] == str(tmp_path / 'mcp.json')
    assert not any('skip-permissions' in part for part in cmd)
    assert cmd[-2] == '--append-system-prompt' and '--resume' not in cmd
    resumed = dot.stream_command(tmp_path / 'mcp.json', 'sid-1')
    assert resumed[resumed.index('--resume') + 1] == 'sid-1' and resumed[-2] == '--append-system-prompt'
