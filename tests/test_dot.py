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
    ok, text = parse_result(0, json.dumps({'type': 'result', 'is_error': False, 'result': 'Rechner\nist offen.'}), '')
    assert ok and text == 'Rechner ist offen.'
    ok, text = parse_result(0, json.dumps([{'type': 'system'}, {'type': 'result', 'result': 'fertig'}]), '')
    assert ok and text == 'fertig'
    ok, text = parse_result(0, json.dumps({'type': 'result', 'is_error': True, 'result': 'ging nicht'}), '')
    assert not ok and text == 'ging nicht'
    ok, text = parse_result(1, '', 'unknown option')
    assert not ok and text == 'unknown option'
    ok, text = parse_result(2, '', '')
    assert not ok and text == 'claude exited with code 2'


def test_build_command_limits_tools_and_reads_prompt_from_stdin(tmp_path):
    cmd = dot.build_command(tmp_path / 'mcp.json')
    assert cmd[1] == '-p'
    assert cmd[cmd.index('--allowedTools') + 1] == 'mcp__win-fast'
    assert '--strict-mcp-config' in cmd
    assert cmd[cmd.index('--mcp-config') + 1] == str(tmp_path / 'mcp.json')
    assert not any('skip-permissions' in part for part in cmd)
    assert cmd[-2] == '--append-system-prompt'
