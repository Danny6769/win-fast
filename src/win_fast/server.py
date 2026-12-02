from pathlib import PureWindowsPath
from urllib.parse import urlsplit

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.utilities.types import Image
from mcp.types import ToolAnnotations

from . import actions, cursor, layout, macros, overlay, uia
from .uia import UIError

INSTRUCTIONS = """Fast Windows desktop control. Work in as few calls as possible:
1. If the task sounds repetitive, call macro_list first and prefer macro_run.
2. Call ui_tree only when you do not know the target elements yet.
3. Plan the whole sequence, then send it in ONE act call. Put wait_for steps inside act instead of separate calls; act returns the new window tree, so no extra ui_tree is needed.
4. Targets: element id from ui_tree, a selector {"name","type","aid","index","window"}, a LIST of selectors (first match wins, use it when names may differ between apps, themes or languages), or [x,y].
5. After a run step, use window "$new" to target exactly the window that step opened (not older windows with the same title).
6. Permission popups (notifications, location, camera) are auto-blocked and cookie banners are auto-rejected (only necessary cookies); such actions show up as 'auto:' lines. Do not add steps for them.
7. Mark steps that may legitimately not apply with "optional": true so the run continues.
8. When a step fails, act returns hints (similar element names, open dialogs, focus) and a screenshot of the window. Do NOT resend the plan: call act_resume(fix=[corrected step(s)]) and the remaining steps continue automatically.
9. When a sequence worked and may be repeated, pass record_as (and params) to act so it is stored as a macro.
10. Do not use sleep to wait for an app, page or dialog. click, type and invoke already wait up to 2 s for their target; for anything slower put a wait_for with a timeout in front. sleep is only for short animations, and a sleep above 1 s ends early once the screen stops changing.
11. Named windows are found instantly; prefer wait_for or the element list in the act result over a screenshot to check a result.
12. Several windows with the same title: call windows to see hwnd, pid, process and on/off-screen, then pass the hwnd or "pid:N" as window. "focused" never means win-fast's own dot or cursor.
13. Key names: modifiers+key such as ctrl+shift+s, plus, minus, zoomin, zoomout, zoomreset, f1-f24, num0-num9, or any single character (layout-aware). An unknown name returns the full list.
14. Dense window: when ui_tree is cut it lists regions; read one with ui_tree(root=id) or search with ui_tree(name=..., type=...) instead of raising max_items.
15. Text fields, check boxes, sliders and combo boxes: prefer {"set": value, "into": target}; it needs no focus, keyboard or mouse and works in background windows. Use type only where set is refused. {"scroll": target, "by": "down"} scrolls without the mouse; "by": "view" brings an off-screen list or tree item into view."""

mcp = MCPServer('win-fast', instructions=INSTRUCTIONS)
RO = ToolAnnotations(readOnlyHint=True)


_activity = ('working', 'Desktop wird vorbereitet', '')
_step_number = ''
_STEP_CAPTIONS = {
    'click': 'Klicke', 'dclick': 'Doppelklick', 'rclick': 'Rechtsklick',
    'invoke': 'Aktiviere', 'expand': 'Klappe auf', 'drag': 'Ziehe',
    'path': 'Zeichne eine Linie', 'key': 'Drücke', 'type': 'Tippe Text',
    'focus': 'Wechsle zu', 'run': 'Öffne', 'wait_for': 'Warte auf',
    'sleep': 'Warte auf die Anzeige',
    'set': 'Setze', 'scroll': 'Scrolle',
}


def _target(value):
    if isinstance(value, list):
        return next((name for item in value if (name := _target(item))), '')
    if isinstance(value, int) and not isinstance(value, bool):
        entry = uia.registry.entries.get(value)
        return uia.clean(entry.rec.name, 40) if entry else ''
    if isinstance(value, dict):
        name = value.get('name')
        return uia.clean(name, 40) if isinstance(name, str) else ''
    return ''


def _window_name(window):
    if not isinstance(window, str) or window in ('', 'focused', '$new') or window.isdigit():
        return ''
    return uia.clean(window, 40)


def _app_name(value):
    if not isinstance(value, str):
        return ''
    if value.startswith(('https://', 'http://')):
        try:
            return urlsplit(value).hostname or ''
        except ValueError:
            return ''
    if '://' in value:
        return value.split('://', 1)[0]
    return uia.clean(PureWindowsPath(value).name, 40)


def _activity_state(mode, label, target='', number=''):
    global _activity, _step_number
    _activity = (mode, label, target)
    _step_number = number
    overlay.state(mode, f'{number}{label}')


def _progress(n, total, op, step):
    label = _STEP_CAPTIONS[op]
    value = step[op]
    if op == 'run':
        target = _app_name(value)
    elif op == 'focus':
        target = _window_name(value)
    elif op == 'key':
        target = uia.clean(value, 24)
    else:
        target = _target(step.get('into') if op in ('type', 'set') else value)
    if op == 'wait_for':
        target = target or 'Fenster oder Element'
    if target:
        label += f': {target}' if op in ('type', 'click', 'rclick', 'dclick', 'drag') else f' {target}'
    mode = 'waiting' if op in ('wait_for', 'sleep') else 'working'
    _activity_state(mode, label, target, f'{n}/{total} · ' if total > 1 else '')


def _waiting(flag):
    mode, label, target = _activity
    if mode == 'waiting':
        return
    waiting = f'Warte auf {target}' if target else 'Warte auf Windows'
    overlay.state('waiting' if flag else mode, f'{_step_number}{waiting if flag else label}')


actions.PROGRESS = _progress
uia.ON_WAIT = _waiting


def _failed(result):
    text = result[0] if isinstance(result, list) and result else result
    if not isinstance(text, str) or not text.splitlines():
        return False
    return text.startswith(('error:', 'timeout')) or ' failed:' in text or ': failed' in text.splitlines()[0]


def ui(label, fn, *a, mode='working', target='', **k):
    def work():
        _activity_state(mode, label, target)
        result = None
        failed = False
        try:
            result = fn(*a, **k)
            return result
        except Exception:
            failed = True
            raise
        finally:
            cursor.hide()
            if failed or _failed(result):
                overlay.state('error', f'{_step_number}Fehler: {_activity[1]}')
                overlay.hide(1.8)
            else:
                overlay.hide(0.5)

    return uia.on_ui_thread(work)


@mcp.tool(annotations=RO, structured_output=False)
def ui_tree(window: str = 'focused', interactive_only: bool = True, max_items: int = 150,
            root: int | dict | list[dict] | None = None, name: str = '', type: str = '', outline: bool = False) -> str:
    """List ONE window (focused, title or handle), or a subtree via root=id/selector/selector list; name filters by substring, type by control type, outline shows regions.
    Lines: id|type|name|x,y[|v=value][|on/off][|open/closed][|sel][|focus][|disabled]; cells of list rows and scrollbar buttons are hidden unless you list the row with root=id."""
    title = _window_name(window)
    return ui(f'Lese {title}' if title else 'Lese Fenster', uia.ui_tree,
              window, interactive_only, max_items, root, name, type, outline, target=title)


def _with_shot(text, ok, shot):
    if ok or not shot:
        return text
    try:
        cursor.clear()
        data, note = uia.screenshot('focused')
        return [text + '\n' + note, Image(data=data, format='jpeg')]
    except Exception as exc:
        return text + f'\nscreenshot unavailable: {exc}'


PENDING = {}


def _remember(steps, fail_pos, start_no, record_as, params, recorded, warnings, lines):
    PENDING.clear()
    if fail_pos is None:
        return
    rest = steps[fail_pos:]
    PENDING.update(steps=rest, no=start_no + fail_pos, record_as=record_as, params=params,
                   recorded=recorded, warnings=warnings)
    lines.append(f'resume: act_resume() retries step {start_no + fail_pos}; act_resume(fix=[...]) replaces it; '
                 f'act_resume(fix=[]) skips it. {len(rest) - 1} later steps are kept and run afterwards.')


def _finish(ok, lines, record_as, params, recorded, warnings, tree_after, shot):
    if record_as:
        if ok:
            try:
                if params:
                    recorded = _parametrize(recorded, params)
                lines.append(macros.save(record_as, recorded, 'recorded from act', list(params or {})))
                lines.append(macros.show(recorded))
                lines += ['warning: ' + w for w in warnings]
            except UIError as exc:
                lines.append(f'macro {record_as} not saved: {exc}')
        else:
            lines.append(f'macro {record_as} not yet saved; it will be saved when act_resume completes the run')
    if tree_after and ok:
        try:
            _activity_state('working', 'Prüfe das aktuelle Fenster')
            lines.append(uia.ui_tree())
        except UIError as exc:
            lines.append(f'tree unavailable: {exc}')
    return _with_shot('\n'.join(lines), ok, shot)


def _act(steps, window, tree_after, record_as, params, shot=True):
    ok, lines, recorded, warnings, fail_pos = actions.run_steps(steps, window, record=bool(record_as))
    _remember(steps, fail_pos, 1, record_as, params, recorded, warnings, lines)
    return _finish(ok, lines, record_as, params, recorded, warnings, tree_after, shot)


def _resume(fix, tree_after, shot):
    if not PENDING:
        raise UIError('nothing to resume; the last act did not fail')
    p = dict(PENDING)
    if fix is not None and not isinstance(fix, list):
        raise UIError('fix must be a list of steps (empty list skips the failed step)')
    steps = (list(fix) if fix is not None else p['steps'][:1]) + p['steps'][1:]
    if not steps:
        PENDING.clear()
        return 'nothing left to run'
    ok, lines, recorded, warnings, fail_pos = actions.run_steps(steps, record=bool(p['record_as']), start_no=p['no'])
    recorded = p['recorded'] + recorded
    warnings = p['warnings'] + warnings
    _remember(steps, fail_pos, p['no'], p['record_as'], p['params'], recorded, warnings, lines)
    return _finish(ok, lines, p['record_as'], p['params'], recorded, warnings, tree_after, shot)


def _parametrize(steps, params):
    if not isinstance(params, dict):
        raise UIError('params for record_as must map param name -> literal text to replace')
    def sub(o):
        if isinstance(o, str):
            for name, literal in params.items():
                if literal:
                    o = o.replace(str(literal), '{' + name + '}')
            return o
        if isinstance(o, list):
            return [sub(v) for v in o]
        if isinstance(o, dict):
            return {k: sub(v) for k, v in o.items()}
        return o
    return sub(steps)


@mcp.tool(structured_output=False)
def act(steps: list[dict], window: str = 'focused', tree_after: bool = True,
        record_as: str = '', params: dict[str, str] | None = None, screenshot_on_fail: bool = True):
    """Run many steps in ONE call, stopping at the first failure (steps with "optional": true are skipped instead). Steps:
{"click"|"dclick"|"rclick": target} (clicks use the agent's own drawn cursor without moving the user's mouse; "real": true forces the real mouse, restored afterwards unless "stay": true), {"drag": target, "to": target} (real mouse drag and drop, restored afterwards unless "stay": true; "background": true uses window messages without moving the user's mouse), {"path": [[x,y],[x,y],...], "step": 6} (freehand line in ONE stroke: press at the first point, move through all points, release at the last; "smooth": true turns a few points into a curve, "closed": true returns to the start; "background": true uses window messages; use it to draw or trace shapes, never a chain of drag steps), {"invoke": target} (UIA patterns with message-click fallback; "real": true forces the real mouse), {"expand": target} (open a dropdown/split button without triggering it), {"type": "text", "into": target, "clear": true},
{"key": "ctrl+s"}, {"wait_for": {"name": "...", "type": "Button", "timeout": 5, "window": "..."}} (use this to wait for loading), {"sleep": 0.5} (short animations only), {"focus": "title"},
{"run": "notepad", "args": "..."} (app, file or URI; afterwards window "$new" means the window it opened).
{"set": value, "into": target} (text, bool or number via UIA without focus, keyboard or mouse; prefer over type).
{"scroll": target, "by": "down", "amount": 1} (up/down/left/right, top/bottom or view; 1..20 pages, UIA with wheel fallback; view finds off-screen elements).
Keys: modifiers+key (e.g. ctrl+s), any single character, or zoomin/zoomout/zoomreset.
target = id from ui_tree | selector {"name","type","aid","index","window"} | list of selectors (first match wins) | [x,y].
wait_for also takes a list of {name,type,window,timeout} (first that appears wins).
record_as="name" saves the successful sequence as a macro (ids become selectors); params={"file": "report.pdf"} turns that literal into {file}.
On success returns one line per step plus the window tree. On failure returns the step lines, hints (similar names, dialogs, focus) and a screenshot."""
    title = _window_name(window)
    return ui(f'Wechsle zu {title}' if title else 'Starte Desktop-Schritte',
              _act, steps, window, tree_after, record_as, params, screenshot_on_fail, target=title)


@mcp.tool(structured_output=False)
def act_resume(fix: list[dict] | None = None, tree_after: bool = True, screenshot_on_fail: bool = True):
    """Continue the last failed act without resending the whole plan. No fix: retry the failed step. fix=[steps]: run these instead of the failed step. fix=[]: skip it. All later steps of the original plan run afterwards; a pending record_as macro is saved when the run completes."""
    return ui('Setze Desktop-Schritte fort', _resume, fix, tree_after, screenshot_on_fail)


@mcp.tool(structured_output=False)
def invoke(target: int | dict | list[dict]) -> str:
    """Activate an element with the agent's own drawn cursor without moving the user's mouse (UIA patterns, then window messages). target: id or selector; use act with "real": true to force the real mouse."""
    def run():
        actions.check_target(target, allow_point=False)
        return 'ok ' + actions.invoke(target)
    name = _target(target)
    return ui(f'Aktiviere {name}' if name else 'Aktiviere Element', run, target=name)


@mcp.tool(annotations=RO, structured_output=False)
def wait_for(name: str = '', type: str = '', window: str = 'focused', timeout: float = 5.0) -> str:
    """Wait (100 ms polling) until an element with this name substring and/or control type exists; returns its line or "timeout after Xs"."""
    target = uia.clean(name, 40) or _window_name(window) or 'Fenster oder Element'
    return ui(f'Warte auf {target}', uia.wait_for, name, type, window, timeout, mode='waiting', target=target)


@mcp.tool(structured_output=False)
def focus_window(title: str = '', window: str = '') -> str:
    """Restore and focus a title substring, decimal/hex window handle or "pid:N" (title or window)."""
    title = title or window
    return ui(f'Wechsle zu {_window_name(title) or "Fenster"}', uia.focus_window, title)


@mcp.tool(structured_output=False)
def tidy(keep: list[str], close_opened: bool = True) -> str:
    """End of a task: close the windows that act "run" opened during the last 20 minutes and that are not in keep (never windows the user had open; a window that asks to save stays open), then arrange the keep windows: one is maximized, two side by side, three as one left and two stacked right, more in a grid. keep: the windows that show the result, in order left to right (title substring, hwnd or "pid:N"); [] only closes."""
    return ui('Räume auf', layout.tidy, keep, close_opened)


@mcp.tool(annotations=RO, structured_output=False)
def windows(filter: str = '') -> str:
    """List visible top-level windows: hwnd|pid|process exe name|title|on/off-screen[|focused]. Filter by title or exe substring (case-insensitive). Pass hwnd or "pid:N" as window to every tool."""
    return uia.on_ui_thread(uia.windows, filter)


@mcp.tool(annotations=RO, structured_output=False)
def macro_list() -> str:
    """List saved macros: name(params) - description - steps. Check this first for repetitive tasks."""
    return ui('Lese Makros', macros.listing)


@mcp.tool(structured_output=False)
def macro_run(name: str, args: dict[str, str] | None = None, tree_after: bool = False):
    """Run a saved macro in one call without model round-trips. args fills its {params}. On failure returns hints and a screenshot."""
    def run():
        steps = macros.expand(name, args)
        ok, lines, _, _, _ = actions.run_steps(steps, allow_id=False)
        lines.insert(0, f'macro {name}: ' + ('ok' if ok else 'failed'))
        if tree_after and ok:
            lines.append(uia.ui_tree())
        return _with_shot('\n'.join(lines), ok, True)
    return ui(f'Makro: {uia.clean(name, 40)}', run)


@mcp.tool(annotations=RO, structured_output=False)
def screenshot(window: str = 'focused', max_width: int = 1280):
    """JPEG screenshot of ONE window (default the foreground window), downscaled to max_width. Use it when the element list is not enough."""
    def run():
        cursor.clear()
        data, note = uia.screenshot(window, max_width)
        return [note, Image(data=data, format='jpeg')]
    target = _window_name(window)
    return ui(f'Bildschirmfoto: {target}' if target else 'Mache ein Bildschirmfoto', run, target=target)


@mcp.tool(structured_output=False)
def macro_save(name: str, steps: list[dict], description: str = '', params: list[str] | None = None) -> str:
    """Save a step list as a macro. Use selectors or [x,y], not ids. Strings may contain {param} placeholders listed in params."""
    return ui(f'Speichere Makro: {uia.clean(name, 40)}', macros.save, name, steps, description, params)


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True), structured_output=False)
def macro_delete(name: str) -> str:
    """Delete a saved macro."""
    return ui(f'Lösche Makro: {uia.clean(name, 40)}', macros.delete, name)


def main():
    mcp.run(transport='stdio')


if __name__ == '__main__':
    main()
