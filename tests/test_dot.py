import ctypes
import json
import sys

import pytest

from win_fast import dot
from win_fast.dot import TextField, fit, pill_rect
from win_fast import stepview, steps
from win_fast.mdtext import inline_spans, md_rows, plain
from win_fast.steps import Step, codex_step, tool_step
from win_fast.stepview import StepStrip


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
    assert pill_rect(0, 1000, 800, 26, 13, 380, 42) == (974, 787, 1000, 800)
    assert pill_rect(1, 1000, 800, 26, 13, 380, 42) == (620, 758, 1000, 800)
    x0, y0, x1, y1 = pill_rect(1.02, 1000, 800, 26, 13, 380, 42)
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
def emit(obj):
    print(json.dumps(obj), flush=True)
def stray():
    emit({'type': 'user', 'isReplay': True, 'message': {'role': 'user', 'content': '<cross-session-message>hi'}})
    emit({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Fremde Antwort'}]}})
    emit({'type': 'result', 'subtype': 'success', 'result': 'Fremde Antwort', 'session_id': 'sid-7'})
for line in sys.stdin:
    n += 1
    task = json.loads(line)['message']['content'][0]['text']
    emit({'type': 'system', 'subtype': 'init'})
    if mode == 'replay':
        if n == 1:
            stray()
        emit({'type': 'user', 'isReplay': True, 'message': {'role': 'user', 'content': [{'type': 'text', 'text': task}]}})
    if mode == 'steps':
        if n == 1:
            stray()
        emit({'type': 'user', 'isReplay': True, 'message': {'role': 'user', 'content': [{'type': 'text', 'text': task}]}})
        emit({'type': 'assistant', 'message': {'content': [{'type': 'thinking', 'thinking': 'hm'}]}})
        emit({'type': 'assistant', 'message': {'content': [
            {'type': 'tool_use', 'name': 'mcp__win-fast__screenshot', 'input': {'window': 'Editor'}}]}})
        emit({'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': [
            {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': 'QUJD'}}]}]}})
        emit({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'mcp__win-fast__act', 'input': {
            'steps': [{'click': {'name': 'Speichern'}}, {'key': 'ctrl+s'}], 'window': 'Editor'}}]}})
        emit({'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'ok'}]}})
    if mode == 'tools':
        emit({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Ich schaue nach.'}]}})
        emit({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'act'}]}})
        emit({'type': 'user', 'message': {'content': [{'type': 'tool_result'}]}})
    if mode == 'progress':
        emit({'type': 'assistant', 'message': {'content': [
            {'type': 'text', 'text': 'STATUS: Ich prüfe die Tabellen'},
            {'type': 'tool_use', 'name': 'act'}]}})
        emit({'type': 'assistant', 'parent_tool_use_id': 'other', 'message': {'content': [
            {'type': 'text', 'text': 'STATUS: Unterauftrag'}]}})
        emit({'type': 'user', 'message': {'content': [{'type': 'tool_result'}]}})
    if mode == 'crash':
        emit({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'act'}]}})
        sys.exit(1)
    emit({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': f'Antwort {n} auf {task}'}]}})
    time.sleep(0.9)
    emit({'type': 'result', 'subtype': 'success', 'result': f'Antwort {n} auf {task}', 'session_id': 'sid-7'})
    if mode == 'replay' and n == 1:
        stray()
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


def test_engine_answers_stay_with_their_question_despite_stray_turns(tmp_path, monkeypatch):
    engine = fake_engine(tmp_path, monkeypatch, 'replay')
    try:
        shown = []
        assert engine.ask('eins', shown.append, lambda: None) == (True, 'Antwort 1 auf eins', 'sid-7')
        assert engine.ask('zwei', shown.append, lambda: None) == (True, 'Antwort 2 auf zwei', 'sid-7')
        assert 'Fremde Antwort' not in shown
    finally:
        engine.stop()


def test_engine_reports_each_real_step_live_and_skips_foreign_turns(tmp_path, monkeypatch):
    monkeypatch.setattr(steps, 'RESOLVE', None)
    engine = fake_engine(tmp_path, monkeypatch, 'steps')
    try:
        seen = []
        assert engine.ask('eins', lambda text: None, lambda: None, None, seen.append)[1] == 'Antwort 1 auf eins'
        assert seen == [
            Step('think', 'denkt nach'),
            Step('think', 'denkt nach'),
            Step('image', 'macht einen Screenshot · Editor', None, 'Editor'),
            Step('image', 'schaut sich das Bild an', 'QUJD'),
            Step('click', 'klickt „Speichern“ · Editor (+1)', None, 'Editor'),
            Step('think', 'denkt nach'),
            Step('write', 'schreibt die Antwort'),
        ]
    finally:
        engine.stop()


def test_tool_calls_become_short_steps_with_target_window(monkeypatch):
    monkeypatch.setattr(steps, 'RESOLVE', None)
    cases = [
        (('mcp__win-fast__act', {'steps': [{'type': 'Hallo Welt', 'into': {'name': 'Suche'}}], 'window': '1234'}),
         Step('type', 'tippt „Hallo Welt“ in „Suche“ · hwnd 1234', None, 'hwnd 1234')),
        (('mcp__win-fast__act', {'steps': [{'key': 'ctrl+s'}], 'window': 'pid:77'}),
         Step('key', 'Taste ctrl+s · pid:77', None, 'pid:77')),
        (('mcp__win-fast__act', {'steps': [{'run': 'C:/Windows/notepad.exe'}]}), Step('run', 'öffnet Editor')),
        (('mcp__win-fast__act', {'steps': [{'click': [640, 360]}]}), Step('click', 'klickt 640,360')),
        (('mcp__win-fast__focus_window', {'title': 'Rider'}), Step('window', 'holt nach vorn: Rider')),
        (('mcp__win-fast__wait_for', {'name': 'OK', 'window': 'Setup'}),
         Step('wait', 'wartet auf „OK“ · Setup', None, 'Setup')),
        (('Read', {'file_path': 'C:/x/Film.cs'}), Step('read', 'liest Film.cs')),
        (('Write', {'file_path': 'C:/x/notiz.md'}), Step('edit', 'schreibt notiz.md')),
        (('Bash', {'command': 'ls', 'description': 'Dateien zeigen'}), Step('read', 'schaut in den Ordner')),
        (('WebSearch', {'query': 'wetter wien'}), Step('web', 'sucht im Netz: wetter wien')),
        (('Agent', {'description': 'Tests prüfen'}), Step('agent', 'instruiert Agent: Tests prüfen')),
        (('SendMessage', {'to': 'dot-71', 'message': 'x'}), Step('chat', 'sendet an Chat dot-71')),
        (('mcp__Windows-MCP__Click', {'loc': [1, 2]}), Step('click', 'klickt')),
        (('mcp__blender__look', {}), Step('tool', 'nutzt blender · look')),
        (('Grep', '{"pattern": "TODO"}'), Step('search', 'durchsucht nach TODO')),
    ]
    for (name, args), expected in cases:
        assert tool_step(name, args) == expected


def test_window_handles_and_focus_show_the_real_title(monkeypatch):
    titles = {'1234': 'Unbenannt - Editor', 'pid:77': 'JetBrains Rider', 'focused': 'Paint'}
    monkeypatch.setattr(steps, 'RESOLVE', titles.get)
    assert tool_step('mcp__win-fast__act', {'steps': [{'key': 'ctrl+s'}], 'window': '1234'}) == \
        Step('key', 'Taste ctrl+s · Unbenannt - Editor', None, 'Unbenannt - Editor')
    assert tool_step('mcp__win-fast__act', {'steps': [{'click': {'name': 'OK'}}]}).where == 'Paint'
    assert tool_step('mcp__win-fast__screenshot', {'window': 'pid:77'}).text == 'macht einen Screenshot · JetBrains Rider'
    monkeypatch.setattr(steps, 'RESOLVE', lambda w: '')
    assert tool_step('mcp__win-fast__act', {'steps': [{'key': 'a'}], 'window': '99'}).where == 'hwnd 99'


def test_live_server_progress_replaces_the_act_summary():
    step = Step('click', 'klickt „OK“ · Editor (+2)', None, 'Editor')
    live = dot.Live('Claude', 'x', step, 0.0, 100.0, 0.0)
    assert stepview.effective(live, {'state': 'working', 'label': '2/3 · Klicke: Speichern', 't': 101.0}) == \
        Step('click', '2/3 · Klicke: Speichern · Editor', None, 'Editor')
    assert stepview.effective(live, {'state': 'waiting', 'label': '3/3 · Warte auf Dialog', 't': 101.0}).icon == 'wait'
    assert stepview.effective(live, {'state': 'error', 'label': 'Fehler: Klicke', 't': 101.0}).icon == 'error'
    assert stepview.effective(live, {'state': 'working', 'label': 'alt', 't': 99.0}) == step
    assert stepview.effective(live, {'state': 'idle', 'label': '', 't': 102.0}) == step
    assert stepview.effective(None, {'state': 'working', 'label': 'x', 't': 1.0}) is None


def test_status_file_is_written_by_the_server_and_read_by_the_dot(tmp_path, monkeypatch):
    path = tmp_path / 'status.json'
    monkeypatch.setattr(dot.overlay, 'STATUS_FILE', str(path))
    monkeypatch.setattr(dot.overlay, 'ENABLED', False)
    reader = stepview.StatusFile(path)
    assert reader.read() is None
    dot.overlay.state('working', '1/2 · Klicke: OK')
    assert reader.read()['label'] == '1/2 · Klicke: OK'
    dot.overlay.hide()
    assert reader.read()['state'] == 'idle'


def test_dot_starts_its_server_without_the_top_island_and_with_a_status_file(tmp_path, monkeypatch):
    monkeypatch.setattr(dot, 'HOME', tmp_path)
    server = dot.dot_server()
    assert server['env'] == {'WIN_FAST_OVERLAY': '0', 'WIN_FAST_STATUS_FILE': str(tmp_path / 'status.json')}
    from win_fast import codex_chat
    monkeypatch.setattr(codex_chat, 'executable', lambda: 'codex.exe')
    args = codex_chat.command(server, 'x', None)
    assert 'mcp_servers.win-fast.env.WIN_FAST_OVERLAY="0"' in args


def test_thinking_does_not_hide_the_screenshot_preview():
    runner = make_chat_runner()
    runner.cancelled = runner.closing = False
    runner.running_provider, runner.started, runner.live = 'Claude', 0.0, None
    shot = Step('image', 'schaut sich das Bild an', 'QUJD')
    runner._step('t', 'Claude', shot)
    runner._step('t', 'Claude', Step('think', 'denkt nach'))
    assert runner.live.step == shot
    runner._step('t', 'Claude', Step('click', 'klickt'))
    assert runner.live.step.icon == 'click'


def test_long_steps_are_cut_to_one_line():
    assert stepview.fit_line('eins zwei drei vier fünf', 10, len) == 'eins zwei…'
    assert stepview.fit_line('kurz\nund gut', 20, len) == 'kurz und gut'


def test_step_notch_is_one_line_and_shows_images_large_below():
    pytest.importorskip('PIL')
    import base64
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (1280, 720), (40, 90, 160)).save(buf, 'PNG')
    data = base64.b64encode(buf.getvalue()).decode()
    strip = StepStrip.__new__(StepStrip)
    strip.setup(1.0)
    strip.thumb = None
    _, w1, h1 = strip.layout(Step('click', 'klickt „OK“'))
    text, w2, h2 = strip.layout(Step('click', 'klickt ' + 'wort ' * 60))
    assert h1 == h2 == 28 and w1 < 220 and text.endswith('…') and w2 <= 520
    card = strip.card(data)
    assert card.size == (420, 236) and card.getpixel((0, 0))[3] == 0 and card.getpixel((210, 118))[3] == 255
    assert strip.H >= 28 + strip.card_gap + card.height
    strip.thumb = card
    shot = Step('image', 'schaut sich das Bild an', data)
    layer = strip.content(shot, 5)
    assert layer.size == (int(strip.layout(shot)[1]), 28)
    strip.bits = ctypes.create_string_buffer(strip.W * strip.H * 4)
    strip.layer, strip.prev, strip.width = layer, None, 200.0
    strip.shown_card, strip.prev_card = card, None
    strip._paint(1.0)
    from PIL import Image as I
    painted = I.frombuffer('RGBA', (strip.W, strip.H), strip.bits.raw, 'raw', 'BGRA', 0, 1)
    assert painted.getpixel((strip.W // 2, 28 + strip.card_gap + 118))[3] == 255


def test_step_notch_paints_a_frame_fast_enough_for_60_fps():
    pytest.importorskip('PIL')
    import time
    strip = StepStrip.__new__(StepStrip)
    strip.setup(1.5)
    strip.thumb = None
    strip.bits = ctypes.create_string_buffer(strip.W * strip.H * 4)
    strip.prev = strip.content(Step('click', 'klickt „Speichern“ · Editor (+2)'), 5)
    strip.layer = strip.content(Step('key', '2/3 · Drücke ctrl+s · Editor'), 5)
    strip.shown_card = strip.prev_card = None
    start = time.perf_counter()
    for n in range(30):
        strip.width = 200.0 + n * 6
        strip._paint(n / 30)
    assert (time.perf_counter() - start) / 30 < 0.008


def test_own_replay_matches_text_and_slash_commands():
    def replay(content):
        return {'type': 'user', 'isReplay': True, 'message': {'role': 'user', 'content': content}}

    assert dot.own_replay(replay([{'type': 'text', 'text': 'sag hallo'}]), 'sag hallo')
    assert not dot.own_replay(replay([{'type': 'text', 'text': 'anderes'}]), 'sag hallo')
    assert not dot.own_replay({'type': 'user', 'message': {'content': 'sag hallo'}}, 'sag hallo')
    assert dot.own_replay(replay('<local-command-stdout>Compacted </local-command-stdout>'), '/compact')
    assert not dot.own_replay(replay('<local-command-stdout>x</local-command-stdout>'), 'sag hallo')


def test_engine_reports_lost_process(tmp_path, monkeypatch):
    engine = fake_engine(tmp_path, monkeypatch, 'dead')
    assert engine.ask('eins', lambda text: None, lambda: None) is None
    engine = fake_engine(tmp_path, monkeypatch, 'crash')
    assert engine.ask('eins', lambda text: None, lambda: None) == (False, 'Claude wurde unterbrochen', None)
    engine.stop()


class StubEngine:
    def __init__(self, replies):
        self.replies, self.starts, self.running = replies, [], False
        self.context, self.compacted, self.asked = 0, None, []

    def alive(self):
        return self.running

    def start(self, resume=None):
        self.starts.append(resume)
        self.running = True

    def ask(self, task, on_answer, on_working, on_progress=None, on_step=None):
        self.asked.append(task)
        if task == '/compact':
            self.compacted = {'post_tokens': 9000, 'duration_ms': 10}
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
    runner.jobs, runner.provider, runner.running_provider = {}, 'Claude', None
    runner.chats, runner.current = {}, None
    runner.on_change = lambda: None
    runner.last_task, runner.restarted, runner.compact_retry = 0.0, False, 0.0
    return runner


def test_runner_remembers_session_and_restarts_lost_engine(tmp_path, monkeypatch):
    runner = make_runner(tmp_path, monkeypatch, [(True, 'eins', 'sid-1'), None, (True, 'drei', 'sid-2')])
    assert runner._run('a') == (True, 'eins')
    assert runner.engine.starts == [None] and dot.load_session()[0] == 'sid-1'
    assert runner._run('b') == (True, 'drei')
    assert runner.engine.starts == [None, 'sid-1'] and runner.session == 'sid-2'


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


def test_wrap_can_keep_the_end_of_a_long_answer():
    text = ' '.join(f'Zeile {n:02d}' for n in range(25))
    lines = dot.wrap(text, 8, len, max_lines=None)
    assert len(lines) == 25
    assert lines[-1] == 'Zeile 24'


def test_bubble_wheel_moves_the_goal_in_pixels_and_clamps():
    panel = dot.Dot.__new__(dot.Dot)
    panel.line_h = 20
    panel.bubble_h = (dot.MAX_LINES + 5) * 20
    panel.scroll_y = panel.scroll_goal = 0.0
    panel._over_bubble = lambda x, y: x == 10 and y == -20
    position = ((-20 & 0xFFFF) << 16) | 10

    assert not panel._scroll_bubble((-120 & 0xFFFF) << 16, 0)
    assert panel._scroll_bubble((-30 & 0xFFFF) << 16, position)
    assert panel.scroll_goal == 15
    assert panel._scroll_bubble((-120 & 0xFFFF) << 16, position)
    assert panel.scroll_goal == 75
    assert panel._scroll_bubble((-480 & 0xFFFF) << 16, position)
    assert panel.scroll_goal == 100
    assert panel._scroll_bubble(960 << 16, position)
    assert panel.scroll_goal == 0


def test_scroll_eases_out_smoothly_and_lands_exactly():
    panel = dot.Dot.__new__(dot.Dot)
    panel.scroll_y, panel.scroll_goal = 0.0, 60.0
    seen = []
    while panel._scroll_step(1 / 90):
        seen.append(panel.scroll_y)
    steps = [b - a for a, b in zip([0.0] + seen, seen)]
    assert seen[-1] == 60.0
    assert all(s > 0 for s in steps) and steps[0] > steps[len(steps) // 2] > 0
    assert steps[0] < 15
    assert not panel._scroll_step(1 / 90)


def test_peek_seconds_grows_with_answer_length():
    assert dot.peek_seconds('ok') == 3.5
    assert dot.peek_seconds('x' * 160) == 10.5
    assert dot.peek_seconds('x' * 5000) == 12.0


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


def test_context_is_read_from_main_assistant_messages():
    usage = {'input_tokens': 10, 'cache_creation_input_tokens': 200, 'cache_read_input_tokens': 48000}
    assert dot.context_of({'type': 'assistant', 'message': {'usage': usage}}) == 48210
    assert dot.context_of({'type': 'assistant', 'parent_tool_use_id': 't1', 'message': {'usage': usage}}) == 0
    assert dot.context_of({'type': 'assistant', 'message': {}}) == 0


def test_compact_waits_for_idle_unless_restarted_or_huge():
    small, mid, huge = dot.COMPACT_MIN - 1, dot.COMPACT_MIN + 1, dot.COMPACT_MAX + 1
    assert not dot.compact_due(small, 10 ** 6, True)
    assert not dot.compact_due(mid, dot.COMPACT_IDLE - 1, False)
    assert dot.compact_due(mid, dot.COMPACT_IDLE + 1, False)
    assert dot.compact_due(mid, dot.COMPACT_SOON + 1, True)
    assert dot.compact_due(huge, dot.COMPACT_SOON + 1, False)
    assert not dot.compact_due(huge, dot.COMPACT_SOON - 1, False)


def test_runner_compacts_when_idle_and_keeps_session(tmp_path, monkeypatch):
    runner = make_runner(tmp_path, monkeypatch, [(True, 'finished', None)])
    runner.engine.running = True
    runner.engine.context = dot.COMPACT_MIN + 5
    runner.session, runner.session_t = 'sid-1', 5.0
    runner.last_task = -10 ** 6
    runner._compact()
    assert runner.engine.asked == ['/compact']
    assert runner.session == 'sid-1' and dot.saved_context() == 0
    runner.engine.context = dot.COMPACT_MIN - 5
    runner._compact()
    assert runner.engine.asked == ['/compact']


def test_failed_compact_is_not_repeated_immediately(tmp_path, monkeypatch):
    runner = make_runner(tmp_path, monkeypatch, [(False, 'failed', None)])
    runner.engine.running = True
    runner.engine.context = dot.COMPACT_MIN + 5
    runner.last_task = -10 ** 6
    runner._compact()
    runner._compact()
    assert runner.engine.asked == ['/compact']


def test_small_tasks_skip_the_vault_and_vault_is_readable(tmp_path, monkeypatch):
    monkeypatch.setattr(dot, 'VAULT', str(tmp_path))
    cmd = dot.stream_command(tmp_path / 'mcp.json')
    assert cmd[cmd.index('--add-dir') + 1] == str(tmp_path)
    prompt = cmd[-1]
    assert 'act immediately' in prompt and 'Do not read the vault' in prompt
    assert 'do not understand what the user means' in prompt and 'VAULT:' in prompt
    assert str(tmp_path) + '/INDEX.md' in prompt
    monkeypatch.setattr(dot, 'VAULT', str(tmp_path / 'gibt-es-nicht'))
    assert '--add-dir' not in dot.stream_command(tmp_path / 'mcp.json')


def test_vault_line_is_split_from_the_answer():
    assert dot.split_vault('Der Rechner ist offen.') == ('Der Rechner ist offen.', '')
    assert dot.split_vault('Erledigt. VAULT: Glanz am Cursor passt, Thema win-fast.') == ('Erledigt.', 'Glanz am Cursor passt, Thema win-fast.')
    assert dot.split_vault('VAULT: nur eine Notiz') == ('Notiert.', 'nur eine Notiz')
    assert dot.split_vault('Datei MYVAULT: nein') == ('Datei MYVAULT: nein', '')
    assert dot.split_vault('Leer. VAULT:') == ('Leer. VAULT:', '')


class StubScribe:
    def __init__(self):
        self.items = []

    def submit(self, task, answer, memo):
        self.items.append((task, answer, memo))


def test_runner_hides_vault_line_and_keeps_memo_for_the_writer(tmp_path, monkeypatch):
    runner = make_runner(tmp_path, monkeypatch, [(True, 'Passt. VAULT: Glanz abgenommen.', 'sid-1'), (False, 'Fehler. VAULT: nichts', 'sid-1')])
    assert runner._run('glanz passt') == (True, 'Passt.')
    assert runner.memo == 'Glanz abgenommen.'
    assert runner._run('zweite') == (False, 'Fehler.')
    assert runner.memo == ''


def test_scribe_can_only_edit_inside_the_vault(tmp_path):
    cmd = dot.scribe_command()
    assert cmd[cmd.index('--permission-mode') + 1] == 'acceptEdits'
    allowed = cmd[cmd.index('--allowedTools') + 1:cmd.index('--append-system-prompt')]
    assert allowed == ['Read', 'Glob', 'Grep']
    assert '--strict-mcp-config' in cmd and not any('bypass' in part or 'skip-permissions' in part for part in cmd)
    prompt = dot.scribe_prompt('glanz passt', 'Passt.', 'Glanz abgenommen.')
    assert 'glanz passt' in prompt and 'Festzuhalten: Glanz abgenommen.' in prompt


def test_caret_index_counts_characters_not_utf16_units():
    assert dot.caret_index('hallo', 3) == 3
    assert dot.caret_index('a\U0001F600b', 3) == 2
    assert dot.caret_index('a\U0001F600b', 4) == 3
    assert dot.caret_index('ab', 99) == 2 and dot.caret_index('ab', -1) == 0


def test_mic_spot_sits_at_the_right_end_of_the_input():
    x, y, r = dot.mic_spot(808, 108, 12, 84, 2.0)
    assert (x, y, r) == (744.0, 54.0, 30.0)
    assert dot.mic_spot(808, 580, 12, 84, 2.0)[:2] == (744.0, 526.0)


def test_lost_engine_is_resumed_before_memory_is_dropped(tmp_path, monkeypatch):
    runner = make_runner(tmp_path, monkeypatch, [None, (True, 'weiter', 'sid-1')])
    runner.engine.running = True
    runner.session, runner.session_t = 'sid-1', __import__('time').time()
    assert runner._run('a') == (True, 'weiter')
    assert runner.engine.starts == ['sid-1'] and runner.session == 'sid-1'


def test_engine_shows_only_explicit_main_progress_and_keeps_final_answer(tmp_path, monkeypatch):
    engine = fake_engine(tmp_path, monkeypatch, 'progress')
    trace = []
    try:
        result = engine.ask('eins', lambda text: trace.append(('answer', text)), lambda: None,
                            lambda text: trace.append(('progress', text)))
        assert result == (True, 'Antwort 1 auf eins', 'sid-7')
        assert trace == [('progress', 'Ich prüfe die Tabellen'), ('answer', 'Antwort 1 auf eins')]
    finally:
        engine.stop()


def test_dot_progress_updates_stay_in_the_step_notch(monkeypatch):
    from types import SimpleNamespace

    runner = dot.Runner.__new__(dot.Runner)
    runner.jobs, runner.chats, runner.current = {}, {}, None
    runner.running_provider = runner.provider = 'Codex'
    runner.cancelled = runner.closing = False
    runner.on_change = lambda: None
    notices = []
    monkeypatch.setattr(dot.overlay, 'notice', notices.append)
    runner._take_message('Workbench', 'Codex')
    runner._progress('Workbench', 'Codex', 'Prüfe Workbench')
    assert notices == []
    assert codex_step({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'STATUS: Prüfe Workbench'}}) \
        == Step('write', 'Prüfe Workbench')

    preview = dot.Dot.__new__(dot.Dot)
    preview.runner = SimpleNamespace(job=runner.job, chat=runner.chat, provider='Codex')
    preview.voice_state = preview.voice_error = None
    assert preview._placeholder(2) == ('', '')
    assert preview._answer(2) == ('Codex', (('Workbench', 'working', '', False),))


def make_chat_runner():
    runner = dot.Runner.__new__(dot.Runner)
    runner.jobs, runner.chats, runner.current = {}, {}, None
    runner.provider, runner.running_provider = 'Claude', None
    runner.tasks = __import__('queue').Queue()
    runner.on_change = lambda: None
    return runner


def finish(runner, task, result, state='done'):
    runner.running_provider = 'Claude'
    runner._take_message(task, 'Claude')
    runner._set(task, 'working')
    runner._set(task, state, result)
    runner.running_provider = runner.current = None


def chars(text, style=''):
    return len(text)


def rows_of(runner):
    return plain(dot.bubble_rows([(i['task'], i['state'], i['result'], i['vault'])
                                  for i in runner.chat['items']], 100, chars))


def test_user_messages_show_until_every_answer_is_in_then_only_the_answer(monkeypatch):
    monkeypatch.setenv('WIN_FAST_DOT_QUICK', '0')
    runner = make_chat_runner()
    runner.submit('öffne Paint')
    runner.submit('und mal ein Herz')
    assert rows_of(runner) == [('user', 'öffne Paint'), ('user', 'und mal ein Herz')]
    finish(runner, 'öffne Paint', 'Paint ist offen.')
    assert rows_of(runner) == [('user', 'öffne Paint'), ('user', 'und mal ein Herz')]
    finish(runner, 'und mal ein Herz', 'Herz ist gemalt.')
    assert rows_of(runner) == [('text', 'Paint ist offen.'), ('text', 'Herz ist gemalt.')]


def test_new_message_after_answer_starts_a_fresh_bubble():
    runner = make_chat_runner()
    runner.submit('eins')
    finish(runner, 'eins', 'Antwort eins')
    runner.submit('zwei')
    assert [(i['task'], i['state']) for i in runner.chat['items']] == [('zwei', 'queued')]


def test_mid_stream_answer_then_more_work_updates_the_same_message():
    runner = make_chat_runner()
    runner.submit('eins')
    runner.running_provider = 'Claude'
    runner._take_message('eins', 'Claude')
    runner._set('eins', 'done', 'Zwischenstand')
    runner._set('eins', 'working')
    runner._set('eins', 'done', 'Fertig')
    assert [(i['task'], i['state'], i['result']) for i in runner.chat['items']] == [('eins', 'done', 'Fertig')]


def test_bubble_rows_show_error_and_new_chat():
    assert plain(dot.bubble_rows([('mach x', 'error', 'stopped', False)], 100, chars)) == [('error', 'stopped')]
    assert plain(dot.bubble_rows([(None, 'done', dot.NEW_CHAT, False)], 1000, chars)) == [('text', dot.NEW_CHAT)]
    assert plain(dot.bubble_rows([('a', 'done', 'ok', True)], 1000, chars)) == [('text', 'ok'),
                                                                                ('note', dot.VAULT_NOTE)]
    assert dot.bubble_rows([('a', 'done', '', False)], 1000, chars) == []


def test_errors_and_user_messages_stay_plain_text():
    rows = dot.bubble_rows([('**nicht fett**', 'working', None, False)], 100, chars)
    assert [(r.kind, r.segs) for r in rows] == [('user', ((0, '', '**nicht fett**'),))]
    rows = dot.bubble_rows([('x', 'error', '`kaputt`', False)], 100, chars)
    assert [(r.kind, r.segs) for r in rows] == [('error', ((0, '', '`kaputt`'),))]


def test_inline_markdown_becomes_styled_spans():
    assert inline_spans('Das ist **fett**, *kursiv*, `code x`, [Link](http://a.b) und snake_case_name') == [
        ('', 'Das ist '), ('b', 'fett'), ('', ', '), ('i', 'kursiv'), ('', ', '), ('c', 'code x'), ('', ', '),
        ('l', 'Link'), ('', ' und snake_case_name')]
    assert inline_spans('***beides*** und \\*kein\\* stern und ~~weg~~') == [
        ('bi', 'beides'), ('', ' und *kein* stern und '), ('s', 'weg')]
    assert inline_spans('2 * 3 * 4 bleibt so') == [('', '2 * 3 * 4 bleibt so')]


def test_markdown_blocks_lay_out_as_rows():
    text = ('# Titel\nErste Zeile\nzweite Zeile\n\n- eins\n- zwei\n  - tief\n1. erst\n\n```py\n  a = 1\n```\n'
            '> Zitat\n\n---\n| Name | Wert |\n|---|---:|\n| x | 10 |')
    rows = md_rows(text, 100, chars)
    assert [(r.block, r.h, r.segs) for r in rows] == [
        ('head', 1.0, ((0, 'bh', 'Titel'),)),
        ('gap', 0.2, ()),
        ('para', 1.0, ((0, '', 'Erste Zeile'),)),
        ('para', 1.0, ((0, '', 'zweite Zeile'),)),
        ('gap', 0.5, ()),
        ('item', 1.0, ((0, '', '•'), (4, '', 'eins'))),
        ('item', 1.0, ((0, '', '•'), (4, '', 'zwei'))),
        ('item', 1.0, ((4, '', '◦'), (8, '', 'tief'))),
        ('item', 1.0, ((0, '', '1.'), (4, '', 'erst'))),
        ('gap', 0.5, ()),
        ('code', 0.3, ()),
        ('code', 1.0, ((2, 'k', 'a = 1'),)),
        ('code', 0.3, ()),
        ('gap', 0.5, ()),
        ('quote', 1.0, ((4, '', 'Zitat'),)),
        ('gap', 0.5, ()),
        ('rule', 0.7, ()),
        ('gap', 0.5, ()),
        ('table', 1.0, ((0, 'bk', 'Name  Wert'),)),
        ('table', 1.0, ((0, 'k', 'x     10'),)),
    ]


def test_markdown_wraps_styled_words_and_splits_long_ones():
    rows = md_rows('Text hier mit **viel fett** drin. Superlangeswortohneleerzeichen', 20, chars)
    assert [r.segs for r in rows] == [
        ((0, '', 'Text hier mit'), (14, 'b', 'viel')),
        ((0, 'b', 'fett'), (5, '', 'drin.')),
        ((0, '', 'Superlangeswortohnel'),),
        ((0, '', 'eerzeichen'),),
    ]
    rows = md_rows('`' + 'x' * 30 + '`', 12, chars)
    assert [r.segs for r in rows] == [((0, 'c', 'x' * 12),), ((0, 'c', 'x' * 12),), ((0, 'c', 'x' * 6),)]
    rows = md_rows('```\n' + 'y' * 25 + '\n```', 14, chars)
    assert [r.segs for r in rows if r.h == 1.0] == [((2, 'k', 'y' * 10),), ((2, 'k', 'y' * 10),),
                                                    ((2, 'k', 'y' * 5),)]


def test_bubble_layers_draw_markdown_and_measure_height():
    pytest.importorskip('PIL')
    panel = dot.Dot.__new__(dot.Dot)
    panel.s, panel.we, panel.bpad, panel.line_h = 1.0, 380, 14, 20
    panel.md_fonts, panel.code_pad = {}, 4 * dot.SS
    panel.font_label = panel._md_font('')
    panel.font = panel._md_font('')
    text = '## Plan\n- **Schritt** eins mit `code`\n\n```\nprint(1)\n```\n' + '\n'.join(f'Zeile {n}' for n in range(12))
    panel.bubble_lines = dot.bubble_rows([('a', 'done', text, False)], (380 - 28) * dot.SS, panel._measure)
    panel._bubble_layers()
    assert panel.bubble_h == sum(round(r.h * 20) for r in panel.bubble_lines)
    assert panel.bubble_text.size == (380, panel.bubble_h)
    assert panel._scroll_limit() == panel.bubble_h - dot.MAX_LINES * 20
    assert panel.bubble_back.size == (380, 28 + dot.MAX_LINES * 20)
    assert panel.bubble_text.getbbox() is not None


def test_system_prompt_carries_the_speed_rules_for_both_providers():
    text = dot.SYSTEM.format(vault='V')
    for rule in ('at the same time', 'background', 'Never sleep longer than 1 s', 'never poll',
                 'windows tool', '"pid:N"', 'zoomin', 'notify_when_idle'):
        assert rule in text
    assert '{' not in text and 'V/INDEX.md' in text


def test_new_chat_replaces_the_bubble():
    runner = make_chat_runner()
    runner.submit('eins')
    finish(runner, 'eins', 'ok')
    runner._set('/new', 'done', dot.NEW_CHAT)
    assert runner.chat['items'] == [{'task': None, 'state': 'done', 'result': dot.NEW_CHAT, 'vault': False}]


def simulate_hover(zones, focused=True, seconds=3.0):
    dt = 1 / 60
    p, target, hover_t, leave_t = 0.0, 0, None, None
    flips = []
    for i in range(int(seconds / dt)):
        now = i * dt
        zone = zones(now)
        over = zone == 'bar' or (zone == 'text' and p > 0.5)
        hover_t, leave_t, hovering, lingering = dot.hover_update(hover_t, leave_t, now, over, target, False, False)
        keep = focused and now - (leave_t or -1.0) < dot.GRACE and leave_t is not None
        want = 1 if hovering or keep or lingering else 0
        if want != target:
            flips.append((round(now, 2), want))
            target = want
        p = min(1.0, p + dt / dot.OPEN) if target else max(0.0, p - dt / dot.CLOSE)
    return flips, target


def test_returning_to_the_text_keeps_the_dot_open():
    for away in (0.1, 0.25, 0.4):
        flips, target = simulate_hover(lambda t: 'bar' if t < 0.6 else 'out' if t < 0.6 + away else 'text')
        assert flips == [(0.1, 1)] and target == 1


def test_returning_while_it_closes_never_flickers():
    for away in (0.5, 0.55, 0.6, 0.65, 0.7, 1.5):
        flips, _ = simulate_hover(lambda t: 'bar' if t < 0.6 else 'out' if t < 0.6 + away else 'text')
        assert len(flips) <= 3, (away, flips)
        late = [f for f in flips if f[0] > 0.6 + away + 0.3]
        assert late == [], (away, flips)


def test_hover_opens_after_a_short_delay_but_holds_at_once_when_open():
    _, _, hovering, _ = dot.hover_update(None, None, 1.0, True, 0, False, False)
    assert not hovering
    _, _, hovering, _ = dot.hover_update(None, 0.9, 1.0, True, 1, False, False)
    assert hovering
    _, _, hovering, _ = dot.hover_update(None, None, 1.0, True, 1, False, True)
    assert not hovering


def test_ambient_records_only_changes_and_keeps_twelve(monkeypatch):
    from win_fast import ambient

    active = iter([('YouTube', 'chrome.exe')] * 3 + [None] * 2
                  + [(f'File {i}', 'Code.exe') for i in range(14)])
    monkeypatch.setattr(ambient, 'foreground', lambda: next(active))
    monkeypatch.setattr(ambient, 'grab', lambda: b'jpeg')
    context = ambient.Ambient()
    for _ in range(5):
        context.tick()
    assert len(context.changes) == 1
    for _ in range(14):
        context.tick()
    assert len(context.changes) == 12
    assert context.changes[0][1:] == ('File 2', 'Code.exe')
    assert context.changes[-1][1:] == ('File 13', 'Code.exe')


def test_ambient_skips_all_own_window_classes(monkeypatch):
    from types import SimpleNamespace
    from win_fast import ambient

    class Foreground:
        def __call__(self):
            return 42

    window_class = ['winfast_dot']

    def class_name(handle, buf, size):
        buf.value = window_class[0]

    def title(handle, buf, size):
        buf.value = 'YouTube'

    user32 = SimpleNamespace(GetForegroundWindow=Foreground(), GetClassNameW=class_name,
                             GetWindowTextW=title, GetWindowThreadProcessId=lambda *a: None)
    monkeypatch.setattr(ctypes.windll, 'user32', user32)
    monkeypatch.setattr(ambient.uia, 'process_exe', lambda pid: 'chrome.exe')
    for name in ('winfast_dot', 'winfast_cursor', 'winfast_notice', 'winfast_island', 'winfast_steps'):
        window_class[0] = name
        assert ambient.foreground() is None
    window_class[0] = 'Chrome_WidgetWin_1'
    assert ambient.foreground() == ('YouTube', 'chrome.exe')


def test_ambient_grab_is_small_jpeg_and_can_be_disabled(monkeypatch):
    import io
    from PIL import Image
    from win_fast import ambient

    monkeypatch.setattr(ambient.ImageGrab, 'grab', lambda: Image.new('RGB', (1600, 2560)))
    image = Image.open(io.BytesIO(ambient.grab()))
    assert image.format == 'JPEG' and image.size == (800, 1280)
    monkeypatch.setenv('WIN_FAST_DOT_AMBIENT', '0')
    assert not ambient.enabled()
    monkeypatch.setenv('WIN_FAST_DOT_AMBIENT', '1')
    assert ambient.enabled()


def test_user_line_context_image_and_replay_keep_the_task():
    import base64

    context = "Kontext (automatisch): zuletzt aktiv: 09:51 Chrome - 'YouTube'; jetzt: Chrome"
    event = json.loads(dot.user_line('öffne Paint', context, b'jpeg'))
    assert event == {'type': 'user', 'message': {'role': 'user', 'content': [
        {'type': 'text', 'text': 'öffne Paint'}, {'type': 'text', 'text': context},
        {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg',
                                     'data': base64.b64encode(b'jpeg').decode()}}]}}
    event['isReplay'] = True
    assert dot.own_replay(event, 'öffne Paint')
    assert not dot.own_replay(event, 'öffne')
    event = json.loads(dot.user_line('Kontext (automatisch): selbst getippt', context))
    event['isReplay'] = True
    assert dot.own_replay(event, 'Kontext (automatisch): selbst getippt')


def test_engine_adds_ambient_context_before_writing(tmp_path, monkeypatch):
    from types import SimpleNamespace

    engine = fake_engine(tmp_path, monkeypatch, 'replay')
    engine.ambient = SimpleNamespace(snapshot=lambda: ('Kontext (automatisch): Editor', b'jpeg'))
    try:
        assert engine.ask('eins', lambda text: None, lambda: None) == (True, 'Antwort 1 auf eins', 'sid-7')
    finally:
        engine.stop()


def test_ambient_refresh_is_bounded_and_cached_images_are_immediate(monkeypatch):
    import threading
    import time
    from win_fast import ambient

    context = ambient.Ambient()
    blocked, release = threading.Event(), threading.Event()
    monkeypatch.setattr(ambient, 'foreground', lambda: ('Editor', 'notepad.exe'))

    def slow_grab():
        blocked.set()
        release.wait(2)
        return b'fresh'

    monkeypatch.setattr(ambient, 'grab', slow_grab)
    context.image = b'old'
    context.start()
    try:
        assert blocked.wait(1)
        start = time.perf_counter()
        text, image = context.snapshot()
        assert time.perf_counter() - start < 0.15
        assert image == b'old' and 'jetzt:' in text and 'notepad.exe' in text
        release.set()
        assert context.ready.wait(1)
        start = time.perf_counter()
        assert context.snapshot()[1] == b'fresh'
        assert time.perf_counter() - start < 0.05
    finally:
        release.set()
        context.stop()


INTERVENING_CLAUDE = r'''
import json, sys
def emit(event):
    print(json.dumps(event), flush=True)
first = json.loads(sys.stdin.readline())
emit(dict(first, isReplay=True))
emit({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'act'}]}})
control = json.loads(sys.stdin.readline())
assert control['type'] == 'control_request' and control['request']['subtype'] == 'interrupt'
second = json.loads(sys.stdin.readline())
assert second['message']['content'][0]['text'] == 'Der Nutzer greift ein: zwei (vorherige Aufgabe: eins)'
emit({'type': 'result', 'is_error': True, 'result': 'old interrupted'})
emit(dict(second, isReplay=True))
emit({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Antwort zwei'}]}})
emit({'type': 'result', 'subtype': 'success', 'result': 'Antwort zwei', 'session_id': 'sid-7'})
for line in sys.stdin:
    event = json.loads(line)
    emit(dict(event, isReplay=True))
    emit({'type': 'result', 'result': 'Antwort drei', 'session_id': 'sid-7'})
'''


def test_runner_intervenes_in_busy_engine_and_assigns_answer_to_new_message(tmp_path, monkeypatch):
    import threading
    from types import SimpleNamespace

    monkeypatch.setattr(sys.modules[__name__], 'FAKE_CLAUDE', INTERVENING_CLAUDE)
    engine = fake_engine(tmp_path, monkeypatch, 'plain')
    snapshots = []
    engine.ambient = SimpleNamespace(snapshot=lambda: (snapshots.append(threading.get_ident()) or
                                                       'Kontext (automatisch): Editor', b'jpeg'))
    runner = make_runner(tmp_path, monkeypatch, [])
    runner.engine = engine
    runner.running_provider, runner.busy = 'Claude', True
    runner.tasks = __import__('queue').Queue()
    runner.closing = False
    ready = threading.Event()
    runner._step = lambda *a: ready.set()
    runner._take_message('eins', 'Claude')
    runner._set('eins', 'working')
    replies = []

    def work():
        ok, text = runner._run('eins')
        runner._set(runner.current['task'], 'done' if ok else 'error', text)
        replies.append((ok, text))

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    try:
        assert ready.wait(2)
        runner.submit('zwei')
        worker.join(3)
        assert not worker.is_alive()
        assert replies == [(True, 'Antwort zwei')]
        assert runner.tasks.empty()
        assert snapshots and threading.get_ident() not in snapshots
        assert [(i['task'], i['state'], i['result']) for i in runner.chat['items']] == [
            ('eins', 'done', 'Durch neue Nachricht unterbrochen.'), ('zwei', 'done', 'Antwort zwei')]
        assert engine.ask('drei', lambda text: None, lambda: None)[1] == 'Antwort drei'
        assert not engine.intervene('zu spät')
    finally:
        engine.stop()


def test_codex_still_queues_while_busy():
    runner = make_chat_runner()
    runner.provider = runner.running_provider = 'Codex'
    runner.busy = True
    runner.submit('weiter')
    assert runner.tasks.get_nowait() == ('task', 'weiter', 'Codex')


@pytest.mark.parametrize(('stalled', 'alive', 'expected'), [
    (0, True, ''), (3.1, True, ''), (19.99, True, ''),
    (20, True, 'ui thread stalled for 20 s'), (40, True, 'ui thread stalled for 20 s'),
    (0, False, 'runner worker died')])
def test_watchdog_restart_decision(stalled, alive, expected):
    assert dot.restart_reason(stalled, alive) == expected


def test_watchdog_spawns_detached_same_interpreter_and_kills_engines(monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    calls = []
    process = SimpleNamespace(poll=lambda: None, kill=lambda: calls.append('kill'))
    panel = dot.Dot.__new__(dot.Dot)
    panel.runner = SimpleNamespace(engine=SimpleNamespace(proc=process), codex=SimpleNamespace(proc=process))
    monkeypatch.setattr(dot, 'note', lambda text, **kw: calls.append((text, kw)))
    monkeypatch.setattr(dot.subprocess, 'Popen', lambda args, **kw: calls.append((args, kw)))
    monkeypatch.setattr(dot.os, '_exit', lambda code: calls.append(('exit', code)))
    panel._restart('runner worker died')
    assert calls[0] == ('self restart: runner worker died', {'sync': True})
    args, options = calls[1]
    assert Path(args[0]).parent == Path(sys.executable).parent
    assert args[1:] == ['-m', 'win_fast.dot']
    assert options['env']['WIN_FAST_DOT_RESTART'] == '1'
    assert options['creationflags'] == dot.NO_WINDOW | dot.subprocess.DETACHED_PROCESS
    assert calls[2:] == ['kill', 'kill', ('exit', 1)]


def test_codex_attaches_context_and_temporary_image_and_cleans_up(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    from win_fast import codex_chat

    paths = []
    program = r'''
import json, pathlib, sys
assert pathlib.Path(sys.argv[1]).read_bytes() == b'jpeg'
assert sys.stdin.read() == 'eins\n\nKontext (automatisch): Editor'
print(json.dumps({'type': 'thread.started', 'thread_id': '9c0aa008-232e-4f85-b29f-a852bff079f1'}))
print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'ok'}}))
print(json.dumps({'type': 'turn.completed'}))
'''

    def command(server, instructions, thread_id, image):
        paths.append(Path(image))
        return [sys.executable, '-u', '-c', program, str(image)]

    monkeypatch.setattr(codex_chat, 'command', command)
    chat = codex_chat.CodexChat(tmp_path)
    chat.ambient = SimpleNamespace(snapshot=lambda: ('Kontext (automatisch): Editor', b'jpeg'))
    assert chat.ask('eins', {}, '', 5, lambda p: None, lambda p: p.kill(), lambda: False) == (True, 'ok')
    assert paths and not paths[0].exists()


def test_codex_image_flag_is_on_both_initial_and_resumed_commands(monkeypatch):
    from win_fast import codex_chat

    monkeypatch.setattr(codex_chat, 'executable', lambda: 'codex.exe')
    server = {'command': 'win-fast', 'args': []}
    for session in (None, 'session'):
        args = codex_chat.command(server, '', session, 'screen.jpg')
        assert args[-3:] == ['--image', 'screen.jpg', '-']
        if session:
            assert args[-5:-3] == ['resume', session]


@pytest.mark.parametrize('restart', [False, True])
def test_restart_flag_retries_mutex_without_leaking_handles(monkeypatch, restart):
    from types import SimpleNamespace

    calls = []

    def create(*args):
        attempts = calls.count('create')
        calls.append('create')
        ctypes.set_last_error(183 if attempts < 2 else 0)
        return 42

    k32 = SimpleNamespace(CreateMutexW=create, CloseHandle=lambda handle: calls.append(('close', handle)))
    monkeypatch.setattr(dot, '_api', lambda: (None, None, k32))
    monkeypatch.setattr(dot, '_extend', lambda *args: None)
    monkeypatch.setattr(dot.time, 'sleep', lambda delay: calls.append(('sleep', delay)))
    monkeypatch.setattr(dot.time, 'monotonic', lambda: 0)

    def started():
        raise RuntimeError('dot started')

    monkeypatch.setattr(dot, 'Dot', started)
    monkeypatch.setenv('WIN_FAST_DOT_RESTART', '1' if restart else '0')
    if restart:
        with pytest.raises(RuntimeError, match='dot started'):
            dot.run()
        assert calls.count('create') == 3
        assert calls.count(('close', 42)) == 2
        assert calls.count(('sleep', 0.1)) == 2
    else:
        dot.run()
        assert calls == ['create', ('close', 42)]
    assert 'WIN_FAST_DOT_RESTART' not in dot.os.environ


def test_browser_steps_bring_aurum_to_the_front(monkeypatch):
    from win_fast import actions, uia
    from win_fast.steps import tool_step
    assert dot.browser_step(tool_step('mcp__bolt__aurum_open', {'url': 'https://de.wikipedia.org/wiki/Enten'}))
    assert dot.browser_step(tool_step('mcp__aurum__aurum_read', {'tab': 9}))
    assert not dot.browser_step(tool_step('mcp__aurum__aurum_fetch', {'urls': ['https://a.at']}))
    assert not dot.browser_step(tool_step('Write', {'file_path': 'C:/x/Aurum.md'}))
    shown = []
    monkeypatch.setattr(uia, '_top_windows', lambda: [(3, 'Claude', 0, 0, 0), (7, 'Enten - Wikipedia - Aurum', 0, 0, 0)])
    monkeypatch.setattr(uia, 'own_overlay', lambda h: False)
    monkeypatch.setattr(actions, 'foreground_root', lambda: 3)
    monkeypatch.setattr(actions, 'present', lambda h, label='': shown.append((h, label)))
    assert dot.show_browser() == 7 and shown == [(7, 'Aurum')]
    monkeypatch.setattr(actions, 'foreground_root', lambda: 7)
    shown.clear()
    assert dot.show_browser() == 7 and shown == []
