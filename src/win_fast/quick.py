import ast
import ctypes
import operator
import os
import re
import threading
import time
from ctypes import wintypes
from pathlib import Path

from . import actions, steps, uia

ALIASES = {'rechner': 'calc', 'editor': 'notepad', 'notepad': 'notepad', 'paint': 'mspaint',
           'explorer': 'explorer', 'einstellungen': 'ms-settings:', 'taskmanager': 'taskmgr'}
KEY_NAMES = {'leertaste': 'space', 'entf': 'delete', 'pfeil hoch': 'up', 'pfeil runter': 'down',
             'pfeil links': 'left', 'pfeil rechts': 'right', 'strg': 'ctrl'}
KEYS = frozenset('enter return escape esc tab space backspace delete del left right up down'.split())
TYPES = frozenset('Button MenuItem ListItem Hyperlink TabItem CheckBox RadioButton Edit ComboBox TreeItem SplitButton'.split())
FILLER = r'(?:bitte|mal|kannst du|mach|please)'
EXTRA = re.compile(r'\b(?:und|dann|and|then|oder|or|nicht|not|danach|anschliessend|wenn|falls|weil|damit|'
                   r'aber|ohne|mit|im|zum|zur|nachdem|bevor|warum|wieso|weshalb|wie|wo|was|whether|'
                   r'auch|also|zweimal|dreimal|mehrmals|twice|um|zu)\b')
EXCLUDED = re.compile(r'\b(?:uninstall\w*|deinstall\w*|help|hilfe|readme)\b')
CHAIN = re.compile(r'\s*(?:[,;]\s+|\s+(?:und dann|und danach|and then|und|dann|danach|anschließend|anschliessend|and|then)\s+)', re.I)
QUOTED = re.compile(r'[„"“»«]([^"“”»«]*)[“"”«»]')
TYPE = re.compile(r'(?:schreib|schreibe|tipp|tippe|write|type)\s+(.+)', re.I)
ENTER = re.compile(r'gib\s+(.+?)\s+ein', re.I)
CALC = re.compile(r'(?:rechne|berechne|calculate|compute)\s+(.+?)(?:\s+aus)?', re.I)
WORDS = ((r'geteilt\s+durch', '/'), (r'durch', '/'), (r'plus', '+'), (r'minus', '-'), (r'mal', '*'), (r'times', '*'))
TEXT_APPS = ('notepad', 'editor', 'winword', 'word', 'wordpad', 'write')
CALC_BUTTONS = {'+': 'plusButton', '-': 'minusButton', '*': 'multiplyButton', '/': 'divideButton',
                '.': 'decimalSeparatorButton', '(': 'openParenthesisButton', ')': 'closeParenthesisButton'}
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_index = None
_index_lock = threading.Lock()


def normal(text):
    text = text.casefold().translate(str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue'}))
    return ' '.join(re.sub(r'[^\w]+', ' ', text).split())


def key_name(text):
    tokens = [KEY_NAMES.get(t.strip().casefold(), t.strip().casefold()) for t in text.split('+')]
    key = tokens[-1]
    if not (key in KEYS or re.fullmatch(r'f(?:[1-9]|1[0-2])', key) or
            len(tokens) > 1 and (re.fullmatch(r'[a-z0-9.-]', key) or key == '' and text.endswith('++'))):
        return None
    if any(t not in ('ctrl', 'control', 'alt', 'shift', 'win') for t in tokens[:-1] if t):
        return None
    combo = '+'.join(tokens)
    try:
        actions.parse_key(combo)
    except uia.UIError:
        return None
    return combo


def expression(text):
    expr = ' ' + text.casefold().replace('×', '*').replace('÷', '/').replace(':', '/') + ' '
    for word, sign in WORDS:
        expr = re.sub(rf'\s{word}\s', f' {sign} ', expr)
    expr = re.sub(r'(?<=\d)\s*x\s*(?=\d)', '*', expr)
    expr = re.sub(r'(?<=\d),(?=\d)', '.', expr)
    expr = ' '.join(expr.split())
    if not expr or not re.fullmatch(r'[\d.+\-*/() ]+', expr) or not re.search(r'\d', expr):
        return None
    try:
        evaluate(expr)
    except (ValueError, SyntaxError, ZeroDivisionError, TypeError):
        return None
    return expr


def evaluate(expr):
    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = walk(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            return OPS[type(node.op)](walk(node.left), walk(node.right))
        raise ValueError('unsupported expression')
    if len(expr) > 80:
        raise ValueError('expression too long')
    return walk(ast.parse(expr, mode='eval'))


def number_text(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, float):
        value = round(value, 10)
    return str(value).replace('.', ',')


def special(text):
    text = ' '.join(text.split())
    match = CALC.fullmatch(text)
    if match and (expr := expression(match[1])):
        return 'calc', expr
    match = ENTER.fullmatch(text) or TYPE.fullmatch(text)
    if match:
        value = match[1].strip()
        quoted = QUOTED.fullmatch(value)
        value = quoted[1] if quoted else value
        return ('type', value) if value else None
    return None


def plan(text):
    if not isinstance(text, str) or not text.strip() or '\n' in text or '?' in text:
        return None
    holders = {}

    def hold(match):
        key = f'\x00{len(holders)}\x00'
        holders[key] = match[0]
        return key

    protected = QUOTED.sub(hold, text.strip())
    parts = [part for part in CHAIN.split(protected) if part.strip()]
    if not parts or len(parts) > 6:
        return None
    commands = []
    for part in parts:
        for key, value in holders.items():
            part = part.replace(key, value)
        part = re.sub(rf'^(?:{FILLER}\s+)+', '', part.strip(), flags=re.I)
        command = special(part.rstrip('.!')) or parse(part)
        if command is None:
            return None
        commands.append(command)
    for i, (kind, _) in enumerate(commands):
        if kind != 'type':
            continue
        before = commands[i - 1] if i else None
        if before is None or before[0] == 'type':
            return None
        if before[0] == 'open' and normal(before[1]) not in TEXT_APPS:
            return None
    return commands


def parse(text):
    if not isinstance(text, str) or re.search(r'[?？,;\n\r.!]', text):
        return None
    text = ' '.join(text.split())
    text = re.sub(rf'^(?:{FILLER}\s+)+', '', text, flags=re.I)
    text = re.sub(rf'(?:\s+{FILLER})+$', '', text, flags=re.I)
    if EXTRA.search(normal(text)):
        return None
    match = re.fullmatch(r'(öffne|oeffne|starte|open|start|klick|klicke|drück|drücke|press|click)\s+(.+)', text, re.I)
    if match:
        verb, name = match.groups()
        name = re.sub(r'^(?:(?:bitte|mal|please)\s+)+', '', name, flags=re.I)
        if verb.casefold() in ('öffne', 'oeffne', 'starte', 'open', 'start'):
            return ('open', name) if re.fullmatch(r'[\w -]+', name) else None
        if verb.casefold() in ('drück', 'drücke', 'press') and (key := key_name(name)):
            return 'key', key
        if verb.casefold() == 'press':
            return None
        name = re.sub(r'^auf\s+', '', name, flags=re.I)
        if key_name(name) or not re.fullmatch(r'[\w -]+', name):
            return None
        return 'click', name
    match = re.fullmatch(r'scrolle?\s+(?:nach\s+)?(runter|unten|hoch|oben)', text, re.I)
    if match:
        return 'scroll', 'down' if match[1].casefold() in ('runter', 'unten') else 'up'
    return None


def _shortcuts():
    global _index
    with _index_lock:
        if _index is None:
            found = []
            for variable in ('APPDATA', 'PROGRAMDATA'):
                base = os.environ.get(variable)
                if not base:
                    continue
                root = Path(base) / 'Microsoft/Windows/Start Menu/Programs'
                for path in root.rglob('*'):
                    if path.suffix.casefold() in ('.lnk', '.url') and not EXCLUDED.search(normal(path.stem)):
                        found.append((normal(path.stem), str(path)))
            _index = tuple(found)
        return _index


def warm():
    threading.Thread(target=_shortcuts, daemon=True, name='win-fast-quick-index').start()


def resolve_app(name):
    query = normal(name)
    if not query:
        return None
    if query in ALIASES:
        return ALIASES[query]
    shortcuts = _shortcuts()
    exact = [path for title, path in shortcuts if title == query]
    hits = exact or [path for title, path in shortcuts if title.startswith(query) or f' {query} ' in f' {title} ']
    return hits[0] if len(hits) == 1 else None


def _windows():
    u32 = ctypes.windll.user32
    found = []
    for handle, title, _, _, _ in uia._top_windows():
        if not title or u32.IsIconic(wintypes.HWND(handle)) or uia.own_overlay(handle) or uia.cloaked(handle):
            continue
        cls = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(wintypes.HWND(handle), cls, len(cls))
        if cls.value not in ('Progman', 'WorkerW', 'Shell_TrayWnd'):
            found.append((handle, title))
    return found


def target_window():
    windows = _windows()
    return windows[0][0] if windows else None


def resolve_element(window, name):
    query = normal(name)
    if not query:
        return None
    start = time.perf_counter()
    try:
        _, records = uia.scan(uia.resolve_window(str(window)), False, deep=True, budget=0.3, strict=True)
    except uia.UIError:
        return None
    if time.perf_counter() - start >= 0.4:
        return None
    pool = [r for r in records if r.kind in TYPES and r.interactive]
    exact = [r for r in pool if normal(r.name) == query]
    hits = exact or [r for r in pool if normal(r.name).startswith(query)]
    return hits[0] if len(hits) == 1 and hits[0].enabled else None


def describe(command):
    if isinstance(command, list):
        command = command[0]
    kind, name = command
    if kind == 'calc':
        return steps.Step('type', f'rechnet {name}')
    if kind == 'type':
        return steps.Step('type', f'tippt „{steps.short(name, 40)}“')
    if kind == 'open':
        return steps.Step('run', f'öffnet {name}')
    if kind == 'click':
        return steps.Step('click', f'klickt „{name}“')
    if kind == 'key':
        return steps.Step('key', f'Taste {name}')
    return steps.Step('click', 'scrollt nach unten' if name == 'down' else 'scrollt nach oben')


def _opened(target, baseline):
    names = {normal(Path(target).stem), normal(steps.app_name(target))}
    if target == 'calc':
        names.update(('calculator', 'calculatorapp'))
    if target == 'ms-settings:':
        names.update(('settings', 'systemsettings'))
    for handle, title in _windows():
        if handle in baseline:
            continue
        exe = normal(Path(uia.process_exe(uia.window_pid(handle))).stem)
        title = normal(title)
        if any(n and (f' {n} ' in f' {title} ' or exe == n) for n in names):
            return handle
    return None


def is_calculator(window):
    buf = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetWindowTextW(wintypes.HWND(int(window)), buf, 256)
    return normal(buf.value) in ('rechner', 'calculator')


def display_value(name):
    text = str(name or '')
    match = re.search(r'(?:lautet|is)\s+(.+)$', text, re.I)
    value = (match[1] if match else text).replace(' ', '').replace('\xa0', '').replace(' ', '')
    return value if re.fullmatch(r'-?[\d.,]+', value) else None


def calculator_buttons(expr):
    return ['clearButton'] + [CALC_BUTTONS.get(ch) or f'num{ch}Button' for ch in expr.replace(' ', '')] + ['equalButton']


def calculator(window, expr):
    root = uia.auto().ControlFromHandle(int(window))
    if actions.foreground_root() == int(window):
        keys = expr.replace(' ', '').replace('.', ',')
        actions.KEY_TARGET[0] = int(window)
        ok, *_ = actions.run_steps([{'key': 'escape'}, {'type': keys}, {'key': 'enter'}])
    else:
        ok = False
    if not ok:
        for aid in calculator_buttons(expr):
            button = root.ButtonControl(AutomationId=aid)
            if not button.Exists(1.5, 0.05):
                return None
            actions.ghost(button, pulse=False)
            button.GetInvokePattern().Invoke()
    for _ in range(20):
        try:
            value = display_value(root.TextControl(AutomationId='CalculatorResults').Name)
        except Exception:
            value = None
        if value is not None:
            return value
        time.sleep(0.05)
    return None


def _do(command, window):
    kind, name = command
    if kind == 'open':
        target = resolve_app(name)
        if target is None:
            return False, f'„{name}“ ist nicht eindeutig.', None
        baseline = {w[0] for w in uia._top_windows()}
        ok, lines, *_ = actions.run_steps([{'run': target}])
        if ok:
            deadline = time.monotonic() + 6
            while True:
                handle = _opened(target, baseline)
                if handle:
                    return True, f'{steps.app_name(target)} ist offen.', handle
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
        return False, f'{steps.app_name(target)} hat sich nicht geöffnet.', None
    if window is True:
        window = None
    if kind == 'calc':
        shown = ' '.join(re.sub(r'([+\-*/])', r' \1 ', name).split()).replace('.', ',')
        target = window or target_window()
        if target is not None and is_calculator(target):
            value = calculator(target, name)
            if value is None:
                return False, 'Der Rechner hat kein Ergebnis gezeigt.', target
            return True, f'{shown} = {value}.', target
        try:
            return True, f'{shown} = {number_text(evaluate(name))}.', window
        except ZeroDivisionError:
            return False, 'Durch null kann man nicht teilen.', window
    window = window or target_window()
    if window is None:
        return False, 'Kein passendes Fenster gefunden.', None
    if kind == 'click':
        record = resolve_element(window, name)
        if record is None:
            return False, f'„{name}“ ist nicht eindeutig.', window
        ok, lines, *_ = actions.run_steps([{'click': record.id}], window=str(window))
        if ok and any(line.startswith('ok 1 click via ') for line in lines):
            return True, f'Ich habe auf „{steps.short(record.name, 80)}“ geklickt.', window
    elif kind == 'type':
        ok, lines, *_ = actions.run_steps([{'type': name}], window=str(window))
        if ok:
            return True, f'Ich habe „{steps.short(name, 60)}“ getippt.', window
    elif kind == 'key':
        ok, lines, *_ = actions.run_steps([{'key': name}], window=str(window))
        if ok:
            return True, f'Ich habe {name} gedrückt.', window
    else:
        _, records = uia.scan(uia.resolve_window(str(window)), False)
        record = next((r for r in records if r.kind == 'Window'), None)
        if record is None:
            return False, 'Kein passendes Fenster gefunden.', window
        ok, lines, *_ = actions.run_steps([{'scroll': record.id, 'by': name}], window=str(window))
        if ok:
            return True, 'Ich habe nach unten gescrollt.' if name == 'down' else 'Ich habe nach oben gescrollt.', window
    return False, 'Die Aktion hat nicht geklappt.', window


def run(text, on_step=None):
    commands = plan(text)
    if commands is None:
        return None
    done, window, step = [], None, describe(commands[0])
    for command in commands:
        step = describe(command)
        if on_step:
            on_step(step)
        try:
            ok, answer, window = _do(command, window)
        except Exception:
            ok, answer = False, 'Die Aktion konnte nicht sicher ausgeführt werden.'
        if not ok:
            if len(commands) > 1:
                answer = ' '.join(done + [f'Abgebrochen bei „{step.text}“: {answer}'])
            return False, answer, step
        done.append(answer)
    if len(done) == 2 and commands[0][0] == 'open':
        done = [done[0].rstrip('.') + ',', done[1][0].lower() + done[1][1:] if done[1][:3] == 'Ich' else done[1]]
    return True, ' '.join(done), step
