import json
import queue
import threading
import time
from types import SimpleNamespace

import pytest

from win_fast import dot, quick, uia
from win_fast.steps import Step
from test_dot import StubEngine, make_runner
from test_unit import cached_element


@pytest.mark.parametrize(('text', 'expected'), [
    ('öffne Paint', ('open', 'Paint')),
    ('OEFFNE Visual Studio Code', ('open', 'Visual Studio Code')),
    ('starte Rechner', ('open', 'Rechner')),
    ('open Notepad', ('open', 'Notepad')),
    ('start Paint', ('open', 'Paint')),
    ('Kannst du bitte mal öffne Paint bitte', ('open', 'Paint')),
    ('mach bitte open Paint', ('open', 'Paint')),
    ('klick Speichern', ('click', 'Speichern')),
    ('klicke auf Speichern', ('click', 'Speichern')),
    ('drück auf Speichern', ('click', 'Speichern')),
    ('drücke Speichern', ('click', 'Speichern')),
    ('click Save As', ('click', 'Save As')),
    ('klicke bitte auf Speichern mal', ('click', 'Speichern')),
    ('drücke Enter', ('key', 'enter')),
    ('drück ESC', ('key', 'esc')),
    ('press escape', ('key', 'escape')),
    ('press tab', ('key', 'tab')),
    ('drücke Leertaste', ('key', 'space')),
    ('drücke backspace', ('key', 'backspace')),
    ('drücke Entf', ('key', 'delete')),
    ('drücke Pfeil hoch', ('key', 'up')),
    ('drücke Pfeil runter', ('key', 'down')),
    ('drücke Pfeil links', ('key', 'left')),
    ('drücke Pfeil rechts', ('key', 'right')),
    ('press F12', ('key', 'f12')),
    ('press ctrl+x', ('key', 'ctrl+x')),
    ('drücke Strg + Shift + s', ('key', 'ctrl+shift+s')),
    ('scroll runter', ('scroll', 'down')),
    ('scrolle nach unten', ('scroll', 'down')),
    ('scroll hoch', ('scroll', 'up')),
    ('scrolle nach oben bitte', ('scroll', 'up')),
])
def test_parse_accepts_only_simple_shapes(text, expected):
    assert quick.parse(text) == expected


@pytest.mark.parametrize('text', [
    '', None, 'Paint', 'öffne', 'öffne Paint und Editor', 'open Paint and Notepad',
    'öffne Paint dann klick Speichern', 'öffne Paint, starte Editor', 'press enter; press tab',
    'öffne Paint\nstarte Editor', 'öffne Paint?', 'Kannst du Paint öffnen', 'Ist Paint offen',
    'Wo ist Speichern', 'öffne Paint und dann male ein Bild', 'öffne Paint im Hintergrund',
    'klicke nicht auf Löschen', 'drücke enter zweimal', 'press unknown', 'press f13',
    'press ctrl+banana', 'press x+s', 'klicke Enter', 'drücke auf Esc', 'scroll runter 3',
    'scrolle nach oben und unten', 'öffne Paint oder Editor', 'open https://example.com',
    'open Paint & start Editor', 'öffne Paint weil ich zeichnen will',
])
def test_parse_rejects_questions_multiple_actions_and_extra_content(text):
    assert quick.parse(text) is None


@pytest.fixture
def shortcuts(monkeypatch):
    entries = [('visual studio code', 'code.lnk'), ('visual studio', 'studio.lnk'),
               ('firefox', 'firefox.lnk'), ('mozilla firefox private', 'private.lnk'),
               ('mysql workbench', 'workbench.lnk')]
    monkeypatch.setattr(quick, '_shortcuts', lambda: entries)
    return entries


def test_resolve_app_exact_prefix_whole_word_and_ambiguous(shortcuts):
    assert quick.resolve_app('VISUAL STUDIO') == 'studio.lnk'
    assert quick.resolve_app('fire') == 'firefox.lnk'
    assert quick.resolve_app('workbench') == 'workbench.lnk'
    assert quick.resolve_app('firefox') == 'firefox.lnk'
    assert quick.resolve_app('visual') is None
    assert quick.resolve_app('sql') is None
    assert quick.resolve_app('missing') is None
    assert quick.resolve_app('') is None
    shortcuts.append(('firefox', 'another.lnk'))
    assert quick.resolve_app('firefox') is None


@pytest.mark.parametrize(('name', 'target'), list(quick.ALIASES.items()))
def test_resolve_app_aliases(shortcuts, name, target):
    assert quick.resolve_app(name.upper()) == target


def test_shortcut_index_is_cached_recursive_and_excludes_support_links(tmp_path, monkeypatch):
    for variable in ('APPDATA', 'PROGRAMDATA'):
        base = tmp_path / variable
        monkeypatch.setenv(variable, str(base))
        root = base / 'Microsoft/Windows/Start Menu/Programs/Tools'
        root.mkdir(parents=True)
        for name in ('App.lnk', 'Site.URL', 'Help.lnk', 'Uninstall App.lnk', 'Readme.url', 'other.txt'):
            (root / name).touch()
    monkeypatch.setattr(quick, '_index', None)
    index = quick._shortcuts()
    assert len(index) == 4
    assert {name for name, _ in index} == {'app', 'site'}
    assert quick._shortcuts() is index


def rec(name, kind='Button', enabled=True, id=1):
    return uia.Rec(kind, name, (0, 0, 100, 30), enabled=enabled, id=id)


def test_resolve_element_exact_unique_prefix_and_ambiguous(monkeypatch):
    records = [rec('Speichern'), rec('Speichern unter', id=2), rec('Schließen', id=3),
               rec('Hilfe', kind='Text', id=4), rec('Löschen', enabled=False, id=5)]
    monkeypatch.setattr(uia, 'resolve_window', lambda window: window)
    monkeypatch.setattr(uia, 'scan', lambda *a, **k: (None, records))
    assert quick.resolve_element(42, 'SPEICHERN') is records[0]
    assert quick.resolve_element(42, 'schliessen') is records[2]
    assert quick.resolve_element(42, 'Speich') is None
    assert quick.resolve_element(42, 'Hilfe') is None
    assert quick.resolve_element(42, 'Löschen') is None
    assert quick.resolve_element(42, '') is None
    records.append(rec('Löschen dauerhaft', id=7))
    assert quick.resolve_element(42, 'Löschen') is None
    records.append(rec('Speichern', id=6))
    assert quick.resolve_element(42, 'Speichern') is None


def test_resolve_element_rejects_slow_scan(monkeypatch):
    clock = iter((0, 0.41))
    monkeypatch.setattr(quick.time, 'perf_counter', lambda: next(clock))
    monkeypatch.setattr(uia, 'resolve_window', lambda window: window)
    monkeypatch.setattr(uia, 'scan', lambda *a, **k: (None, [rec('OK')]))
    assert quick.resolve_element(42, 'OK') is None


def test_resolve_element_rejects_incomplete_scan(monkeypatch):
    monkeypatch.setattr(uia, 'resolve_window', lambda window: window)

    def scan(*args, **kwargs):
        assert kwargs['strict'] and kwargs['deep'] and kwargs['budget'] == 0.3
        raise uia.UIError('element scan is incomplete')

    monkeypatch.setattr(uia, 'scan', scan)
    assert quick.resolve_element(42, 'OK') is None


def test_strict_element_traversal_rejects_limits_and_provider_failures(monkeypatch):
    child = cached_element(2, 'OK')
    child.FindAllBuildCache = lambda *a: SimpleNamespace(Length=0)
    parent = cached_element(1, 'Root')
    parent.BuildUpdatedCache = lambda cache: parent
    parent.FindAllBuildCache = lambda *a: SimpleNamespace(Length=1, GetElement=lambda i: child)
    root = SimpleNamespace(Element=parent)
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(ControlTypeNames={1: 'WindowControl', 2: 'ButtonControl'}))
    monkeypatch.setattr(uia, '_client', lambda: SimpleNamespace(CreateTrueCondition=lambda: True))
    monkeypatch.setattr(uia, '_cache', lambda: object())
    assert len(list(uia._elements(root, strict=True))) == 2
    with pytest.raises(uia.UIError, match='limit'):
        list(uia._elements(root, limit=1, strict=True))

    def unavailable(*args):
        raise RuntimeError('provider unavailable')

    parent.FindAllBuildCache = unavailable
    assert len(list(uia._elements(root))) == 1
    with pytest.raises(uia.UIError, match='incomplete'):
        list(uia._elements(root, strict=True))


def test_strict_scan_rejects_unreadable_records(monkeypatch):
    root = SimpleNamespace(NativeWindowHandle=42, Name='Editor')
    bad = SimpleNamespace(GetCachedPropertyValue=lambda pid: None)
    monkeypatch.setattr(uia, 'auto', lambda: SimpleNamespace(ControlTypeNames={1: 'ButtonControl'}))
    monkeypatch.setattr(uia, '_elements', lambda *a, **k: iter([(bad, None)]))
    assert uia.scan(root, False)[1] == []
    with pytest.raises(uia.UIError, match='incomplete'):
        uia.scan(root, False, strict=True)


def test_target_window_follows_z_order_and_skips_overlays_shell_and_minimized(monkeypatch):
    windows = [(i, f'Window {i}', 100, False, False) for i in range(1, 8)]
    windows[0] = (1, '', 100, False, False)
    monkeypatch.setattr(uia, '_top_windows', lambda: windows)
    monkeypatch.setattr(uia, 'own_overlay', lambda h: h == 2)
    monkeypatch.setattr(uia, 'cloaked', lambda h: h == 5)
    classes = {3: 'Shell_TrayWnd', 6: 'Progman'}

    def class_name(handle, buffer, length):
        buffer.value = classes.get(handle.value, 'Application')

    monkeypatch.setattr(quick.ctypes.windll.user32, 'GetClassNameW', class_name)
    monkeypatch.setattr(quick.ctypes.windll.user32, 'IsIconic', lambda h: h.value == 4)
    assert quick.target_window() == 7
    windows.pop()
    assert quick.target_window() is None


def test_run_click_requires_action_confirmation(monkeypatch):
    called = []
    monkeypatch.setattr(quick, 'target_window', lambda: 42)
    monkeypatch.setattr(quick, 'resolve_element', lambda *a: rec('Speichern unter', id=7))

    def execute(plan, **kwargs):
        called.append((plan, kwargs))
        return True, ['ok 0 focus Editor', 'ok 1 click via Invoke'], [], [], None

    monkeypatch.setattr(quick.actions, 'run_steps', execute)
    ok, answer, step = quick.run('klick Speichern')
    assert ok and answer == 'Ich habe auf „Speichern unter“ geklickt.'
    assert called == [([{'click': 7}], {'window': '42'})]
    monkeypatch.setattr(quick.actions, 'run_steps', lambda *a, **k: (True, ['ok'], [], [], None))
    assert quick.run('klick Speichern')[0] is False


def test_run_open_waits_for_matching_new_window(monkeypatch):
    monkeypatch.setattr(quick, '_windows', lambda: [(1, 'Existing')])
    monkeypatch.setattr(uia, '_top_windows', lambda: [(1, 'Existing', 100, False, False)])
    called = []
    monkeypatch.setattr(quick.actions, 'run_steps', lambda plan: (called.append(plan) or True, [], [], [], None))
    monkeypatch.setattr(quick, '_opened', lambda target, baseline: target == 'mspaint' and baseline == {1})
    assert quick.run('öffne Paint')[:2] == (True, 'Paint ist offen.')
    assert called == [[{'run': 'mspaint'}]]


def test_open_verification_does_not_accept_old_or_unrelated_windows(monkeypatch):
    monkeypatch.setattr(quick, '_windows', lambda: [(1, 'Paint'), (2, 'Editor')])
    monkeypatch.setattr(uia, 'window_pid', lambda h: h)
    monkeypatch.setattr(uia, 'process_exe', lambda pid: 'notepad.exe')
    assert not quick._opened('mspaint', {1})
    monkeypatch.setattr(uia, 'process_exe', lambda pid: 'mspaint.exe')
    assert quick._opened('mspaint', {1})


def test_run_open_timeout_and_failures_are_short_german_answers(monkeypatch):
    monkeypatch.setattr(quick, '_windows', lambda: [])
    monkeypatch.setattr(quick.actions, 'run_steps', lambda *a, **k: (True, [], [], [], None))
    monkeypatch.setattr(quick, '_opened', lambda *a: False)
    clock = iter((0, 6))
    monkeypatch.setattr(quick.time, 'monotonic', lambda: next(clock))
    assert quick.run('öffne Paint')[:2] == (False, 'Paint hat sich nicht geöffnet.')
    assert quick.run('erkläre Paint') is None
    monkeypatch.setattr(quick, 'target_window', lambda: None)
    assert quick.run('press enter')[0] is False


@pytest.mark.parametrize(('text', 'plan'), [
    ('press enter', {'key': 'enter'}), ('scroll runter', {'scroll': 9, 'by': 'down'}),
])
def test_run_key_and_scroll_use_existing_actions(monkeypatch, text, plan):
    called = []
    monkeypatch.setattr(quick, 'target_window', lambda: 42)
    monkeypatch.setattr(uia, 'resolve_window', lambda window: window)
    monkeypatch.setattr(uia, 'scan', lambda *a, **k: (None, [rec('Editor', kind='Window', id=9)]))
    monkeypatch.setattr(quick.actions, 'run_steps', lambda p, **k: (called.append((p, k)) or True, [], [], [], None))
    assert quick.run(text)[0]
    assert called == [([plan], {'window': '42'})]


@pytest.fixture
def runner_factory(tmp_path, monkeypatch):
    runners = []
    monkeypatch.setattr(dot, 'HOME', tmp_path)
    monkeypatch.setattr(dot, 'note', lambda *a: None)
    monkeypatch.setattr(dot, 'selected_provider', lambda: 'Claude')
    monkeypatch.setattr(dot, 'Scribe', lambda: SimpleNamespace(submit=lambda *a: None))
    monkeypatch.delenv('WIN_FAST_DOT_QUICK', raising=False)

    def create(replies):
        engine = StubEngine(replies)
        engine.stop = lambda: setattr(engine, 'running', False)
        engine.proc = None
        engine.intervene = lambda task: False
        monkeypatch.setattr(dot, 'Engine', lambda: engine)
        runner = dot.Runner(lambda: None)
        runners.append(runner)
        return runner

    yield create
    for runner in runners:
        runner.shutdown()
        runner.worker.join(2)


def wait_done(runner, task):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if runner.job and runner.job['task'] == task and runner.job['state'] == 'done' and not runner.busy:
            return
        time.sleep(0.001)
    pytest.fail('runner did not finish')


def test_runner_quick_handled_without_engine_and_remembers_result(runner_factory, monkeypatch, tmp_path):
    threads = []
    runner = runner_factory([(True, 'Modellantwort', 'sid')])
    step = Step('run', 'öffnet Paint')
    monkeypatch.setattr(quick, 'run', lambda text, on_step=None: (threads.append(threading.current_thread()) or True,
                                                  'Paint ist offen.', step))
    runner.submit('öffne Paint')
    wait_done(runner, 'öffne Paint')
    assert runner.engine.asked == []
    assert threads[0] is not threading.current_thread() and threads[0] is not runner.worker
    assert runner.chat['items'] == [{'task': 'öffne Paint', 'state': 'done', 'result': 'Paint ist offen.', 'vault': False}]
    assert runner.live.provider == 'Schnell'
    assert 'öffne Paint\tPaint ist offen.' in (tmp_path / 'tasks.log').read_text(encoding='utf-8')
    assert runner.engine.ambient is runner.codex.ambient
    assert 'öffne Paint: Paint ist offen.' in runner.engine.ambient.snapshot()[0]
    runner.submit('Was ist passiert')
    wait_done(runner, 'Was ist passiert')
    assert runner.engine.asked == ['Was ist passiert']


@pytest.mark.parametrize('reply', [None, (False, 'Nicht eindeutig.', Step('run', 'öffnet Paint'))])
def test_runner_falls_back_to_original_task(runner_factory, monkeypatch, reply):
    runner = runner_factory([(True, 'Modellantwort', 'sid')])
    monkeypatch.setattr(quick, 'run', lambda text, on_step=None: reply)
    runner.submit('öffne Paint')
    wait_done(runner, 'öffne Paint')
    assert runner.engine.asked == ['öffne Paint']
    assert len(runner.chat['items']) == 1
    assert runner.job['result'] == 'Modellantwort'


def test_runner_disabled_quick_uses_model(runner_factory, monkeypatch):
    runner = runner_factory([(True, 'Modellantwort', 'sid')])
    monkeypatch.setenv('WIN_FAST_DOT_QUICK', '0')
    monkeypatch.setattr(quick, 'run', lambda text, on_step=None: pytest.fail('quick was called'))
    runner.submit('öffne Paint')
    wait_done(runner, 'öffne Paint')
    assert runner.engine.asked == ['öffne Paint']


def test_codex_quick_uses_codex_bubble_and_log_without_calling_model(runner_factory, monkeypatch, tmp_path):
    runner = runner_factory([])
    runner.provider = 'Codex'
    runner.codex.directory = tmp_path / 'codex'
    monkeypatch.setattr(quick, 'run', lambda text, on_step=None: (True, 'Paint ist offen.', Step('run', 'öffnet Paint')))
    monkeypatch.setattr(runner.codex, 'ask', lambda *a: pytest.fail('Codex was called'))
    runner.submit('öffne Paint')
    wait_done(runner, 'öffne Paint')
    assert not runner.engine.asked
    assert runner.chat['items'][0]['result'] == 'Paint ist offen.'
    assert 'Paint ist offen.' in (runner.codex.directory / 'tasks.log').read_text(encoding='utf-8')
    assert 'öffne Paint' in runner.codex.ambient.snapshot()[0]


@pytest.mark.parametrize('provider', ['Claude', 'Codex'])
def test_runner_busy_keeps_intervention_or_queue(tmp_path, monkeypatch, provider):
    runner = make_runner(tmp_path, monkeypatch, [])
    runner.tasks = queue.Queue()
    runner.provider = runner.running_provider = provider
    runner.busy = True
    seen = []
    runner.engine.intervene = lambda task: seen.append(task) or True
    monkeypatch.setattr(quick, 'parse', lambda text: pytest.fail('busy task entered quick parser'))
    runner.submit('öffne Paint')
    if provider == 'Claude':
        assert seen == ['öffne Paint'] and runner.tasks.empty()
    else:
        assert not seen
        assert runner.tasks.get_nowait() == ('task', 'öffne Paint', 'Codex')


def test_tasks_arriving_during_quick_wait_and_fallback_stays_first(runner_factory, monkeypatch):
    runner = runner_factory([(True, 'Erste Antwort', 'sid'), (True, 'Zweite Antwort', 'sid')])
    entered, release = threading.Event(), threading.Event()

    def run(text, on_step=None):
        entered.set()
        assert release.wait(2)
        return None

    monkeypatch.setattr(quick, 'run', run)
    runner.submit('öffne Paint')
    assert entered.wait(1)
    runner.submit('klick Speichern')
    assert not runner.engine.asked
    release.set()
    wait_done(runner, 'klick Speichern')
    assert runner.engine.asked == ['öffne Paint', 'klick Speichern']


def test_quick_context_preserves_ambient_and_reaches_engine_stdin():
    context = dot.QuickContext(SimpleNamespace(snapshot=lambda: ('Fensterkontext', b'image')))
    context.notes = ['öffne Paint: Paint ist offen.']
    engine = dot.Engine()
    engine.ambient = context
    written = []
    engine.proc = SimpleNamespace(stdin=SimpleNamespace(write=written.append, flush=lambda: None))
    engine._send('weiter')
    content = json.loads(written[0])['message']['content']
    assert content[0]['text'] == 'weiter'
    assert 'Fensterkontext' in content[1]['text'] and context.notes[0] in content[1]['text']
    assert content[2]['type'] == 'image'


@pytest.mark.parametrize(('text', 'expected'), [
    ('öffne Rechner und rechne 12+23 aus', [('open', 'Rechner'), ('calc', '12+23')]),
    ('öffne Rechner dann rechne 12 plus 23 aus', [('open', 'Rechner'), ('calc', '12 + 23')]),
    ('rechne 7 mal 6 aus', [('calc', '7 * 6')]),
    ('rechne 100 geteilt durch 8', [('calc', '100 / 8')]),
    ('öffne Rechner und rechne 1,5*4 aus', [('open', 'Rechner'), ('calc', '1.5*4')]),
    ('öffne Editor und schreib Hallo Welt', [('open', 'Editor'), ('type', 'Hallo Welt')]),
    ('öffne Editor, schreibe "Hallo, und tschüss"', [('open', 'Editor'), ('type', 'Hallo, und tschüss')]),
    ('klick auf Senden und drück Enter', [('click', 'Senden'), ('key', 'enter')]),
    ('öffne Paint', [('open', 'Paint')]),
])
def test_plan_accepts_chains_of_known_steps(text, expected):
    assert quick.plan(text) == expected


@pytest.mark.parametrize('text', [
    'öffne Paint und male einen Dino', 'schreib David hallo auf whatsapp', 'öffne whatsapp und schreib david hallo',
    'wie viel ist 3+4?', 'rechne 5/0 aus', 'rechne 2**10 aus', 'rechne __import__ aus', 'schreib hallo',
    'öffne A und öffne B und öffne C und öffne D und öffne E und öffne F und öffne G', '',
])
def test_plan_rejects_unknown_parts_questions_and_unsafe_math(text):
    assert quick.plan(text) is None


def test_safe_evaluator_and_display_parsing():
    assert quick.evaluate('12+23') == 35 and quick.evaluate('-(2+3)*4') == -20
    for bad in ('2**3', 'abs(1)', 'x', '1;2'):
        with pytest.raises((ValueError, SyntaxError)):
            quick.evaluate(bad)
    assert quick.number_text(12.5) == '12,5' and quick.number_text(6.0) == '6'
    assert quick.display_value('Die Anzeige lautet 35') == '35'
    assert quick.display_value('Display is -1,234.5') == '-1,234.5'
    assert quick.display_value('Die Anzeige lautet 1\u202f234,5') == '1234,5'
    assert quick.display_value('Speicher') is None
    assert quick.calculator_buttons('1.5*4') == ['clearButton', 'num1Button', 'decimalSeparatorButton', 'num5Button',
                                                 'multiplyButton', 'num4Button', 'equalButton']


def test_chain_hands_the_opened_window_to_the_next_step(monkeypatch):
    seen = []
    monkeypatch.setattr(quick, 'resolve_app', lambda name: 'calc')
    monkeypatch.setattr(uia, '_top_windows', lambda: [])
    monkeypatch.setattr(quick.actions, 'run_steps', lambda plan, **k: (True, [], [], [], None))
    monkeypatch.setattr(quick, '_opened', lambda target, baseline: 77)
    monkeypatch.setattr(quick, 'target_window', lambda: pytest.fail('chain must use the opened window'))
    monkeypatch.setattr(quick, 'is_calculator', lambda window: window == 77)
    monkeypatch.setattr(quick, 'calculator', lambda window, expr: seen.append((window, expr)) or '35')
    steps_shown = []
    ok, answer, _ = quick.run('öffne Rechner und rechne 12+23 aus', steps_shown.append)
    assert ok and answer == 'Rechner ist offen, 12 + 23 = 35.'
    assert seen == [(77, '12+23')]
    assert [s.text for s in steps_shown] == ['öffnet Rechner', 'rechnet 12+23']


def test_chain_stops_at_the_first_failure_and_says_what_was_done(monkeypatch):
    monkeypatch.setattr(quick, 'resolve_app', lambda name: 'notepad')
    monkeypatch.setattr(uia, '_top_windows', lambda: [])
    monkeypatch.setattr(quick, '_opened', lambda target, baseline: 5)
    calls = []

    def execute(plan, **kwargs):
        calls.append(plan)
        return (not plan[0].get('type')), [], [], [], None

    monkeypatch.setattr(quick.actions, 'run_steps', execute)
    ok, answer, step = quick.run('öffne Editor und schreib Hallo und drück Enter')
    assert not ok and answer.startswith('Editor ist offen. Abgebrochen bei „tippt „Hallo““')
    assert [list(p[0]) for p in calls] == [['run'], ['type']]
