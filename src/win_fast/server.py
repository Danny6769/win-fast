from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.utilities.types import Image
from mcp.types import ToolAnnotations

from . import actions, cursor, macros, overlay, uia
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
11. Named windows are found instantly; prefer wait_for or the element list in the act result over a screenshot to check a result."""

mcp = MCPServer('win-fast', instructions=INSTRUCTIONS)
RO = ToolAnnotations(readOnlyHint=True)


WAIT_OPS = frozenset({'wait_for', 'sleep', 'run'})


def _progress(n, total, op):
    overlay.state('waiting' if op in WAIT_OPS else 'working')


def _waiting(flag):
    overlay.state('waiting' if flag else 'working')


actions.PROGRESS = _progress
uia.ON_WAIT = _waiting


def _failed(result):
    text = result[0] if isinstance(result, list) and result else result
    if not isinstance(text, str):
        return False
    return text.startswith('error:') or ' failed:' in text or ': failed' in text.splitlines()[0]


def ui(fn, *a, **k):
    overlay.state('working')
    result = None
    try:
        result = uia.on_ui_thread(fn, *a, **k)
        return result
    finally:
        cursor.hide()
        if _failed(result):
            overlay.state('error')
            overlay.hide(1.8)
        else:
            overlay.hide(0.5)

@mcp.tool(annotations=RO, structured_output=False)
def ui_tree(window: str = 'focused', interactive_only: bool = True, max_items: int = 150) -> str:
    """Compact element list of ONE window: lines id|type|name|x,y[|v=value][|on/off][|focus]. window: "focused", a title substring or a handle."""
    return ui(uia.ui_tree, window, interactive_only, max_items)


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
{"click"|"dclick"|"rclick": target} (the user's mouse pointer returns to where it was; add "stay": true to leave it on the target, e.g. for hover menus), {"drag": target, "to": target} (press at the first, move, release at the second: sliders, moving or resizing things, drag and drop, selecting; pointer returns too), {"path": [[x,y],[x,y],...], "step": 6} (freehand line in ONE stroke: press at the first point, move through all points, release at the last; "smooth": true turns a few points into a curve, "closed": true returns to the start; use it to draw or trace shapes, never a chain of drag steps), {"invoke": target} (no mouse), {"expand": target} (open a dropdown/split button without triggering it), {"type": "text", "into": target, "clear": true},
{"key": "ctrl+s"}, {"wait_for": {"name": "...", "type": "Button", "timeout": 5, "window": "..."}} (use this to wait for loading), {"sleep": 0.5} (short animations only), {"focus": "title"},
{"run": "notepad", "args": "..."} (app, file or URI; afterwards window "$new" means the window it opened).
target = id from ui_tree | selector {"name","type","aid","index","window"} | list of selectors (first match wins) | [x,y].
wait_for also takes a list of {name,type,window,timeout} (first that appears wins).
record_as="name" saves the successful sequence as a macro (ids become selectors); params={"file": "report.pdf"} turns that literal into {file}.
On success returns one line per step plus the window tree. On failure returns the step lines, hints (similar names, dialogs, focus) and a screenshot."""
    return ui(_act, steps, window, tree_after, record_as, params, screenshot_on_fail)


@mcp.tool(structured_output=False)
def act_resume(fix: list[dict] | None = None, tree_after: bool = True, screenshot_on_fail: bool = True):
    """Continue the last failed act without resending the whole plan. No fix: retry the failed step. fix=[steps]: run these instead of the failed step. fix=[]: skip it. All later steps of the original plan run afterwards; a pending record_as macro is saved when the run completes."""
    return ui(_resume, fix, tree_after, screenshot_on_fail)


@mcp.tool(structured_output=False)
def invoke(target: int | dict | list[dict]) -> str:
    """Activate an element without the mouse (Invoke/Toggle/Select/Expand, falls back to a click). target: id or selector."""
    def run():
        actions.check_target(target, allow_point=False)
        return 'ok ' + actions.invoke(target)
    return ui(run)


@mcp.tool(annotations=RO, structured_output=False)
def wait_for(name: str = '', type: str = '', window: str = 'focused', timeout: float = 5.0) -> str:
    """Wait (100 ms polling) until an element with this name substring and/or control type exists; returns its line or "timeout after Xs"."""
    return ui(uia.wait_for, name, type, window, timeout)


@mcp.tool(structured_output=False)
def focus_window(title: str) -> str:
    """Restore and focus the first top-level window whose title contains this text."""
    return ui(uia.focus_window, title)


@mcp.tool(annotations=RO, structured_output=False)
def macro_list() -> str:
    """List saved macros: name(params) - description - steps. Check this first for repetitive tasks."""
    return ui(macros.listing)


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
    return ui(run)


@mcp.tool(annotations=RO, structured_output=False)
def screenshot(window: str = 'focused', max_width: int = 1280):
    """JPEG screenshot of ONE window (default the foreground window), downscaled to max_width. Use it when the element list is not enough."""
    def run():
        cursor.clear()
        data, note = uia.screenshot(window, max_width)
        return [note, Image(data=data, format='jpeg')]
    return ui(run)


@mcp.tool(structured_output=False)
def macro_save(name: str, steps: list[dict], description: str = '', params: list[str] | None = None) -> str:
    """Save a step list as a macro. Use selectors or [x,y], not ids. Strings may contain {param} placeholders listed in params."""
    return ui(macros.save, name, steps, description, params)


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True), structured_output=False)
def macro_delete(name: str) -> str:
    """Delete a saved macro."""
    return ui(macros.delete, name)


def main():
    mcp.run(transport='stdio')


if __name__ == '__main__':
    main()
