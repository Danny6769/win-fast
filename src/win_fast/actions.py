import ctypes
import math
import os
import time
from ctypes import wintypes

from . import cursor, uia
from .uia import UIError

KEYS = {'ctrl': 0x11, 'control': 0x11, 'alt': 0x12, 'shift': 0x10, 'win': 0x5B,
        'enter': 0x0D, 'return': 0x0D, 'tab': 0x09, 'esc': 0x1B, 'escape': 0x1B,
        'left': 0x25, 'up': 0x26, 'right': 0x27, 'down': 0x28, 'space': 0x20,
        'backspace': 0x08, 'delete': 0x2E, 'del': 0x2E, 'insert': 0x2D,
        'home': 0x24, 'end': 0x23, 'pageup': 0x21, 'pagedown': 0x22, 'apps': 0x5D,
        **{f'f{i}': 0x6F + i for i in range(1, 13)}}
PROGRESS = None
SMART_SLEEP = os.environ.get('WIN_FAST_SMART_SLEEP', '1') != '0'
QUIET = 0.9
MODIFIERS = frozenset({0x11, 0x12, 0x10, 0x5B})
CLICKS = frozenset({'click', 'dclick', 'rclick'})
OPS = frozenset(CLICKS | {'type', 'key', 'invoke', 'expand', 'wait_for', 'sleep', 'focus', 'run'})


def parse_key(combo):
    if not isinstance(combo, str) or not combo.strip():
        raise UIError('key must be a combo such as ctrl+s')
    keys = []
    for tok in (t.strip().lower() for t in combo.split('+')):
        k = KEYS.get(tok)
        if k is None and len(tok) == 1 and tok.isascii() and (tok.isalnum() or tok in ',.-'):
            k = ord(tok.upper()) if tok.isalnum() else {',': 0xBC, '.': 0xBE, '-': 0xBD}[tok]
        if k is None:
            raise UIError(f'unknown key "{uia.clean(tok, 30)}"')
        keys.append(k)
    if len(set(keys)) != len(keys) or any(k not in MODIFIERS for k in keys[:-1]):
        raise UIError('use modifiers followed by one key, e.g. ctrl+shift+s')
    return keys


def check_target(t, allow_point=True, allow_id=True):
    if allow_id and isinstance(t, int) and not isinstance(t, bool) and t > 0:
        return
    if allow_point and isinstance(t, list) and len(t) == 2 and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in t):
        return
    alts = uia.as_alternatives(t)
    if alts:
        for sel in alts:
            uia.validate_selector(sel)
        return
    kinds = ['selector']
    if allow_id:
        kinds.insert(0, 'element id')
    if allow_point:
        kinds.append('[x,y]')
    raise UIError('target must be ' + ' or '.join(kinds))


def validate_step(step, allow_id=True):
    if not isinstance(step, dict):
        raise UIError('step must be an object')
    ops = OPS.intersection(step)
    if len(ops) != 1:
        raise UIError('step needs exactly one of ' + ', '.join(sorted(OPS)))
    op = next(iter(ops))
    allowed = {op, 'optional'} | ({'into', 'clear'} if op == 'type' else {'args'} if op == 'run'
                                  else {'stay'} if op in CLICKS else set())
    extra = set(step) - allowed
    if extra:
        raise UIError('unexpected step fields: ' + ', '.join(sorted(extra)))
    v = step[op]
    if op in CLICKS:
        check_target(v, True, allow_id)
        if not isinstance(step.get('stay', False), bool):
            raise UIError('stay must be true/false')
    elif op in ('invoke', 'expand'):
        check_target(v, False, allow_id)
    elif op == 'type':
        if not isinstance(v, str) or not isinstance(step.get('clear', False), bool):
            raise UIError('type needs text; clear must be true/false')
        if 'into' in step:
            check_target(step['into'], False, allow_id)
    elif op == 'key':
        parse_key(v)
    elif op == 'sleep':
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 3:
            raise UIError('sleep must be 0..3 seconds')
    elif op in ('focus', 'run'):
        if not isinstance(v, str) or not v.strip():
            raise UIError(f'{op} needs non-empty text')
    elif op == 'wait_for':
        for w in (v if isinstance(v, list) and v else [v]):
            if not isinstance(w, dict) or set(w) - {'name', 'type', 'timeout', 'window'}:
                raise UIError('wait_for accepts {name, type, timeout, window} or a list of them')
            if not (w.get('name') or w.get('type')):
                raise UIError('wait_for needs name and/or type')
    if not isinstance(step.get('optional', False), bool):
        raise UIError('optional must be true/false')
    return op


def wait_selectors(v):
    items = v if isinstance(v, list) else [v]
    sels = [{k: w[k] for k in ('name', 'type', 'window') if w.get(k)} for w in items]
    timeout = max((w.get('timeout', 5) for w in items), default=5)
    return sels, timeout


def step_selectors(step, op):
    if op == 'wait_for':
        return wait_selectors(step[op])[0]
    out = []
    for key in (op, 'into'):
        alts = uia.as_alternatives(step.get(key))
        if alts:
            out += alts
    return out


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD), ('dwFlags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG), ('mouseData', wintypes.DWORD),
                ('dwFlags', wintypes.DWORD), ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


class _U(ctypes.Union):
    _fields_ = [('ki', KEYBDINPUT), ('mi', MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [('type', wintypes.DWORD), ('u', _U)]


def _send(inputs):
    if not inputs:
        return
    arr = (INPUT * len(inputs))(*inputs)
    sent = ctypes.windll.user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise UIError('Windows blocked input; the target app may run as administrator')


def _key(vk=0, scan=0, flags=0):
    i = INPUT(type=1)
    i.u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return i


def press(combo):
    keys = parse_key(combo)
    ext = {0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x5B, 0x5D}
    down = [_key(k, 0, 1 if k in ext else 0) for k in keys]
    up = [_key(k, 0, (1 if k in ext else 0) | 2) for k in reversed(keys)]
    _send(down + up)


def type_text(text):
    inputs = []
    for ch in text.replace('\r\n', '\n'):
        if ch in '\n\t':
            vk = 0x0D if ch == '\n' else 0x09
            inputs += [_key(vk), _key(vk, 0, 2)]
            continue
        if ch == '\r':
            continue
        data = ch.encode('utf-16-le', 'surrogatepass')
        for o in range(0, len(data), 2):
            unit = int.from_bytes(data[o:o + 2], 'little')
            inputs += [_key(0, unit, 4), _key(0, unit, 4 | 2)]
    for o in range(0, len(inputs), 400):
        _send(inputs[o:o + 400])


def pointer():
    pt = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def set_pointer(pos):
    ctypes.windll.user32.SetCursorPos(int(pos[0]), int(pos[1]))


def ghost(control, pulse=True):
    try:
        r = control.BoundingRectangle
        if r.right > r.left and r.bottom > r.top:
            cursor.glide((r.left + r.right) // 2, (r.top + r.bottom) // 2, wait=False)
            if pulse:
                cursor.pulse()
    except Exception:
        pass


def click(target, op='click', stay=False):
    a = uia.auto()
    x, y = uia.point_for(target)
    home = pointer() if cursor.ENABLED and not stay else None
    cursor.glide(x, y)
    if op == 'rclick':
        a.RightClick(x, y, waitTime=0)
    else:
        a.Click(x, y, waitTime=0)
        if op == 'dclick':
            time.sleep(0.04)
            a.Click(x, y, waitTime=0)
    cursor.pulse()
    if home is not None:
        time.sleep(cursor.DWELL)
        set_pointer(home)


def invoke(target):
    a = uia.auto()
    c, _ = uia.control_for(target)
    for name, method in (('Invoke', 'Invoke'), ('Toggle', 'Toggle'),
                         ('SelectionItem', 'Select'), ('ExpandCollapse', 'Expand')):
        try:
            p = c.GetPattern(getattr(a.PatternId, name + 'Pattern'))
        except Exception:
            p = None
        if p:
            if name == 'ExpandCollapse' and p.ExpandCollapseState == 1:
                method = 'Collapse'
            ghost(c)
            try:
                getattr(p, method)()
            except Exception as exc:
                if getattr(exc, 'hresult', None) == -2147220991 or '-2147220991' in str(exc):
                    return f'{name}.{method} (target closed itself)'
                raise
            return f'{name}.{method}'
    click(target)
    return 'click'


def expand(target):
    a = uia.auto()
    c, _ = uia.control_for(target)
    try:
        p = c.GetPattern(a.PatternId.ExpandCollapsePattern)
    except Exception:
        p = None
    if not p:
        raise UIError('element cannot expand; use click or invoke instead')
    ghost(c)
    p.Expand()
    return 'ExpandCollapse.Expand'


def window_signature():
    try:
        from PIL import ImageGrab
        u32 = ctypes.windll.user32
        h = u32.GetForegroundWindow()
        r = wintypes.RECT()
        if not h or not u32.GetWindowRect(h, ctypes.byref(r)) or r.right - r.left < 8 or r.bottom - r.top < 8:
            return None
        img = ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True)
        return img.convert('L').resize((64, 40)).tobytes()
    except Exception:
        return None


def differs(a, b):
    return a is None or b is None or len(a) != len(b) or any(abs(x - y) > 8 for x, y in zip(a, b))


def settle(seconds, signature=window_signature, clock=time.monotonic, pause=time.sleep):
    if not SMART_SLEEP or seconds <= 1.0:
        pause(seconds)
        return seconds, False
    start = clock()
    last = signature()
    stable = start
    while True:
        pause(0.15)
        now = clock()
        if now - start >= seconds:
            return seconds, False
        cur = signature()
        if differs(cur, last):
            stable, last = now, cur
        elif now - stable >= QUIET and now - start >= 1.0:
            return now - start, True


def _quote(s):
    return '"' + s.replace('"', '') + '"'


def launch(target, args=''):
    uia.mark_new()
    cmd = f'cmd.exe /c start "" {_quote(target)}' + (f' {args}' if args else '')
    try:
        import comtypes.client
        wmi = comtypes.client.CoGetObject('winmgmts:{impersonationLevel=impersonate}!\\\\.\\root\\cimv2')
        startup = wmi.Get('Win32_ProcessStartup').SpawnInstance_()
        startup.Properties_.Item('ShowWindow').Value = 0
        cls = wmi.Get('Win32_Process')
        params = cls.Methods_.Item('Create').InParameters.SpawnInstance_()
        params.Properties_.Item('CommandLine').Value = cmd
        params.Properties_.Item('ProcessStartupInformation').Value = startup
        out = cls.ExecMethod_('Create', params)
        rc = out.Properties_.Item('ReturnValue').Value
        if rc == 0:
            return 'detached'
    except Exception:
        pass
    os.startfile(target, arguments=args) if args else os.startfile(target)
    return 'child process; may close when the MCP session ends'


def run_step(step, op):
    v = step[op]
    if op in ('type', 'key'):
        from . import guard
        guard.check(None)
    if op in CLICKS:
        click(v, op, step.get('stay', False))
        return op
    if op == 'invoke':
        return 'invoke ' + invoke(v)
    if op == 'expand':
        return 'expand ' + expand(v)
    if op == 'key':
        press(v)
        return 'key ' + v
    if op == 'type':
        if 'into' in step:
            c, _ = uia.control_for(step['into'])
            ghost(c, pulse=False)
            c.SetFocus()
        if step.get('clear'):
            press('ctrl+a')
            press('delete')
        type_text(v)
        return f'type {len(v)} chars'
    if op == 'sleep':
        took, early = settle(v)
        return f'sleep {v:g}s' + (f' (screen settled after {took:.1f}s)' if early else '')
    if op == 'focus':
        return 'focus ' + uia.focus_window(v)
    if op == 'run':
        args = step.get('args', '')
        if not isinstance(args, str):
            raise UIError('run args must be text')
        how = launch(v, args)
        return f'run {uia.clean(v, 60)} ({how})'
    if op == 'wait_for':
        sels, timeout = wait_selectors(v)
        for sel in sels:
            sel.setdefault('window', 'focused')
        r = uia.wait_any(sels, timeout)
        if r.startswith('timeout'):
            raise UIError(f'{r} waiting for ' + ' OR '.join(uia.describe(x) for x in sels))
        return 'found ' + r
    raise UIError(f'unknown op {op}')


def to_selectors(step, op):
    s = dict(step)
    warn = None
    for key in ((op, 'into') if op == 'type' else (op,)):
        t = s.get(key)
        if isinstance(t, int) and not isinstance(t, bool):
            s[key] = uia.registry.selector(t)
        elif uia.is_point(t):
            warn = 'uses screen coordinates; may break if the window moves'
    return s, warn


def _guard_events():
    from . import guard
    return guard.drain()


def run_steps(steps, window='focused', record=False, allow_id=True, start_no=1):
    if not isinstance(steps, list) or not steps:
        raise UIError('steps must be a non-empty list')
    if len(steps) > 200:
        raise UIError('at most 200 steps per call')
    lines, recorded, warnings, ok = [], [], [], True
    fail = None
    if window != 'focused':
        lines.append('ok 0 focus ' + uia.focus_window(window))
        if record:
            recorded.append({'focus': window})
    fail_pos = None
    for n, step in enumerate(steps, start_no):
        conv = None
        try:
            op = validate_step(step, allow_id)
            if PROGRESS:
                try:
                    PROGRESS(n, start_no + len(steps) - 1, op)
                except Exception:
                    pass
            conv, warn = to_selectors(step, op) if record else (None, None)
            t0 = time.perf_counter()
            res = run_step(step, op)
            ms = (time.perf_counter() - t0) * 1000
            lines += _guard_events()
            lines.append(f'ok {n} {res}' + (f' ({ms:.0f} ms)' if ms >= 400 else ''))
            if record:
                recorded.append(conv)
                if warn:
                    warnings.append(f'step {n} {warn}')
        except Exception as exc:
            lines += _guard_events()
            msg = str(exc) if isinstance(exc, UIError) else f'{type(exc).__name__}: {exc}'
            if isinstance(step, dict) and step.get('optional') is True:
                lines.append(f'skip {n} (optional): {uia.clean(msg, 160)}')
                if record and conv is not None:
                    recorded.append(conv)
                continue
            lines.append(f'step {n} failed: {uia.clean(msg, 200)}')
            ok = False
            fail = step
            fail_pos = n - start_no
            break
    if fail is not None:
        try:
            op = validate_step(fail, allow_id)
            sels = step_selectors(fail, op)
            lines += uia.diagnose(sels or [{'window': window}])
        except Exception as exc:
            lines.append(f'hint: diagnosis failed: {uia.clean(str(exc), 120)}')
    return ok, lines, recorded, warnings, fail_pos
