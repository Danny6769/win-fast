import json
from collections import namedtuple
from pathlib import PureWindowsPath
from urllib.parse import urlsplit

from .progress import status_text

Step = namedtuple('Step', 'icon text image where', defaults=(None, ''))

THINK = Step('think', 'denkt nach')
RESOLVE = None
SERVER_ICONS = (('Klicke', 'click'), ('Doppelklick', 'click'), ('Rechtsklick', 'click'), ('Aktiviere', 'click'),
                ('Klappe', 'click'), ('Ziehe', 'click'), ('Zeichne', 'click'), ('Scrolle', 'click'),
                ('Drücke', 'key'), ('Tippe', 'type'), ('Setze', 'type'), ('Wechsle', 'window'), ('Öffne', 'run'),
                ('Warte', 'wait'))
ACT_OPS = ('click', 'dclick', 'rclick', 'drag', 'path', 'scroll', 'invoke', 'expand', 'type', 'set', 'key',
           'wait_for', 'sleep', 'focus', 'run')
ACT_ICONS = {'type': 'type', 'set': 'type', 'key': 'key', 'wait_for': 'wait', 'sleep': 'wait', 'focus': 'window',
             'run': 'run'}
ACT_VERBS = {'click': 'klickt', 'dclick': 'doppelklickt', 'rclick': 'Rechtsklick auf', 'drag': 'zieht',
             'path': 'zeichnet', 'scroll': 'scrollt', 'invoke': 'drückt', 'expand': 'klappt auf', 'type': 'tippt',
             'set': 'setzt', 'key': 'Taste', 'wait_for': 'wartet auf', 'sleep': 'wartet', 'focus': 'holt nach vorn:',
             'run': 'startet'}
WAITS = {'TaskOutput', 'BashOutput', 'Monitor', 'Wait', 'wait'}


def short(value, limit=60):
    text = ' '.join(str(value).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def file_name(path):
    return short(PureWindowsPath(str(path)).name or path, 40) if path else ''


def host(url):
    try:
        return urlsplit(str(url)).hostname or short(url, 40)
    except ValueError:
        return short(url, 40)


def target_name(value):
    if isinstance(value, list):
        if len(value) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
            return f'{round(value[0])},{round(value[1])}'
        return next((name for item in value if (name := target_name(item))), '')
    if isinstance(value, dict):
        for key in ('name', 'aid', 'type'):
            if isinstance(value.get(key), str) and value[key].strip():
                return f'„{short(value[key], 40)}“'
        return ''
    if isinstance(value, int) and not isinstance(value, bool):
        return f'#{value}'
    if isinstance(value, str) and value.strip():
        return f'„{short(value, 40)}“'
    return ''


def window_label(window):
    if not isinstance(window, str) or window == '$new':
        return ''
    if RESOLVE:
        try:
            title = RESOLVE(window)
        except Exception:
            title = ''
        if title:
            return short(title, 40)
    if window in ('', 'focused'):
        return ''
    if window.isdigit():
        return f'hwnd {window}'
    return short(window, 40)


def server_step(state, label, where=''):
    label = short(label, 90)
    if state == 'error':
        icon = 'error'
    elif state == 'waiting':
        icon = 'wait'
    else:
        verb = label.split('·')[-1].strip()
        icon = next((icon for prefix, icon in SERVER_ICONS if verb.startswith(prefix)), 'click')
    return Step(icon, f'{label} · {where}' if where else label, None, where)


def act_step(steps, window=''):
    steps = [s for s in steps or [] if isinstance(s, dict)]
    if not steps:
        return Step('tool', 'win-fast Ablauf')
    first = steps[0]
    op = next((o for o in ACT_OPS if o in first), None)
    if op is None:
        return Step('tool', f'win-fast Ablauf, {len(steps)} Schritte')
    value = first[op]
    if op in ('type', 'set'):
        detail = f'„{short(value, 60)}“' if isinstance(value, str) else ''
        into = target_name(first.get('into'))
        detail += f' in {into}' if into else ''
    elif op == 'key':
        detail = short(value, 40)
    elif op == 'sleep':
        detail = f'{value} s'
    elif op == 'run':
        detail = host(value) if str(value).startswith(('http://', 'https://')) else file_name(value)
    elif op == 'focus':
        detail = window_label(value) if isinstance(value, str) else target_name(value)
    else:
        detail = target_name(value)
    text = ' '.join(part for part in (ACT_VERBS[op], detail) if part)
    where = '' if op in ('focus', 'run') else window_label(first.get('window') or window or 'focused')
    if where:
        text += f' · {where}'
    if len(steps) > 1:
        text += f' (+{len(steps) - 1})'
    return Step(ACT_ICONS.get(op, 'click'), text, None, where)


def win_fast_step(tool, args):
    where = window_label(args.get('window') or 'focused')
    suffix = f' · {where}' if where else ''
    if tool == 'act':
        return act_step(args.get('steps'), args.get('window', ''))
    if tool == 'act_resume':
        return act_step(args.get('fix'), '') if args.get('fix') else Step('run', 'setzt den Ablauf fort')
    if tool == 'screenshot':
        return Step('image', 'macht einen Screenshot' + suffix, None, where)
    if tool == 'ui_tree':
        return Step('read', 'liest den Fensteraufbau' + suffix, None, where)
    if tool == 'focus_window':
        return Step('window', f'holt nach vorn: {window_label(args.get("title")) or "Fenster"}')
    if tool == 'windows':
        return Step('window', 'listet die Fenster')
    if tool == 'wait_for':
        name = target_name(args.get('name')) or target_name(args.get('type')) or 'Element'
        return Step('wait', f'wartet auf {name}{suffix}', None, where)
    if tool == 'invoke':
        return Step('click', f'drückt {target_name(args.get("target")) or "Element"}{suffix}', None, where)
    if tool == 'macro_run':
        return Step('run', f'Makro {short(args.get("name", ""), 30)}')
    if tool.startswith('macro'):
        return Step('tool', 'verwaltet Makros')
    return Step('tool', f'nutzt win-fast · {tool}')


def windows_mcp_step(tool, args):
    if tool in ('Screenshot', 'Snapshot'):
        return Step('image', 'macht einen Screenshot')
    if tool in ('Click', 'Move', 'Scroll', 'MultiSelect'):
        return Step('click', {'Click': 'klickt', 'Move': 'bewegt die Maus', 'Scroll': 'scrollt'}.get(tool, 'wählt aus'))
    if tool == 'Type':
        return Step('type', f'tippt „{short(args.get("text", ""), 60)}“')
    if tool == 'Shortcut':
        return Step('key', f'Taste {short(args.get("shortcut", ""), 30)}')
    if tool == 'App':
        return Step('window', f'App {short(args.get("name", "") or args.get("mode", ""), 30)}')
    if tool == 'PowerShell':
        return Step('run', f'Befehl: {short(args.get("command", ""), 40)}')
    if tool == 'Wait':
        return Step('wait', 'wartet')
    return Step('tool', f'nutzt Windows-MCP · {tool}')


def tool_step(name, args):
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    args = args if isinstance(args, dict) else {}
    name = str(name or '')
    if name.startswith('mcp__'):
        parts = name.split('__', 2)
        server, tool = (parts[1], parts[2]) if len(parts) == 3 else (parts[-1], '')
        if server in ('win-fast', 'win_fast'):
            return win_fast_step(tool, args)
        if server == 'Windows-MCP':
            return windows_mcp_step(tool, args)
        return Step('tool', f'nutzt {short(server, 24)} · {short(tool, 24)}')
    if name == 'Read':
        return Step('read', f'liest {file_name(args.get("file_path"))}'.strip())
    if name == 'Write':
        return Step('edit', f'schreibt {file_name(args.get("file_path"))}'.strip())
    if name in ('Edit', 'MultiEdit', 'NotebookEdit'):
        return Step('edit', f'ändert {file_name(args.get("file_path") or args.get("notebook_path"))}'.strip())
    if name == 'Glob':
        return Step('search', f'sucht Dateien {short(args.get("pattern", ""), 40)}'.strip())
    if name == 'Grep':
        return Step('search', f'durchsucht nach {short(args.get("pattern", ""), 40)}'.strip())
    if name in ('Bash', 'PowerShell'):
        return Step('run', f'Befehl: {short(args.get("description") or args.get("command", ""), 90)}')
    if name == 'WebSearch':
        return Step('web', f'sucht im Netz: {short(args.get("query", ""), 40)}')
    if name == 'WebFetch':
        return Step('web', f'liest {host(args.get("url", ""))}')
    if name in ('Agent', 'Task'):
        return Step('agent', f'instruiert Agent: {short(args.get("description", ""), 40)}'.rstrip(': '))
    if name == 'SendMessage':
        return Step('chat', f'sendet an Chat {short(args.get("to", ""), 30)}'.strip())
    if name == 'ListAgents':
        return Step('chat', 'schaut, welche Chats laufen')
    if name in WAITS:
        return Step('wait', 'wartet auf Hintergrundauftrag')
    if name == 'TodoWrite':
        return Step('tool', 'plant die Schritte')
    if name == 'ToolSearch':
        return Step('tool', 'lädt Werkzeuge')
    if name == 'Skill':
        return Step('tool', f'nutzt Skill {short(args.get("skill", ""), 30)}'.strip())
    return Step('tool', f'nutzt {short(name, 40)}')


def image_of(blocks):
    for block in blocks if isinstance(blocks, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get('type') == 'image':
            source = block.get('source') or {}
            data = source.get('data') or block.get('data')
            if isinstance(data, str) and data:
                return data
        found = image_of(block.get('content'))
        if found:
            return found
    return None


def claude_step(event):
    kind = event.get('type')
    blocks = (event.get('message') or {}).get('content')
    if not isinstance(blocks, list):
        return None
    if kind == 'user':
        if not any(isinstance(b, dict) and b.get('type') == 'tool_result' for b in blocks):
            return None
        image = image_of(blocks)
        return Step('image', 'schaut sich das Bild an', image) if image else THINK
    if kind != 'assistant':
        return None
    step = None
    tools = any(isinstance(b, dict) and b.get('type') == 'tool_use' for b in blocks)
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get('type') == 'thinking':
            step = THINK
        elif block.get('type') == 'tool_use':
            step = tool_step(block.get('name'), block.get('input'))
        elif block.get('type') == 'text' and str(block.get('text') or '').strip():
            status = status_text(block.get('text'))
            step = Step('write', status) if status else Step('write', 'schreibt' if tools else 'schreibt die Antwort')
    return step


def codex_step(event):
    kind = event.get('type')
    if kind == 'turn.started':
        return THINK
    if kind not in ('item.started', 'item.completed'):
        return None
    item = event.get('item') or {}
    what = item.get('type')
    started = kind == 'item.started'
    if what == 'reasoning':
        return THINK
    if what == 'command_execution' and started:
        return Step('run', f'Befehl: {short(item.get("command", ""), 90)}')
    if what == 'mcp_tool_call':
        if started:
            return tool_step(f'mcp__{item.get("server", "")}__{item.get("tool", "")}', item.get('arguments'))
        image = image_of((item.get('result') or {}).get('content'))
        return Step('image', 'schaut sich das Bild an', image) if image else THINK
    if what == 'web_search':
        return Step('web', f'sucht im Netz: {short(item.get("query", ""), 40)}'.rstrip(': '))
    if what == 'file_change':
        changes = item.get('changes') or []
        path = changes[0].get('path') if changes and isinstance(changes[0], dict) else ''
        return Step('edit', f'ändert {file_name(path)}'.strip())
    if what == 'agent_message' and not started:
        status = status_text(item.get('text'))
        return Step('write', status or 'schreibt die Antwort')
    if what == 'todo_list' and started:
        return Step('tool', 'plant die Schritte')
    if what in ('command_execution', 'web_search', 'file_change') and not started:
        return THINK
    return None
