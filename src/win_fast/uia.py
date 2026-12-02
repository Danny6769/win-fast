import ctypes
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from ctypes import wintypes

INTERACTIVE = frozenset('Button Edit CheckBox RadioButton ComboBox ListItem MenuItem TabItem Hyperlink TreeItem Slider SplitButton DataItem'.split())
PATTERNS = ('Invoke', 'Value', 'Toggle', 'ExpandCollapse', 'SelectionItem')
CONTAINERS = frozenset('Pane Group ToolBar MenuBar Menu Tree List Tab DataGrid Table StatusBar Header Window Document AppBar TitleBar Custom Calendar'.split())
PROPS = {'runtime': 30000, 'rect': 30001, 'type': 30003, 'name': 30005, 'focus': 30008,
         'aid': 30011, 'offscreen': 30022, 'value': 30045, 'readonly': 30046, 'toggle': 30086,
         'enabled': 30010, 'expand': 30070, 'selected': 30079, 'Scroll': 30034, 'RangeValue': 30033,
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
    enabled: bool = True
    selected: bool = False
    expand: int | None = None
    readonly: bool = False
    parent: object = None
    interactive: bool = True
    patterns: frozenset = frozenset()

    @property
    def center(self):
        l, t, r, b = self.rect
        return int((l + r) / 2), int((t + b) / 2)

    def line(self, wide=False):
        x, y = self.center
        s = f'{self.id}|{self.kind}|{clean(self.name, 300 if wide else 60)}|{x},{y}'
        if self.value and self.value != self.name:
            s += '|v=' + clean(self.value, 300 if wide else 40)
        if self.toggle is not None:
            s += '|on' if self.toggle else '|off'
        if self.expand in (1, 2):
            s += '|open'
        elif self.expand == 0:
            s += '|closed'
        if self.selected:
            s += '|sel'
        if self.focus:
            s += '|focus'
        if not self.enabled:
            s += '|disabled'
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


def on_screen(handle):
    u32 = ctypes.windll.user32
    rect = wintypes.RECT()
    if not u32.GetWindowRect(wintypes.HWND(handle), ctypes.byref(rect)):
        return False
    u32.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
    u32.MonitorFromRect.restype = wintypes.HANDLE
    return rect.right > rect.left and rect.bottom > rect.top and bool(u32.MonitorFromRect(ctypes.byref(rect), 0))


def own_overlay(handle):
    buf = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(wintypes.HWND(handle), buf, len(buf))
    return buf.value in {'winfast_dot', 'winfast_cursor', 'winfast_notice', 'winfast_island', 'winfast_steps',
                         'winfast_mark'}


def focused_handle():
    handle = auto().GetForegroundWindow()
    if not own_overlay(handle):
        return handle
    wins = _top_windows()
    start = next((i + 1 for i, w in enumerate(wins) if w[0] == handle), 0)
    return next((w[0] for w in wins[start:] if not own_overlay(w[0]) and not cloaked(w[0]) and on_screen(w[0])), 0)


def process_exe(pid):
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ''
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit('\\', 1)[-1]
        return ''
    finally:
        k32.CloseHandle(handle)


def windows(filter=''):
    needle = filter.casefold()
    focused = focused_handle()
    processes = {}
    lines = []
    for handle, title, area, _, _ in _top_windows():
        if area <= 0 or cloaked(handle):
            continue
        pid = window_pid(handle)
        if pid not in processes:
            processes[pid] = process_exe(pid)
        exe = processes[pid]
        if needle not in title.casefold() and needle not in exe.casefold():
            continue
        line = f'{handle}|{pid}|{clean(exe)}|{clean(title)}|{"on" if on_screen(handle) else "off"}-screen'
        lines.append(line + ('|focused' if handle == focused else ''))
    return '\n'.join(lines)


def process_window(pid):
    wins = [w for w in _top_windows() if w[2] > 0 and window_pid(w[0]) == pid and not cloaked(w[0])]
    if not wins:
        raise UIError(f'no visible window for pid:{pid}')
    shown = [w for w in wins if on_screen(w[0])]
    if shown:
        return max(shown, key=lambda w: w[2])[0]
    iconic = [w for w in wins if ctypes.windll.user32.IsIconic(w[0])]
    return (iconic or wins)[0][0]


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
    fast = [w for w in titled_windows() if needle.casefold() in w[1].casefold()]
    fast = [w for w in fast if on_screen(w[0])] or fast
    i = choose([w[1] for w in fast], needle, next((n for n, w in enumerate(fast) if w[0] == fg), None))
    if i is not None:
        try:
            return a.ControlFromHandle(fast[i][0])
        except Exception:
            pass
    if fg and not cloaked(fg) and on_screen(fg):
        try:
            fgc = a.ControlFromHandle(fg)
            if needle.casefold() in fgc.Name.casefold():
                return fgc
        except Exception:
            pass
    wins = [c for c in a.GetRootControl().GetChildren() if c.NativeWindowHandle]
    preferred = [c for c in wins if needle.casefold() in c.Name.casefold()
                 and not cloaked(c.NativeWindowHandle) and on_screen(c.NativeWindowHandle)]
    wins = preferred or wins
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
    raise UIError(f'window "{clean(needle, 60)}" not found; use a title substring, handle, "pid:N" or "focused"')


def resolve_window(window='focused'):
    a = auto()
    w = str(window).strip()
    if w == '$new':
        return resolve_new()
    if w.lower() == 'focused':
        handle = focused_handle()
    elif w.lower().startswith('pid:'):
        pid = w[4:]
        if not pid.isascii() or not pid.isdecimal() or not 0 < int(pid) <= 0xFFFFFFFF:
            raise UIError('window process must be "pid:N" with a positive decimal process id')
        handle = process_window(int(pid))
    elif w.isdecimal() or w.lower().startswith('0x'):
        try:
            handle = int(w, 16 if w.lower().startswith('0x') else 10)
        except ValueError:
            raise UIError('window handle must be decimal or hexadecimal')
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


def _elements(root, deep=False, limit=6000, budget=None, hidden=False, strict=False):
    client = _client()
    cache = _cache()
    true = client.CreateTrueCondition()
    names = auto().ControlTypeNames
    try:
        yield root.Element.BuildUpdatedCache(cache), None
    except Exception:
        yield root.Element, None
    level, n = [(root.Element, 0)], 0
    stop_at = time.monotonic() + budget if budget else None
    while level and n < limit:
        if stop_at and time.monotonic() > stop_at:
            if strict:
                raise UIError('element scan timed out')
            break
        nxt = []
        for el, seq in level:
            try:
                arr = el.FindAllBuildCache(2, true, cache)
            except Exception:
                if strict:
                    raise UIError('element scan is incomplete')
                continue
            for i in range(arr.Length):
                if n >= limit:
                    break
                ch = arr.GetElement(i)
                n += 1
                yield ch, seq
                try:
                    kind = names.get(int(ch.GetCachedPropertyValue(PROPS['type'])), '').removesuffix('Control')
                    offscreen = bool(ch.GetCachedPropertyValue(PROPS['offscreen']))
                except Exception:
                    if strict:
                        raise UIError('element scan is incomplete')
                    continue
                if (hidden or not offscreen) and (deep or kind not in SKIP_INTO):
                    nxt.append((ch, n))
        level = nxt
    if strict and n >= limit:
        raise UIError('element scan reached its limit')

def is_interactive(kind, pats, readonly):
    return (kind == 'Document' and not readonly or kind in INTERACTIVE
            or any(p in pats for p in ('Invoke', 'Toggle', 'ExpandCollapse', 'SelectionItem'))
            or 'Value' in pats and not readonly and kind != 'TitleBar')


def noise(rec, top=None):
    return (rec.parent is not None and rec.parent is not top
            and (rec.parent.kind == 'ScrollBar' or rec.kind in ('Edit', 'Text', 'Image')
                 and rec.parent.kind in ('ListItem', 'DataItem') and not rec.focus))


def outline_lines(recs, min_count=3, limit=40, top=None):
    counts, descendants = {}, {}
    for r in recs:
        p = r.parent
        while p is not None:
            key = id(p)
            if r.interactive and not noise(r):
                counts[key] = counts.get(key, 0) + 1
            if r.kind in CONTAINERS:
                descendants.setdefault(key, []).append(r)
            p = p.parent
    shown = {}
    lines = []
    for r in recs:
        key = id(r)
        count = counts.get(key, 0)
        if r.kind not in CONTAINERS or count < min_count or r is top:
            continue
        if any(counts.get(id(d), 0) >= 0.9 * count and (not r.name or d.name) for d in descendants.get(key, ())):
            continue
        depth, p, twin = 0, r.parent, False
        while p is not None:
            if id(p) in shown:
                depth += 1
                twin = twin or not r.name and count >= 0.9 * shown[id(p)]
            p = p.parent
        if twin:
            continue
        if len(lines) >= limit:
            break
        lines.append(f'{" " * depth}{r.id}|{r.kind}|{clean(r.name, 60)}|n={count}')
        shown[key] = count
    return lines


def scan(root, interactive_only=True, deep=False, budget=None, hidden=False, window=None, strict=False):
    a = auto()
    handle, title = window if window is not None else (root.NativeWindowHandle, root.Name)
    out, parents, twins = [], {}, {}
    for seq, (el, parent_seq) in enumerate(_elements(root, deep, budget=budget, hidden=hidden, strict=strict)):
        parents[seq] = parents.get(parent_seq)
        try:
            get = el.GetCachedPropertyValue
            if not hidden and get(PROPS['offscreen']):
                continue
            r = tuple(get(PROPS['rect']))
            if len(r) != 4 or not hidden and (r[2] <= 0 or r[3] <= 0):
                continue
            kind = a.ControlTypeNames.get(int(get(PROPS['type'])), 'Custom').removesuffix('Control')
            pats = frozenset(p for p in (*PATTERNS, 'Scroll', 'RangeValue') if get(PROPS[p]))
            readonly = bool(get(PROPS['readonly']))
            rec = Rec(kind=kind, name=str(get(PROPS['name']) or ''),
                      rect=(r[0], r[1], r[0] + r[2], r[1] + r[3]),
                      aid=str(get(PROPS['aid']) or ''),
                      value=str(get(PROPS['value']) or '') if 'Value' in pats else '',
                      toggle=int(get(PROPS['toggle'])) if 'Toggle' in pats else None,
                      focus=bool(get(PROPS['focus'])),
                      runtime=tuple(get(PROPS['runtime']) or ()),
                      enabled=bool(get(PROPS['enabled'])), selected=bool(get(PROPS['selected'])),
                      expand=int(get(PROPS['expand'])) if 'ExpandCollapse' in pats else None,
                      readonly=readonly, parent=parents[seq], interactive=is_interactive(kind, pats, readonly), patterns=pats)
            if not rec.runtime:
                above = rec.parent.runtime if rec.parent is not None else ()
                twin = (above, kind, rec.name)
                twins[twin] = twins.get(twin, 0) + 1
                rec.runtime = ('path', above, kind, rec.name, twins[twin])
            registry.add(rec, handle, title, el)
            parents[seq] = rec
            out.append(rec)
        except Exception:
            if strict:
                raise UIError('element scan is incomplete')
            continue
    top = parents.get(0)
    return root, [r for r in out if r.interactive and not noise(r, top)] if interactive_only else out


def ui_tree(window='focused', interactive_only=True, max_items=150, root=None, name='', type='', outline=False):
    if isinstance(max_items, bool) or not isinstance(max_items, int) or max_items < 1:
        raise UIError('max_items must be a positive integer')
    kind = type.casefold().removesuffix('control')
    if root is not None:
        control, r = control_for(root)
        e = registry.get(r.id)
        handle, title = e.window, e.title
        _, recs = scan(control, False, deep=kind in DEEP_TYPES, window=(handle, title))
        header = f'win {handle} "{clean(title, 80)}" root {r.id}|{r.kind}|{clean(r.name, 60)}'
    else:
        control, recs = scan(resolve_window(window), False, deep=kind in DEEP_TYPES)
        handle = control.NativeWindowHandle
        rc = control.BoundingRectangle
        header = f'win {handle} "{clean(control.Name, 80)}" {rc.width()}x{rc.height()}'
    full = recs
    if name or type:
        recs = [r for r in recs if (not kind or r.kind.casefold() == kind) and name.casefold() in r.name.casefold()]
        header += f' {len(recs)} matches'
    try:
        runtime = r.runtime if root is not None else tuple(control.GetRuntimeId())
    except Exception:
        runtime = ()
    top = next((item for item in full if runtime and item.runtime == runtime), None)
    if not (name or type) and interactive_only and not outline:
        recs = [r for r in recs if r.interactive and not noise(r, top)]
    lines = [header]
    if ctypes.windll.user32.IsIconic(handle):
        lines.append('hint: window is minimized; positions are not valid and elements may be missing until focus_window')
    if outline:
        lines += outline_lines(recs, top=top)
        return '\n'.join(lines)
    lines += [r.line(bool(name or type)) for r in recs[:max_items]]
    if len(recs) > max_items:
        lines.append(f'... +{len(recs) - max_items} more')
        if not name and not type:
            lines.append('regions (list one with ui_tree(root=id)):')
            lines += outline_lines(full, limit=12, top=top)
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


def _find_once(root, sel, memo=None, hidden=False):
    deep = hidden or sel.get('type', '').casefold().removesuffix('control') in DEEP_TYPES
    key = (root.NativeWindowHandle, deep, hidden)
    if memo is not None and key in memo:
        recs = memo[key]
    else:
        _, recs = scan(root, False, deep, hidden=hidden)
        if memo is not None:
            memo[key] = recs
    hit = match(recs, sel)
    if hit or deep:
        return hit
    dkey = (root.NativeWindowHandle, 'deep-fallback', hidden)
    if memo is not None and dkey in memo:
        drecs = memo[dkey]
    else:
        _, drecs = scan(root, False, True, budget=1.5, hidden=hidden)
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


def find_any(sels, timeout=2.0, hidden=False):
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
                hit = _find_once(root, sel, memo, hidden)
                if not hit and sel.get('window', 'focused') == 'focused':
                    for other in sibling_windows(root):
                        hit = _find_once(other, sel, memo, hidden)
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


def control_for(target, hidden=False):
    a = auto()
    alts = as_alternatives(target)
    if alts:
        rec = find_any(alts, hidden=hidden)
        return a.Control.CreateControlFromElement(registry.get(rec.id).control), rec
    e = registry.get(target)
    try:
        c = a.Control.CreateControlFromElement(e.control)
        if tuple(c.GetRuntimeId()) == tuple(e.rec.runtime):
            return c, e.rec
    except Exception:
        pass
    _, recs = scan(resolve_window(str(e.window)), False, deep=hidden, hidden=hidden)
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
    """Restore and focus a title substring, decimal/hex handle or "pid:N"."""
    if not isinstance(title, str) or not title.strip():
        raise UIError('title must be a non-empty title substring, handle or "pid:N"')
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
