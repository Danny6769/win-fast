import json
import sys

import pytest

from win_fast import dot
from win_fast.dot import TextField, fit, pill_rect
from win_fast.mdtext import inline_spans, md_rows, plain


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

    def ask(self, task, on_answer, on_working, on_progress=None):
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


def test_dot_progress_updates_use_top_notice_only(monkeypatch):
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
    assert notices == ['Prüfe Workbench']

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


def test_user_messages_show_until_every_answer_is_in_then_only_the_answer():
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
