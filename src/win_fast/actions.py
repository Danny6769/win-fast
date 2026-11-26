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
        'menu': 0x5D, 'pgup': 0x21, 'pgdn': 0x22,
        'plus': 0x6B, 'add': 0x6B, 'numplus': 0x6B,
        'minus': 0x6D, 'subtract': 0x6D, 'numminus': 0x6D,
        'multiply': 0x6A, 'divide': 0x6F, 'decimal': 0x6E,
        'printscreen': 0x2C, 'prtsc': 0x2C, 'pause': 0x13, 'capslock': 0x14,
        'numlock': 0x90, 'scrolllock': 0x91, 'volumeup': 0xAF, 'volumedown': 0xAE,
        'volumemute': 0xAD, 'playpause': 0xB3, 'nexttrack': 0xB0, 'prevtrack': 0xB1,
        'browserback': 0xA6, 'browserforward': 0xA7,
        **{f'num{i}': 0x60 + i for i in range(10)},
        **{f'f{i}': 0x6F + i for i in range(1, 25)}}
ZOOM = {'zoomin': (0x11, 0x6B), 'zoomout': (0x11, 0x6D), 'zoomreset': (0x11, 0x30)}
PROGRESS = None
SMART_SLEEP = os.environ.get('WIN_FAST_SMART_SLEEP', '1') != '0'
QUIET = 0.9
MODIFIERS = frozenset({0x11, 0x12, 0x10, 0x5B})
CLICKS = frozenset({'click', 'dclick', 'rclick'})
PATH_BURST = 3
PATH_MAX = 6000
OPS = frozenset(CLICKS | {'drag', 'path', 'type', 'set', 'scroll', 'key', 'invoke', 'expand', 'wait_for', 'sleep', 'focus', 'run'})


def parse_key(combo):
    if not isinstance(combo, str) or not combo.strip():
        raise UIError('key must be a combo such as ctrl+s')
    combo = combo.strip()
    tokens = combo.split('+')
    if combo == '+' or combo.endswith('++'):
        tokens = combo[:-1].split('+')
        tokens[-1] = '+'
    keys = []
    for tok in (t.strip() for t in tokens):
        mods = ()
        k = KEYS.get(tok.lower())
        if tok.lower() in ZOOM:
            *mods, k = ZOOM[tok.lower()]
        if k is None and len(tok) == 1 and tok.isascii() and (tok.isalnum() or tok in ',.-'):
            k = ord(tok.upper()) if tok.isalnum() else {',': 0xBC, '.': 0xBE, '-': 0xBD}[tok]
        if k is None and len(tok) == 1 and tok.isprintable():
            scan = ctypes.windll.user32.VkKeyScanW
            scan.argtypes = [wintypes.WCHAR]
            scan.restype = ctypes.c_short
            value = scan(tok)
            if value != -1 and value & 0xFFFF != 0xFFFF:
                k = value & 0xFF
                mods = [vk for bit, vk in ((1, 0x10), (2, 0x11), (4, 0x12)) if (value >> 8) & bit]
        if k is None:
            names = ','.join(sorted(KEYS.keys() | ZOOM.keys()))
            raise UIError(f'unknown key "{uia.clean(tok, 30)}"; valid names: {names}; any single printable character works')
        keys.extend(m for m in mods if m not in keys)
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
                                  else {'into'} if op == 'set' else {'by', 'amount'} if op == 'scroll'
                                  else {'stay'} if op in CLICKS else {'to', 'stay'} if op == 'drag'
                                  else {'step', 'smooth', 'closed', 'stay'} if op == 'path' else set())
    extra = set(step) - allowed
    if extra:
        raise UIError('unexpected step fields: ' + ', '.join(sorted(extra)))
    v = step[op]
    if op in CLICKS:
        check_target(v, True, allow_id)
        if not isinstance(step.get('stay', False), bool):
            raise UIError('stay must be true/false')
    elif op == 'path':
        if not isinstance(v, list) or not 2 <= len(v) <= 2000 or not all(uia.is_point(p) for p in v):
            raise UIError('path needs a list of 2 to 2000 [x,y] screen points')
        s = step.get('step', 6)
        if isinstance(s, bool) or not isinstance(s, (int, float)) or not 1 <= s <= 100:
            raise UIError('path step must be 1..100 pixels')
        if not all(isinstance(step.get(k, False), bool) for k in ('smooth', 'closed', 'stay')):
            raise UIError('smooth, closed and stay must be true/false')
    elif op == 'drag':
        if 'to' not in step:
            raise UIError('drag needs "to": the target where the mouse button is released')
        check_target(v, True, allow_id)
        check_target(step['to'], True, allow_id)
        if not isinstance(step.get('stay', False), bool):
            raise UIError('stay must be true/false')
    elif op in ('invoke', 'expand'):
        check_target(v, False, allow_id)
    elif op == 'set':
        if not isinstance(v, (str, bool, int, float)):
            raise UIError('set needs text, true/false or a number')
        if 'into' not in step:
            raise UIError('set needs "into"')
        check_target(step['into'], False, allow_id)
    elif op == 'scroll':
        by = step.get('by', 'down')
        if by not in ('up', 'down', 'left', 'right', 'top', 'bottom', 'view'):
            raise UIError('scroll by must be up, down, left, right, top, bottom or view')
        check_target(v, by != 'view', allow_id)
        amount = step.get('amount', 1)
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not 1 <= amount <= 20:
            raise UIError('scroll amount must be 1..20 pages')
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
    for key in (op, 'into', 'to'):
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


def mouse_move(x, y):
    u32 = ctypes.windll.user32
    vx, vy = u32.GetSystemMetrics(76), u32.GetSystemMetrics(77)
    vw, vh = max(2, u32.GetSystemMetrics(78)), max(2, u32.GetSystemMetrics(79))
    i = INPUT(type=0)
    i.u.mi = MOUSEINPUT(round((x - vx) * 65535 / (vw - 1)), round((y - vy) * 65535 / (vh - 1)), 0, 0x8001 | 0x4000, 0, 0)
    _send([i])


def mouse_button(down):
    i = INPUT(type=0)
    i.u.mi = MOUSEINPUT(0, 0, 0, 0x0002 if down else 0x0004, 0, 0)
    _send([i])


def drag_path(start, end, step=24):
    dist = math.hypot(end[0] - start[0], end[1] - start[1])
    n = max(6, min(60, round(dist / step)))
    return [(start[0] + (end[0] - start[0]) * i / n, start[1] + (end[1] - start[1]) * i / n) for i in range(1, n + 1)]


def smooth_path(points, closed=False):
    n = len(points)
    if n < 3:
        return list(points)

    def at(i):
        return points[i % n] if closed else points[max(0, min(n - 1, i))]

    out = [tuple(points[0])]
    for i in range(n if closed else n - 1):
        p0, p1, p2, p3 = at(i - 1), at(i), at(i + 1), at(i + 2)
        parts = max(4, round(math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / 4))
        for j in range(1, parts + 1):
            t = j / parts
            out.append(tuple(0.5 * (2 * p1[k] + (p2[k] - p0[k]) * t + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t * t
                                    + (3 * p1[k] - p0[k] - 3 * p2[k] + p3[k]) * t ** 3) for k in (0, 1)))
    return out


def densify(points, step):
    out = [tuple(points[0])]
    for a, b in zip(points, points[1:]):
        parts = max(1, math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / step))
        out += [(a[0] + (b[0] - a[0]) * i / parts, a[1] + (b[1] - a[1]) * i / parts) for i in range(1, parts + 1)]
    return out


def plan_path(points, step=6, smooth=False, closed=False):
    pts = [tuple(p) for p in points]
    if smooth:
        pts = smooth_path(pts, closed)
    elif closed:
        pts.append(pts[0])
    length = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
    return densify(pts, max(step, length / PATH_MAX))


def mover():
    u32 = ctypes.windll.user32
    vx, vy = u32.GetSystemMetrics(76), u32.GetSystemMetrics(77)
    kx, ky = 65535 / (max(2, u32.GetSystemMetrics(78)) - 1), 65535 / (max(2, u32.GetSystemMetrics(79)) - 1)
    i = INPUT(type=0)
    size = ctypes.sizeof(INPUT)
    send = u32.SendInput

    def move(x, y):
        i.u.mi = MOUSEINPUT(round((x - vx) * kx), round((y - vy) * ky), 0, 0x8001 | 0x4000, 0, 0)
        if send(1, ctypes.byref(i), size) != 1:
            raise UIError('Windows blocked input; the target app may run as administrator')

    return move


def trace(points, step=6, smooth=False, closed=False, stay=False):
    pts = plan_path(points, step, smooth, closed)
    home = pointer() if cursor.ENABLED and not stay else None
    cursor.glide(pts[0][0], pts[0][1])
    move = mover()
    move(*pts[0])
    time.sleep(0.03)
    mouse_button(True)
    released = False
    try:
        time.sleep(0.04)
        cursor.follow(pts, len(pts) / PATH_BURST * 0.0016)
        for n, (x, y) in enumerate(pts[1:], 1):
            move(x, y)
            if n % PATH_BURST == 0:
                time.sleep(0.001)
        time.sleep(0.04)
        mouse_button(False)
        released = True
    finally:
        if not released:
            mouse_button(False)
    cursor.pulse()
    if home is not None:
        time.sleep(cursor.DWELL)
        set_pointer(home)
    return f'path {len(points)} points, {len(pts)} moves'


def drag(source, target, stay=False):
    x0, y0 = uia.point_for(source)
    x1, y1 = uia.point_for(target)
    home = pointer() if cursor.ENABLED and not stay else None
    cursor.glide(x0, y0)
    mouse_move(x0, y0)
    time.sleep(0.03)
    mouse_button(True)
    released = False
    try:
        time.sleep(0.09)
        path = drag_path((x0, y0), (x1, y1))
        pause = max(0.008, min(0.02, 0.45 / len(path)))
        cursor.glide(x1, y1, wait=False, duration=pause * len(path))
        for x, y in path:
            mouse_move(x, y)
            time.sleep(pause)
        mouse_move(x1, y1)
        time.sleep(0.12)
        mouse_button(False)
        released = True
    finally:
        if not released:
            mouse_button(False)
    cursor.pulse()
    if home is not None:
        time.sleep(cursor.DWELL)
        set_pointer(home)
    return f'drag {x0},{y0} -> {x1},{y1}'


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


def _pattern(control, name):
    try:
        return control.GetPattern(getattr(uia.auto().PatternId, name + 'Pattern'))
    except Exception:
        return None


def keep_foreground(fn):
    u32 = ctypes.windll.user32
    before = u32.GetForegroundWindow()
    res = fn()
    if not before or u32.GetForegroundWindow() == before:
        return res
    for attempt in range(6):
        if attempt < 3:
            u32.SetForegroundWindow(wintypes.HWND(before))
        else:
            hand_back(before)
        time.sleep(0.02)
        if u32.GetForegroundWindow() == before:
            return res + ' (focus returned)'
    return res + ' (took focus)'


def hand_back(handle):
    u32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    u32.IsHungAppWindow.argtypes = [wintypes.HWND]
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    now = u32.GetForegroundWindow()
    if not now or u32.IsHungAppWindow(now) or u32.IsHungAppWindow(handle):
        return
    mine = k32.GetCurrentThreadId()
    other = u32.GetWindowThreadProcessId(now, None)
    if not other or other == mine or not u32.AttachThreadInput(mine, other, True):
        return
    try:
        u32.SetForegroundWindow(wintypes.HWND(handle))
    finally:
        u32.AttachThreadInput(mine, other, False)


def window_text(control, value):
    try:
        handle = control.NativeWindowHandle
        if not handle or 'edit' not in control.ClassName.casefold():
            return False
        u32 = ctypes.windll.user32
        u32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR,
                                            wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
        done = ctypes.c_size_t()
        if not u32.SendMessageTimeoutW(handle, 0x000C, 0, value, 0x0002, 2000, ctypes.byref(done)):
            return False
        return window_title_of(handle) == value
    except Exception:
        return False


def window_title_of(handle):
    u32 = ctypes.windll.user32
    u32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR,
                                        wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
    buf = ctypes.create_unicode_buffer(32768)
    done = ctypes.c_size_t()
    u32.SendMessageTimeoutW(handle, 0x000D, len(buf), buf, 0x0002, 2000, ctypes.byref(done))
    return buf.value


def set_value(target, value):
    return keep_foreground(lambda: _set_value(target, value))


def _set_value(target, value):
    c, rec = uia.control_for(target)
    ghost(c, pulse=False)
    if isinstance(value, bool):
        p = _pattern(c, 'Toggle')
        if p:
            state = 1 if value else 0
            for _ in range(3):
                if p.ToggleState == state:
                    break
                p.Toggle(0)
            if p.ToggleState != state:
                raise UIError('element cannot reach the requested on/off state')
            return 'Toggle on' if value else 'Toggle off'
        p = _pattern(c, 'SelectionItem')
        if p:
            method = 'Select' if value else 'RemoveFromSelection'
            getattr(p, method)(0)
            return 'SelectionItem.' + method
        p = _pattern(c, 'ExpandCollapse')
        if p:
            method = 'Expand' if value else 'Collapse'
            getattr(p, method)(0)
            return 'ExpandCollapse.' + method
        raise UIError('element has no on/off state; use click or invoke')
    if isinstance(value, (int, float)):
        p = _pattern(c, 'RangeValue')
        if p:
            p.SetValue(float(value), 0)
            return 'RangeValue.SetValue'
        value = str(value)
    p = _pattern(c, 'Value')
    if p and not p.IsReadOnly:
        if window_text(c, value):
            return f'WM_SETTEXT {len(value)} chars'
        p.SetValue(value, 0)
        return f'Value.SetValue {len(value)} chars'
    p = _pattern(c, 'ExpandCollapse')
    if not p:
        raise UIError('element has no settable value; use type with into')
    p.Expand(0)
    try:
        level, options, seen = [c], [], 0
        for _ in range(3):
            nxt = []
            for parent in level:
                try:
                    children = parent.GetChildren()
                except Exception:
                    continue
                for ch in children:
                    if seen >= 400:
                        break
                    seen += 1
                    nxt.append(ch)
                    try:
                        if ch.ControlTypeName in ('ListItemControl', 'TreeItemControl', 'MenuItemControl'):
                            options.append((ch, ch.Name))
                    except Exception:
                        pass
                if seen >= 400:
                    break
            level = nxt
            if seen >= 400:
                break
        exact = [(ch, name) for ch, name in options if name.casefold() == value.casefold()]
        hits = exact or [(ch, name) for ch, name in options if value.casefold() in name.casefold()]
        if not hits:
            raise UIError(f'no option {value!r} in this element')
        ch, name = hits[0]
        select = _pattern(ch, 'SelectionItem')
        if select:
            select.Select(0)
        else:
            invoke = _pattern(ch, 'Invoke')
            if not invoke:
                raise UIError(f'no option {value!r} in this element')
            invoke.Invoke(0)
        return f'select {uia.clean(name, 40)}'
    finally:
        try:
            p.Collapse(0)
        except Exception:
            pass


def seek(control):
    box, p = control, None
    for _ in range(10):
        try:
            box = box.GetParentControl()
        except Exception:
            box = None
        if not box:
            break
        p = _pattern(box, 'Scroll')
        if p and p.VerticallyScrollable:
            break
        p = None
    if not p:
        raise UIError('element cannot scroll into view')
    try:
        page = float(p.VerticalViewSize)
    except Exception:
        page = 10.0
    stride = min(50.0, max(0.5, page * 0.8))
    pos = 0.0
    while True:
        p.SetScrollPercent(-1, min(pos, 100.0), 0)
        if not control.IsOffscreen:
            return f'Scroll to {min(pos, 100.0):.0f}% (in view)'
        if pos >= 100.0:
            raise UIError('element did not come into view')
        pos += stride


def scroll(target, by='down', amount=1):
    return keep_foreground(lambda: _scroll(target, by, amount))


def _scroll(target, by='down', amount=1):
    if by == 'view':
        if uia.is_point(target):
            raise UIError('scroll view needs an element, not [x,y]')
        c, _ = uia.control_for(target, hidden=True)
        p = _pattern(c, 'ScrollItem')
        if p:
            p.ScrollIntoView(0)
            return 'ScrollItem.ScrollIntoView'
        return seek(c)
    if not uia.is_point(target):
        c, _ = uia.control_for(target)
        vertical = by in ('up', 'down', 'top', 'bottom')
        for _ in range(10):
            p = _pattern(c, 'Scroll')
            if p and (p.VerticallyScrollable if vertical else p.HorizontallyScrollable):
                if by in ('top', 'bottom'):
                    p.SetScrollPercent(-1, 0 if by == 'top' else 100, 0)
                else:
                    direction = 0 if by in ('up', 'left') else 3
                    h, v = (2, direction) if vertical else (direction, 2)
                    for _ in range(max(1, math.ceil(amount))):
                        p.Scroll(h, v, 0)
                percent = p.VerticalScrollPercent if vertical else p.HorizontalScrollPercent
                return f'Scroll.{by} now {percent:.0f}%'
            try:
                c = c.GetParentControl()
            except Exception:
                break
            if not c:
                break
    home = pointer()
    pos = uia.point_for(target)
    delta = 120 * 60 if by in ('top', 'bottom') else round(120 * 3 * amount)
    if by in ('down', 'left', 'bottom'):
        delta = -delta
    i = INPUT(type=0)
    i.u.mi = MOUSEINPUT(0, 0, delta, 0x1000 if by in ('left', 'right') else 0x0800, 0, 0)
    try:
        set_pointer(pos)
        _send([i])
        time.sleep(0.03)
    finally:
        set_pointer(home)
    return 'wheel'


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
    if op == 'set':
        return 'set ' + set_value(step['into'], v)
    if op == 'scroll':
        return 'scroll ' + scroll(v, step.get('by', 'down'), step.get('amount', 1))
    if op in ('type', 'key'):
        from . import guard
        guard.check(None)
    if op in CLICKS:
        click(v, op, step.get('stay', False))
        return op
    if op == 'drag':
        return drag(v, step['to'], step.get('stay', False))
    if op == 'path':
        return trace(v, step.get('step', 6), step.get('smooth', False), step.get('closed', False), step.get('stay', False))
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
    for key in (('into',) if op == 'set' else (op, 'into') if op == 'type' else (op, 'to') if op == 'drag' else (op,)):
        t = s.get(key)
        if isinstance(t, int) and not isinstance(t, bool):
            s[key] = uia.registry.selector(t)
        elif uia.is_point(t) or op == 'path':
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
                    PROGRESS(n, start_no + len(steps) - 1, op, step)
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
            lines.append(f'step {n} failed: {uia.clean(msg, None if msg.startswith("unknown key ") else 200)}')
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
