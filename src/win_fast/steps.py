import json
import re
import shlex
from collections import namedtuple
from pathlib import PureWindowsPath
from urllib.parse import urlsplit

from .progress import status_text

Step = namedtuple('Step', 'icon text image where alert', defaults=(None, '', False))

THINK = Step('think', 'denkt nach')
RESOLVE = None
SERVER_ICONS = (('Klicke', 'click'), ('Doppelklick', 'click'), ('Rechtsklick', 'click'), ('Aktiviere', 'click'),
                ('Klappe', 'click'), ('Ziehe', 'click'), ('Zeichne', 'click'), ('Scrolle', 'click'),
                ('Drücke', 'key'), ('Tippe', 'type'), ('Setze', 'type'), ('Wechsle', 'window'), ('Räume', 'window'), ('Öffne', 'run'),
                ('Warte', 'wait'))
ACT_OPS = ('click', 'dclick', 'rclick', 'drag', 'path', 'scroll', 'invoke', 'expand', 'type', 'set', 'key',
           'wait_for', 'sleep', 'focus', 'run')
ACT_ICONS = {'type': 'type', 'set': 'type', 'key': 'key', 'wait_for': 'wait', 'sleep': 'wait', 'focus': 'window',
             'run': 'run'}
ACT_VERBS = {'click': 'klickt', 'dclick': 'doppelklickt', 'rclick': 'Rechtsklick auf', 'drag': 'zieht',
             'path': 'zeichnet', 'scroll': 'scrollt', 'invoke': 'drückt', 'expand': 'klappt auf', 'type': 'tippt',
             'set': 'setzt', 'key': 'Taste', 'wait_for': 'wartet auf', 'sleep': 'wartet', 'focus': 'holt nach vorn:',
             'run': 'öffnet'}
WAITS = {'TaskOutput', 'BashOutput', 'Monitor', 'Wait', 'wait'}
APPS = {'mspaint': 'Paint', 'notepad': 'Editor', 'calc': 'Rechner', 'calculator': 'Rechner', 'explorer': 'Explorer',
        'code': 'VS Code', 'chrome': 'Chrome', 'msedge': 'Edge', 'firefox': 'Firefox', 'aurum': 'Aurum',
        'devenv': 'Visual Studio', 'rider64': 'Rider', 'winword': 'Word', 'excel': 'Excel', 'powerpnt': 'PowerPoint',
        'outlook': 'Outlook', 'onenote': 'OneNote', 'cmd': 'Eingabeaufforderung', 'wt': 'Terminal',
        'powershell': 'PowerShell', 'pwsh': 'PowerShell', 'spotify': 'Spotify', 'discord': 'Discord',
        'steam': 'Steam', 'obs64': 'OBS', 'blender': 'Blender', 'robloxstudiobeta': 'Roblox Studio',
        'mathcadprime': 'Mathcad', 'taskmgr': 'Task-Manager', 'control': 'Systemsteuerung',
        'snippingtool': 'Snipping Tool', 'ms-settings:': 'Einstellungen', 'packettracer': 'Packet Tracer',
        'mysqlworkbench': 'MySQL Workbench'}
CODE = {'.py', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.cs', '.java', '.c', '.cpp', '.h', '.hpp', '.go', '.rs',
        '.rb', '.php', '.html', '.css', '.scss', '.sql', '.ps1', '.bat', '.cmd', '.sh', '.lua', '.luau', '.kt',
        '.swift', '.vue', '.svelte', '.xaml', '.csproj', '.sln'}
FAILED = re.compile(r'(?im)^(?:step \d+ failed: |macro .{1,60}: failed)(.*)$')
OPEN = ('start-process', 'start', 'saps', 'invoke-item', 'ii', 'explorer')
VALUE_FLAGS = ('-argumentlist', '-workingdirectory', '-verb', '-windowstyle', '-itemtype', '-destination', '-name',
               '-encoding', '-value', '-filter', '-include', '-exclude', '-pattern')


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


def app_name(value):
    text = str(value or '').strip().strip('"\'')
    if not text:
        return ''
    if text.lower().startswith(('http://', 'https://', 'www.')):
        return host(text if '://' in text else 'https://' + text)
    if text.lower() in APPS:
        return APPS[text.lower()]
    path = PureWindowsPath(text)
    stem, suffix = path.stem, path.suffix.lower()
    if suffix in ('', '.exe', '.lnk', '.msc'):
        return APPS.get(stem.lower(), short(stem, 30))
    return short(path.name, 40)


def is_code(path):
    return PureWindowsPath(str(path or '')).suffix.lower() in CODE


def _words(command):
    try:
        return shlex.split(command, posix=False)
    except ValueError:
        return command.split()


def _args(words):
    out, skip = [], False
    for word in words:
        low = word.lower()
        if skip:
            skip = False
            continue
        if low in VALUE_FLAGS:
            skip = True
            continue
        if low.startswith('-') or low in ('/b', '/min', '/max', '/wait'):
            continue
        out.append(word.strip('"\''))
    return [w for w in out if w]


def command_step(command, description=''):
    command = ' '.join(str(command or '').split())
    first = re.split(r'\s*(?:;|&&|\|\||\|)\s*', command)[0] if command else ''
    words = _words(first)
    head = PureWindowsPath(words[0].strip('"\'').lower()).stem if words else ''
    rest = _args(words[1:])
    joined = command.lower()
    if head in OPEN and rest:
        return Step('run', f'öffnet {app_name(rest[0])}')
    if head == '&' and rest:
        return Step('run', f'öffnet {app_name(rest[0])}')
    if re.search(r'\bpytest\b|\b(npm|pnpm|yarn) (run )?test\b|\bdotnet test\b|\bcargo test\b', joined):
        return Step('run', 'testet')
    if head == 'git' and rest:
        verb = {'commit': 'committet', 'push': 'lädt auf GitHub hoch', 'pull': 'holt den neuesten Stand',
                'clone': 'lädt ein Repo herunter', 'checkout': 'wechselt den Zweig', 'switch': 'wechselt den Zweig',
                'add': 'merkt Dateien vor', 'merge': 'führt Zweige zusammen'}.get(rest[0].lower(), 'prüft Git')
        return Step('run', verb)
    if re.search(r'\b(pip|npm|pnpm|yarn|winget|choco) (install|add|i)\b|\buv (add|pip install)\b', joined):
        names = [w for w in rest if w.lower() not in ('install', 'add', 'i', 'pip', '-m')]
        return Step('run', f'installiert {short(names[0], 30)}' if names else 'installiert')
    if re.search(r'\b(npm|pnpm|yarn) run build\b|\bdotnet build\b|\bmsbuild\b|\bcargo build\b', joined):
        return Step('run', 'baut das Projekt')
    if head in ('python', 'python3', 'py', 'pythonw', 'node', 'deno', 'bun', 'dotnet') and words[1:]:
        raw = [w.strip('"\'') for w in words[1:]]
        if raw[0] == '-m' and len(raw) > 1:
            return Step('run', f'führt {short(raw[1], 30)} aus')
        if raw[0] == '-c':
            return Step('run', 'führt Python aus')
        if raw[0] == 'run':
            return Step('run', 'startet das Projekt')
        script = next((w for w in raw if not w.startswith('-')), '')
        return Step('run', f'führt {file_name(script)} aus' if script else 'führt ein Skript aus')
    if head in ('remove-item', 'rm', 'del', 'rmdir', 'rd', 'erase', 'ri') and rest:
        return Step('edit', f'löscht {file_name(rest[0])}')
    if head in ('copy-item', 'cp', 'copy', 'cpi', 'robocopy', 'xcopy') and rest:
        return Step('edit', f'kopiert {file_name(rest[0])}')
    if head in ('move-item', 'mv', 'move', 'mi', 'rename-item', 'ren') and rest:
        return Step('edit', f'verschiebt {file_name(rest[0])}')
    if head in ('mkdir', 'md') or (head == 'new-item' and 'directory' in joined):
        return Step('edit', f'legt Ordner an {file_name(rest[0]) if rest else ""}'.strip())
    if head in ('set-content', 'add-content', 'out-file', 'new-item') and rest:
        return Step('edit', f'schreibt {"Code · " if is_code(rest[0]) else ""}{file_name(rest[0])}')
    if head in ('get-content', 'cat', 'type', 'gc', 'head', 'tail', 'more') and rest:
        return Step('read', f'liest {file_name(rest[0])}')
    if head in ('stop-process', 'taskkill', 'kill', 'spps'):
        low = [w.lower() for w in words]
        name = words[low.index('-name') + 1].strip('"\'') if '-name' in low[:-1] else ''
        name = name or next((w for w in rest if not w.isdigit() and not w.startswith('/')), '')
        return Step('run', f'beendet {app_name(name)}' if name else 'beendet ein Programm')
    if head in ('get-process', 'tasklist', 'ps', 'gps'):
        return Step('read', 'schaut, was läuft')
    if head in ('curl', 'wget', 'invoke-webrequest', 'iwr', 'invoke-restmethod', 'irm') and rest:
        return Step('web', f'lädt {host(next((w for w in rest if "://" in w), rest[0]))}')
    if head in ('get-childitem', 'ls', 'dir', 'gci'):
        return Step('read', f'schaut in {file_name(rest[0])}' if rest else 'schaut in den Ordner')
    if head in ('select-string', 'grep', 'rg', 'findstr', 'sls'):
        return Step('search', 'durchsucht Dateien')
    return Step('run', f'Befehl: {short(description or command, 90)}')


def result_text(content):
    if isinstance(content, list):
        return '\n'.join(str(b.get('text') or '') for b in content if isinstance(b, dict))
    return str(content or '')


def failure(content):
    match = FAILED.search(result_text(content))
    return short(match.group(1).strip() or match.group(0), 70) if match else ''


def failed_step(reason):
    return Step('error', f'klappt nicht: {short(reason or "Fehler", 70)}', alert=True)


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
    return Step(icon, f'{label} · {where}' if where else label, None, where, state == 'error')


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
        detail = app_name(value)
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
        step = act_step(args.get('fix'), '') if args.get('fix') else Step('run', 'den Schritt')
        return step._replace(text=f'versucht nochmal: {step.text}', alert=True)
    if tool == 'screenshot':
        return Step('image', 'macht einen Screenshot' + suffix, None, where)
    if tool == 'ui_tree':
        return Step('read', 'liest den Fensteraufbau' + suffix, None, where)
    if tool == 'focus_window':
        return Step('window', f'holt nach vorn: {window_label(args.get("title")) or "Fenster"}')
    if tool == 'windows':
        return Step('window', 'listet die Fenster')
    if tool == 'tidy':
        return Step('window', 'räumt auf und ordnet die Fenster')
    if tool == 'wait_for':
        name = target_name(args.get('name')) or target_name(args.get('type')) or 'Element'
        return Step('wait', f'wartet auf {name}{suffix}', None, where)
    if tool == 'invoke':
        return Step('click', f'drückt {target_name(args.get("target")) or "Element"}{suffix}', None, where)
    if tool == 'macro_run':
        return Step('run', f'führt Makro {short(args.get("name", ""), 30)} aus')
    if tool.startswith('macro'):
        return Step('tool', 'verwaltet Makros')
    return Step('tool', f'nutzt win-fast · {tool}')


def browser_step(tool, args):
    tool = tool.split('_', 1)[-1]
    url = args.get('url') or ''
    if tool == 'open':
        return Step('web', f'öffnet {host(url)} in Aurum' if url else 'öffnet Aurum')
    if tool == 'fetch':
        urls = args.get('urls') or ([url] if url else [])
        more = f' (+{len(urls) - 1})' if len(urls) > 1 else ''
        return Step('web', f'liest {host(urls[0])}{more}' if urls else 'liest Seiten')
    if tool == 'read':
        return Step('read', 'liest die Seite in Aurum')
    if tool == 'act':
        actions = args.get('actions') or args.get('steps') or [args]
        first = actions[0] if isinstance(actions, list) and actions and isinstance(actions[0], dict) else {}
        kind = str(first.get('action') or first.get('type') or '').lower()
        text = first.get('text') or first.get('value')
        if kind in ('type', 'fill') or (text and kind != 'click'):
            return Step('type', f'tippt „{short(text or "", 40)}“ in Aurum')
        name = target_name(first.get('name') or first.get('text') or first.get('selector') or first.get('target'))
        return Step('click', f'klickt {name} in Aurum' if name else 'klickt in Aurum')
    if tool == 'eval':
        return Step('read', 'liest Daten aus der Seite')
    if tool == 'screenshot':
        return Step('image', 'macht einen Screenshot von Aurum')
    if tool in ('tabs', 'tab', 'window', 'windows'):
        return Step('window', 'schaut die Aurum-Tabs an')
    return Step('web', f'nutzt Aurum · {short(tool, 20)}')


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
        return Step('window', f'öffnet {app_name(args.get("name", "")) or short(args.get("mode", ""), 30)}')
    if tool == 'PowerShell':
        return command_step(args.get('command', ''))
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
        if server in ('bolt', 'aurum'):
            return browser_step(tool, args)
        return Step('tool', f'nutzt {short(server, 24)} · {short(tool, 24)}')
    if name == 'Read':
        return Step('read', f'liest {file_name(args.get("file_path"))}'.strip())
    if name == 'Write':
        path = args.get('file_path')
        return Step('edit', f'schreibt {"Code · " if is_code(path) else ""}{file_name(path)}'.strip())
    if name in ('Edit', 'MultiEdit', 'NotebookEdit'):
        path = args.get('file_path') or args.get('notebook_path')
        return Step('edit', f'ändert {"Code · " if is_code(path) else ""}{file_name(path)}'.strip())
    if name == 'Glob':
        return Step('search', f'sucht Dateien {short(args.get("pattern", ""), 40)}'.strip())
    if name == 'Grep':
        return Step('search', f'durchsucht nach {short(args.get("pattern", ""), 40)}'.strip())
    if name in ('Bash', 'PowerShell'):
        return command_step(args.get('command', ''), args.get('description', ''))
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
        results = [b for b in blocks if isinstance(b, dict) and b.get('type') == 'tool_result']
        if not results:
            return None
        for block in results:
            reason = failure(block.get('content'))
            if reason or block.get('is_error'):
                lines = result_text(block.get('content')).strip().splitlines()
                return failed_step(reason or (lines[0] if lines else ''))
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


def codex_command(command):
    text = str(command or '').strip()
    match = re.match(r'^"?[^"]*?(?:pwsh|powershell)(?:\.exe)?"?\s+(?:-\w+\s+)*-Command\s+(.*)$', text, re.I | re.S)
    if match:
        text = match.group(1).strip()
        if len(text) > 1 and text[0] == text[-1] and text[0] in '"\'':
            text = text[1:-1]
    return text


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
        return command_step(codex_command(item.get('command', '')))
    if what == 'command_execution' and item.get('exit_code') not in (None, 0):
        lines = str(item.get('aggregated_output') or '').strip().splitlines()
        return failed_step(lines[-1] if lines else 'Befehl fehlgeschlagen')
    if what == 'mcp_tool_call':
        if started:
            return tool_step(f'mcp__{item.get("server", "")}__{item.get("tool", "")}', item.get('arguments'))
        result = item.get('result') or {}
        error = item.get('error')
        reason = failure(result.get('content'))
        if reason or error:
            return failed_step(reason or (error.get('message') if isinstance(error, dict) else str(error)))
        image = image_of(result.get('content'))
        return Step('image', 'schaut sich das Bild an', image) if image else THINK
    if what == 'web_search':
        return Step('web', f'sucht im Netz: {short(item.get("query", ""), 40)}'.rstrip(': '))
    if what == 'file_change':
        changes = item.get('changes') or []
        path = changes[0].get('path') if changes and isinstance(changes[0], dict) else ''
        return Step('edit', f'ändert {"Code · " if is_code(path) else ""}{file_name(path)}'.strip())
    if what == 'agent_message' and not started:
        status = status_text(item.get('text'))
        return Step('write', status or 'schreibt die Antwort')
    if what == 'todo_list' and started:
        return Step('tool', 'plant die Schritte')
    if what in ('command_execution', 'web_search', 'file_change') and not started:
        return THINK
    return None
