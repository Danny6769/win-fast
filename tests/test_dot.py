import json

from win_fast import dot
from win_fast.dot import TextField, fit, parse_result, pill_rect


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


def test_parse_result_variants():
    out = json.dumps({'type': 'result', 'is_error': False, 'result': 'Rechner\nist offen.', 'session_id': 'abc-1'})
    assert parse_result(0, out, '') == (True, 'Rechner ist offen.', 'abc-1')
    out = json.dumps([{'type': 'system'}, {'type': 'result', 'result': 'fertig'}])
    assert parse_result(0, out, '') == (True, 'fertig', None)
    out = json.dumps({'type': 'result', 'is_error': True, 'result': 'ging nicht', 'session_id': 'abc-2'})
    assert parse_result(0, out, '') == (False, 'ging nicht', 'abc-2')
    assert parse_result(1, '', 'unknown option') == (False, 'unknown option', None)
    assert parse_result(2, '', '') == (False, 'claude exited with code 2', None)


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


def test_runner_resumes_session_and_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(dot, 'HOME', tmp_path)
    calls = []
    replies = [(True, 'eins', 'sid-1'), (False, 'No conversation found', None), (True, 'drei', 'sid-2')]
    runner = dot.Runner.__new__(dot.Runner)
    runner.session, runner.session_t, runner.cancelled = None, 0.0, False
    runner._call = lambda task, resume: (calls.append(resume), replies.pop(0))[1]
    assert runner._run('a') == (True, 'eins')
    assert runner._run('b') == (True, 'drei')
    assert calls == [None, 'sid-1', None]
    assert runner.session == 'sid-2' and dot.load_session()[0] == 'sid-2'
    runner.reset()
    assert runner.session is None and dot.load_session() == (None, 0.0)


def test_build_command_limits_tools_and_reads_prompt_from_stdin(tmp_path):
    cmd = dot.build_command(tmp_path / 'mcp.json')
    assert cmd[1] == '-p'
    assert cmd[cmd.index('--allowedTools') + 1] == 'mcp__win-fast'
    assert '--strict-mcp-config' in cmd
    assert cmd[cmd.index('--mcp-config') + 1] == str(tmp_path / 'mcp.json')
    assert not any('skip-permissions' in part for part in cmd)
    assert cmd[-2] == '--append-system-prompt' and '--resume' not in cmd
    resumed = dot.build_command(tmp_path / 'mcp.json', 'sid-1')
    assert resumed[resumed.index('--resume') + 1] == 'sid-1' and resumed[-2] == '--append-system-prompt'
