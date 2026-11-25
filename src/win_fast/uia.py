import ctypes
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from ctypes import wintypes

INTERACTIVE = frozenset('Button Edit CheckBox RadioButton ComboBox ListItem MenuItem TabItem Hyperlink TreeItem Slider SplitButton DataItem'.split())
PATTERNS = ('Invoke', 'Value', 'Toggle', 'ExpandCollapse', 'SelectionItem')
PROPS = {'runtime': 30000, 'rect': 30001, 'type': 30003, 'name': 30005, 'focus': 30008,
         'aid': 30011, 'offscreen': 30022, 'value': 30045, 'readonly': 30046, 'toggle': 30086,
         'Invoke': 30031, 'Value': 30043, 'Toggle': 30041, 'ExpandCollapse': 30028, 'SelectionItem': 30036}
SELECTOR_KEYS = frozenset({'name', 'type', 'aid', 'index', 'window'})

ON_WAIT = None
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='win-fast-uia')
_local = threading.local()


class UIError(Exception):
    pass


def auto():
    if not hasattr(_local, 'auto'):
        import uiautomation
        _local.init = uiautomation.UIAutomationInitializerInThread()
        _local.auto = uiautomation
        u32 = ctypes.windll.user32
        u32.IsWindow.argtypes = [wintypes.HWND]
        u32.IsIconic.argtypes = [wintypes.HWND]
        u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    return _local.auto


def on_ui_thread(fn, *args, **kwargs):
    def run():
        try:
            auto()
            return fn(*args, **kwargs)
        except UIError as exc:
            return 'error: ' + clean(str(exc), 300)
        except Exception as exc:
            return 'error: ' + clean(f'{type(exc).__name__}: {exc}', 300)
    if threading.current_thread().name.startswith('win-fast-uia'):
        return run()
    return _executor.submit(run).result()


def clean(value, limit=None):
    value = ' '.join(str(value).replace('|', '/').split())
    return value if limit is None or len(value) <= limit else value[:limit - 3] + '...'


@dataclass
class Rec:
    kind: str
    name: str
    rect: tuple
    aid: str = ''
    value: str = ''
    toggle: int | None = None
    focus: bool = False
    runtime: tuple = ()
    id: int = 0

    @property
    def center(self):
        l, t, r, b = self.rect
        return int((l + r) / 2), int((t + b) / 2)

    def line(self):
        x, y = self.center
        s = f'{self.id}|{self.kind}|{clean(self.name, 60)}|{x},{y}'
        if self.value:
            s += '|v=' + clean(self.value, 40)
        if self.toggle is not None:
            s += '|on' if self.toggle else '|off'
        if self.focus:
            s += '|focus'
        return s


@dataclass
class Entry:
    rec: Rec
    window: int
    title: str
    control: object = None


@dataclass
class Registry:
    entries: dict = field(default_factory=dict)
    keys: dict = field(default_factory=dict)

    def add(self, rec, window, title, control=None):
        if not rec.runtime:
            return 0
        key = (window, tuple(rec.runtime))
        rec.id = self.keys.setdefault(key, len(self.keys) + 1)
        self.entries[rec.id] = Entry(rec, window, title, control)
        return rec.id

    def get(self, id):
        if isinstance(id, bool) or not isinstance(id, int) or id not in self.entries:
            raise UIError(f'unknown element id {id}; call ui_tree again')
        return self.entries[id]

    def selector(self, id):
        e = self.get(id)
        sel = {'type': e.rec.kind}
        if e.rec.aid:
            sel['aid'] = e.rec.aid
        if e.rec.name or not e.rec.aid:
            sel['name'] = e.rec.name
        if e.title:
            sel['window'] = e.title
        return sel


registry = Registry()


def window_title(handle):
    u32 = ctypes.windll.user32
    n = u32.GetWindowTextLengthW(handle)
    buf = ctypes.create_unicode_buffer(n + 1)
    u32.GetWindowTextW(handle, buf, n + 1)
    return buf.value


def choose(titles, needle, foreground_index=None):
    n = needle.casefold()
    hits = [i for i, t in enumerate(titles) if n in t.casefold()]
    if not hits:
        return None
    if foreground_index in hits:
        return foreground_index
    exact = [i for i in hits if titles[i].casefold() == n]
    return (exact or hits)[0]


NEW = {'baseline': None, 'handle': 0}


def _top_windows():
    u32 = ctypes.windll.user32
    out = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(h, _):
        if u32.IsWindowVisible(h):
            n = u32.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(h, buf, n + 1)
            r = wintypes.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            owned = bool(u32.GetWindow(h, 4))
            tool = bool(u32.GetWindowLongW(h, -20) & 0x80)
            out.append((int(h), buf.value, max(0, r.right - r.left) * max(0, r.bottom - r.top), owned, tool))
        return True

    u32.EnumWindows(proc(cb), 0)
    return out


def pick_new(windows, baseline):
    cands = [w for w in windows if w[0] not in baseline and w[1] and not w[3] and not w[4] and w[2] > 0]
    return cands[0][0] if cands else 0


def mark_new():
    NEW['baseline'] = {w[0] for w in _top_windows()}
    NEW['handle'] = 0


def resolve_new():
    if NEW['baseline'] is None:
        raise UIError('window "$new" needs a run step first')
    h = pick_new(_top_windows(), NEW['baseline'])
    if not h:
        raise UIError('no new window has appeared yet after run')
    NEW['handle'] = h
    return auto().ControlFromHandle(h)


def window_pid(handle):
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(pid))
    return pid.value


def cloaked(handle):
    value = wintypes.DWORD()
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(handle), 14, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        return False
    return bool(value.value)


def titled_windows():
    return [w for w in _top_windows() if w[1] and w[2] > 0 and not cloaked(w[0])]


def sibling_windows(root):
    own = root.NativeWindowHandle
    pid = window_pid(own)
    out = []
    for w in _top_windows():
        if w[0] != own and w[2] > 0 and window_pid(w[0]) == pid:
            try:
                out.append(auto().ControlFromHandle(w[0]))
            except Exception:
                pass
    return out


def pick_window(needle):
    a = auto()
    fg = a.GetForegroundWindow()
    fast = titled_windows()
    i = choose([w[1] for w in fast], needle, next((n for n, w in enumerate(fast) if w[0] == fg), None))
    if i is not None:
        try:
            return a.ControlFromHandle(fast[i][0])
        except Exception:
            pass
    if fg:
        try:
            fgc = a.ControlFromHandle(fg)
            if needle.casefold() in fgc.Name.casefold():
                return fgc
        except Exception:
            pass
    wins = [c for c in a.GetRootControl().GetChildren() if c.NativeWindowHandle]
    fg = a.GetForegroundWindow()
    fgi = next((i for i, c in enumerate(wins) if c.NativeWindowHandle == fg), None)
    i = choose([c.Name for c in wins], needle, fgi)
    if i is not None:
        return wins[i]
    order = ([wins[fgi]] if fgi is not None else []) + [w for j, w in enumerate(wins) if j != fgi]
    for top in order:
        try:
            dialogs = [k for k in top.GetChildren() if k.ControlTypeName == 'WindowControl']
        except Exception:
            continue
        j = choose([d.Name for d in dialogs], needle)
        if j is not None:
            return dialogs[j]
    raise UIError(f'window "{clean(needle, 60)}" not found; use a title substring, handle or "focused"')


def resolve_window(window='focused'):
    a = auto()
    w = str(window).strip()
    if w == '$new':
        return resolve_new()
    if w.lower() == 'focused':
        handle = a.GetForegroundWindow()
    elif w.isdecimal() or w.lower().startswith('0x'):
        handle = int(w, 16 if w.lower().startswith('0x') else 10)
    else:
        return pick_window(w)
    if not handle or not ctypes.windll.user32.IsWindow(handle):
        raise UIError('window handle is no longer valid; call ui_tree again')
    return a.ControlFromHandle(handle)


def _client():
    return auto().uiautomation._AutomationClient.instance().IUIAutomation


SKIP_INTO = frozenset({'DataGrid', 'Table'})
DEEP_TYPES = frozenset({'dataitem', 'listitem', 'treeitem', 'headeritem'})


def _cache():
    cache = _client().CreateCacheRequest()
    for pid in PROPS.values():
        cache.AddProperty(pid)
    cache.TreeScope = 1
    return cache


def _elements(root, deep=False, limit=6000, budget=None):
    client = _client()
    cache = _cache()
    true = client.CreateTrueCondition()
    names = auto().ControlTypeNames
    try:
        yield root.Element.BuildUpdatedCache(cache)
    except Exception:
        pass
    level, n = [root.Element], 0
    stop_at = time.monotonic() + budget if budget else None
    while level and n < limit:
        if stop_at and time.monotonic() > stop_at:
            break
        nxt = []
        for el in level:
            try:
                arr = el.FindAllBuildCache(2, true, cache)
            except Exception:
                continue
            for i in range(arr.Length):
                ch = arr.GetElement(i)
                n += 1
                yield ch
                try:
                    kind = names.get(int(ch.GetCachedPropertyValue(PROPS['type'])), '').removesuffix('Control')
                    hidden = bool(ch.GetCachedPropertyValue(PROPS['offscreen']))
                except Exception:
                    continue
                if not hidden and (deep or kind not in SKIP_INTO):
                    nxt.append(ch)
        level = nxt

def scan(root, interactive_only=True, deep=False, budget=None):
    a = auto()
    handle = root.NativeWindowHandle
    title = root.Name
    out = []
    for el in _elements(root, deep, budget=budget):
        try:
            get = el.GetCachedPropertyValue
            if get(PROPS['offscreen']):
                continue
            r = tuple(get(PROPS['rect']))
            if len(r) != 4 or r[2] <= 0 or r[3] <= 0:
                continue
            kind = a.ControlTypeNames.get(int(get(PROPS['type'])), 'Custom').removesuffix('Control')
            pats = {p: bool(get(PROPS[p])) for p in PATTERNS}
            if interactive_only and kind not in INTERACTIVE and not any(pats.values()):
                if kind != 'Document' or bool(get(PROPS['readonly'])):
                    continue
            rec = Rec(kind=kind, name=str(get(PROPS['name']) or ''),
                      rect=(r[0], r[1], r[0] + r[2], r[1] + r[3]),
                      aid=str(get(PROPS['aid']) or ''),
                      value=str(get(PROPS['value']) or '') if pats['Value'] else '',
                      toggle=int(get(PROPS['toggle'])) if pats['Toggle'] else None,
                      focus=bool(get(PROPS['focus'])),
                      runtime=tuple(get(PROPS['runtime']) or ()))
            if registry.add(rec, handle, title, el):
                out.append(rec)
        except Exception:
            continue
    return root, out


def ui_tree(window='focused', interactive_only=True, max_items=150):
    if isinstance(max_items, bool) or not isinstance(max_items, int) or max_items < 1:
        raise UIError('max_items must be a positive integer')
    root, recs = scan(resolve_window(window), interactive_only)
    rc = root.BoundingRectangle
    lines = [f'win {root.NativeWindowHandle} "{clean(root.Name, 80)}" {rc.width()}x{rc.height()}']
    lines += [r.line() for r in recs[:max_items]]
    if len(recs) > max_items:
        lines.append(f'... +{len(recs) - max_items} more')
    return '\n'.join(lines)


def validate_selector(sel):
    if not isinstance(sel, dict) or not sel or set(sel) - SELECTOR_KEYS:
        raise UIError('selector must be a dict with name, type, aid, index, window')
    if not any(sel.get(k) for k in ('name', 'type', 'aid')):
        raise UIError('selector needs at least one of name, type, aid')
    for k in ('name', 'type', 'aid', 'window'):
        if k in sel and not isinstance(sel[k], str):
            raise UIError(f'selector {k} must be text')
    idx = sel.get('index', 0)
    if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0:
        raise UIError('selector index must be a non-negative integer')


def match(recs, sel):
    kind = sel.get('type', '').casefold().removesuffix('control')
    aid = sel.get('aid', '')
    name = sel.get('name')
    pool = [r for r in recs if (not kind or r.kind.casefold() == kind) and (not aid or r.aid == aid)]
    if name is not None and name != '':
        n = name.casefold()
        exact = [r for r in pool if r.name.casefold() == n]
        pool = exact or [r for r in pool if n in r.name.casefold()]
    idx = sel.get('index', 0)
    return pool[idx] if idx < len(pool) else None


def _find_once(root, sel, memo=None):
    deep = sel.get('type', '').casefold().removesuffix('control') in DEEP_TYPES
    key = (root.NativeWindowHandle, deep)
    if memo is not None and key in memo:
        recs = memo[key]
    else:
        _, recs = scan(root, False, deep)
        if memo is not None:
            memo[key] = recs
    hit = match(recs, sel)
    if hit or deep:
        return hit
    dkey = (root.NativeWindowHandle, 'deep-fallback')
    if memo is not None and dkey in memo:
        drecs = memo[dkey]
    else:
        _, drecs = scan(root, False, True, budget=1.5)
        if memo is not None:
            memo[dkey] = drecs
    return match(drecs, sel)


def is_point(t):
    return isinstance(t, list) and len(t) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in t)


def as_alternatives(t):
    if isinstance(t, dict):
        return [t]
    if isinstance(t, list) and t and all(isinstance(x, dict) for x in t):
        return t
    return None


def find_any(sels, timeout=2.0):
    for sel in sels:
        validate_selector(sel)
    deadline = time.monotonic() + timeout
    last_error = None
    waited = False
    while True:
        memo = {}
        first_root = None
        for sel in sels:
            try:
                root = resolve_window(sel.get('window', 'focused'))
                first_root = first_root or root
                hit = _find_once(root, sel, memo)
                if not hit and sel.get('window', 'focused') == 'focused':
                    for other in sibling_windows(root):
                        hit = _find_once(other, sel, memo)
                        if hit:
                            break
                if hit:
                    if waited and ON_WAIT:
                        ON_WAIT(False)
                    return hit
            except UIError as exc:
                last_error = exc
        if not waited and ON_WAIT:
            waited = True
            ON_WAIT(True)
        try:
            from . import guard
            guard.check(first_root)
        except Exception:
            pass
        if time.monotonic() >= deadline:
            if last_error and len(sels) == 1:
                raise last_error
            what = ' OR '.join(describe(s) for s in sels)
            raise UIError(f'no element matches {what}')
        time.sleep(0.1)


def find(sel, timeout=2.0):
    return find_any([sel], timeout)


def describe(sel):
    return '{' + ' '.join(f'{k}={clean(v, 40)!r}' for k, v in sel.items()) + '}'


def control_for(target):
    a = auto()
    alts = as_alternatives(target)
    if alts:
        rec = find_any(alts)
        return a.Control.CreateControlFromElement(registry.get(rec.id).control), rec
    e = registry.get(target)
    try:
        c = a.Control.CreateControlFromElement(e.control)
        if tuple(c.GetRuntimeId()) == tuple(e.rec.runtime):
            return c, e.rec
    except Exception:
        pass
    _, recs = scan(resolve_window(str(e.window)), False)
    for r in recs:
        if r.id == target:
            return a.Control.CreateControlFromElement(registry.get(target).control), r
    raise UIError(f'element id {target} is gone; call ui_tree again')


def point_for(target):
    if is_point(target):
        return int(target[0]), int(target[1])
    c, _ = control_for(target)
    rc = c.BoundingRectangle
    if rc.width() <= 0 or rc.height() <= 0:
        raise UIError('element is not visible; call ui_tree again')
    return int((rc.left + rc.right) / 2), int((rc.top + rc.bottom) / 2)


def wait_any(sels, timeout=5.0):
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 <= timeout <= 120:
        raise UIError('timeout must be between 0 and 120 seconds')
    try:
        return find_any(sels, timeout).line()
    except UIError as exc:
        if 'no element matches' in str(exc):
            return f'timeout after {timeout:g}s'
        raise


def wait_for(name='', type='', window='focused', timeout=5.0):
    sel = {k: v for k, v in (('name', name), ('type', type)) if v}
    if not sel:
        raise UIError('wait_for needs name and/or type')
    sel['window'] = window
    return wait_any([sel], timeout)


def similar(name, recs, kind='', n=6):
    import difflib
    pool = [r for r in recs if r.name]
    if kind:
        k = kind.casefold().removesuffix('control')
        same = [r for r in pool if r.kind.casefold() == k]
        pool = same + [r for r in pool if r.kind.casefold() != k]
    if not name:
        return pool[:n]
    names = {}
    for r in pool:
        names.setdefault(r.name, r)
    close = difflib.get_close_matches(name, list(names), n=n, cutoff=0.35)
    lower = name.casefold()
    contains = [nm for nm in names if lower[:5] and lower[:5] in nm.casefold() and nm not in close]
    return [names[nm] for nm in (close + contains)[:n]]


def diagnose(sels, max_lines=14):
    lines = []
    seen = set()
    for sel in sels[:3]:
        win = sel.get('window', 'focused')
        try:
            root = resolve_window(win)
        except UIError:
            titles = [c.Name for c in auto().GetRootControl().GetChildren() if c.Name]
            import difflib
            near = difflib.get_close_matches(win, titles, n=4, cutoff=0.3)
            lines.append(f'hint: window {win!r} not found; open windows like it: ' + (', '.join(repr(clean(t, 50)) for t in near) or ', '.join(repr(clean(t, 40)) for t in titles[:6])))
            continue
        key = root.NativeWindowHandle
        if key in seen:
            continue
        seen.add(key)
        deep = sel.get('type', '').casefold().removesuffix('control') in DEEP_TYPES
        _, recs = scan(root, False, deep)
        lines.append(f'hint: window "{clean(root.Name, 60)}" has {len(recs)} elements')
        cands = similar(sel.get('name', ''), recs, sel.get('type', ''))
        if cands:
            lines.append('hint: similar elements: ' + '; '.join(f'{r.kind} {clean(r.name, 40)!r}' for r in cands))
        dialogs = [r for r in recs if r.kind == 'Window' and r.name and r.name != root.Name]
        if dialogs:
            lines.append('hint: open dialogs: ' + ', '.join(repr(clean(d.name, 40)) for d in dialogs[:4]))
        focused = [r for r in recs if r.focus]
        if focused:
            lines.append(f'hint: focus is on {focused[0].kind} {clean(focused[0].name, 40)!r}')
    return lines[:max_lines]


def screenshot(window='focused', max_width=1280):
    import io
    from PIL import ImageGrab
    root = resolve_window(window)
    rc = root.BoundingRectangle
    box = (rc.left, rc.top, rc.right, rc.bottom)
    if rc.width() <= 0 or rc.height() <= 0:
        raise UIError('window has no visible area')
    img = ImageGrab.grab(bbox=box, all_screens=True)
    if img.width > max_width:
        img = img.resize((max_width, round(img.height * max_width / img.width)))
    buf = io.BytesIO()
    img.convert('RGB').save(buf, 'JPEG', quality=70)
    scale = rc.width() / img.width
    return buf.getvalue(), f'screenshot of "{clean(root.Name, 60)}" at ({rc.left},{rc.top}), image px x {scale:.2f} + offset = screen px'

def focus_window(title):
    if not isinstance(title, str) or not title.strip():
        raise UIError('title must be a non-empty window title substring')
    root = resolve_window(title)
    h = root.NativeWindowHandle
    u32 = ctypes.windll.user32
    if u32.IsIconic(h):
        u32.ShowWindow(h, 9)
    auto().SetForegroundWindow(h)
    for _ in range(20):
        if auto().GetForegroundWindow() == h:
            return f'win {h} "{clean(root.Name, 80)}"'
        time.sleep(0.025)
    raise UIError('Windows refused foreground focus; click the window once and retry')
