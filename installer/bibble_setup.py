import argparse
import ctypes
import json
import os
import re
import shutil
import subprocess
import secrets
import sys
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP = 'win-fast'
TASK = 'win-fast Bibble'
NO_WINDOW = 0x08000000
PYTHON = 'cpython-3.13-windows-x86_64-none'
UV_INSTALL = 'irm https://astral.sh/uv/install.ps1 | iex'


SPLASH = threading.Lock()


def close_splash():
    with SPLASH:
        try:
            import pyi_splash
            if pyi_splash.is_alive():
                pyi_splash.close()
        except Exception:
            pass


def log(text):
    try:
        with open(Path(tempfile.gettempdir()) / 'bibble-setup.log', 'a', encoding='utf-8') as out:
            out.write(time.strftime('%Y-%m-%d %H:%M:%S ') + text + '\n')
    except OSError:
        pass


def log_crash(kind, value, tb):
    import traceback
    log('absturz: ' + ''.join(traceback.format_exception(kind, value, tb)).strip())


def bundle_dir():
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))


def say(text=''):
    print(text, flush=True)


def step(n, total, text):
    say(f'\n[{n}/{total}] {text}')


def run(cmd, check=True, cwd=None, quiet=False):
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace',
                            creationflags=NO_WINDOW)
    if not quiet and result.stdout.strip():
        say('      ' + result.stdout.strip().splitlines()[-1])
    if check and result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-3:]
        raise RuntimeError(f'{cmd[0]} meldet einen Fehler: ' + ' | '.join(tail))
    return result


def find(name, extra=()):
    found = shutil.which(name)
    if found:
        return found
    for path in extra:
        if Path(path).exists():
            return str(path)
    return None


def home():
    return Path(os.environ.get('USERPROFILE', str(Path.home())))


def default_target():
    return Path(os.environ.get('LOCALAPPDATA', str(home() / 'AppData' / 'Local'))) / 'Programs' / APP


def extract(target):
    payload = bundle_dir() / 'payload.zip'
    if not payload.exists():
        raise RuntimeError('payload.zip fehlt im Setup')
    target.mkdir(parents=True, exist_ok=True)
    for old in ('src',):
        shutil.rmtree(target / old, ignore_errors=True)
    with zipfile.ZipFile(payload) as archive:
        archive.extractall(target)
    return len(zipfile.ZipFile(payload).namelist())


def ensure_uv():
    uv = find('uv', [home() / '.local' / 'bin' / 'uv.exe', home() / '.cargo' / 'bin' / 'uv.exe'])
    if uv:
        return uv
    say('      uv fehlt, wird installiert (astral.sh) ...')
    run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', UV_INSTALL], quiet=True)
    uv = find('uv', [home() / '.local' / 'bin' / 'uv.exe', home() / '.cargo' / 'bin' / 'uv.exe'])
    if not uv:
        raise RuntimeError('uv konnte nicht installiert werden')
    return uv


def server_exe(target):
    return target / '.venv' / 'Scripts' / 'win-fast.exe'


def server_python(target):
    return target / '.venv' / 'Scripts' / 'python.exe'


def stop_bibble(target):
    py = pythonw(target)
    if py.exists():
        subprocess.run([str(py), '-m', 'win_fast.dot', '--stop'], cwd=target, capture_output=True,
                       creationflags=NO_WINDOW)
        time.sleep(1.0)


def pythonw(target):
    return target / '.venv' / 'Scripts' / 'pythonw.exe'


def connect_claude(target):
    claude = find('claude', [home() / '.local' / 'bin' / 'claude.exe'])
    if not claude:
        return 'Claude Code nicht gefunden, übersprungen (Prompt in KI-Prompts.md)'
    run([claude, 'mcp', 'remove', '--scope', 'user', APP], check=False, quiet=True)
    run([claude, 'mcp', 'add', '--scope', 'user', APP, '--', str(server_python(target)), '-m', 'win_fast.server'],
        quiet=True)
    return 'Claude Code verbunden (win-fast als MCP-Server, für alle Projekte)'


def codex_block(target):
    path = str(server_python(target)).replace('\\', '/')
    return (f'[mcp_servers.{APP}]\ncommand = "{path}"\nargs = ["-m", "win_fast.server"]\n'
            'startup_timeout_sec = 60\ntool_timeout_sec = 300\n')


def merge_codex(text, block):
    pattern = re.compile(r'(?ms)^\[mcp_servers\.' + re.escape(APP) + r'\]\n.*?(?=^\[|\Z)')
    if pattern.search(text):
        return pattern.sub(block + '\n', text, count=1)
    return text.rstrip() + ('\n\n' if text.strip() else '') + block


def codex_app():
    root = Path(os.environ.get('LOCALAPPDATA', str(home() / 'AppData' / 'Local'))) / 'OpenAI' / 'Codex' / 'bin'
    return next(iter(root.glob('*/codex.exe')), None)


def has_codex():
    return bool(find('codex') or codex_app())


def has_claude():
    return bool(find('claude', [home() / '.local' / 'bin' / 'claude.exe']))


def connect_codex(target):
    config_dir = home() / '.codex'
    if not config_dir.exists() and not has_codex():
        return 'Codex nicht gefunden, übersprungen (Prompt in KI-Prompts.md)'
    config_dir.mkdir(exist_ok=True)
    config = config_dir / 'config.toml'
    text = config.read_text(encoding='utf-8') if config.exists() else ''
    if config.exists():
        shutil.copy2(config, config.with_name('config.toml.bak-win-fast'))
    config.write_text(merge_codex(text, codex_block(target)), encoding='utf-8')
    return 'Codex verbunden (~/.codex/config.toml, wirkt nach Neustart von Codex)'


def autostart(target):
    py, cwd = str(pythonw(target)), str(target)
    shortcut = Path(os.environ['APPDATA']) / 'Microsoft' / 'Windows' / 'Start Menu' / 'Programs' / 'Startup' / 'win-fast dot.lnk'
    script = (
        f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{shortcut}');"
        f"$s.TargetPath='{py}';$s.Arguments='-m win_fast.dot';$s.WorkingDirectory='{cwd}';$s.Save();"
        f"$a=New-ScheduledTaskAction -Execute '{py}' -Argument '-m win_fast.dot' -WorkingDirectory '{cwd}';"
        "$t=New-ScheduledTaskTrigger -AtLogOn -User \"$env:USERDOMAIN\\$env:USERNAME\";$t.Delay='PT20S';"
        "$p=New-ScheduledTaskPrincipal -UserId \"$env:USERDOMAIN\\$env:USERNAME\" -LogonType Interactive -RunLevel Limited;"
        "$x=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew;"
        f"Register-ScheduledTask -TaskName '{TASK}' -Action $a -Trigger $t -Principal $p -Settings $x -Force | Out-Null")
    run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', script], quiet=True)
    return 'Autostart eingerichtet (Autostart-Ordner und Aufgabe "win-fast Bibble")'


def start_bibble(target):
    py = pythonw(target)
    subprocess.run([str(py), '-m', 'win_fast.dot', '--stop'], cwd=target, capture_output=True, creationflags=NO_WINDOW)
    time.sleep(1.5)
    subprocess.Popen([str(py), '-m', 'win_fast.dot'], cwd=target, creationflags=NO_WINDOW | 0x00000008)
    return 'Bibble gestartet, Punkt unten rechts'


def prompts(target):
    template = (bundle_dir() / 'KI-Prompts.md').read_text(encoding='utf-8')
    text = template.replace('{SERVER}', str(server_exe(target))).replace('{SERVER_SLASH}',
                                                                         str(server_exe(target)).replace('\\', '/'))
    text = text.replace('{SERVER_JSON}', json.dumps(str(server_exe(target)))[1:-1])
    out = target / 'KI-Prompts.md'
    out.write_text(text, encoding='utf-8')
    return out


STEPS = ['Dateien entpacken', 'uv (Python-Paketmanager) prüfen',
         'Python-Umgebung einrichten (lädt beim ersten Mal Python und Pakete)', 'KIs verbinden', 'Autostart',
         'KI-Prompts schreiben', 'Bibble starten']
NEEDS_AI = 'Bibble braucht Claude Code oder Codex mit Anmeldung, danach startet er bei der nächsten Windows-Anmeldung.'


def install(target, connect=True, auto=True, start=True, on=lambda kind, n, text='': None):
    notes = []
    on('step', 1)
    on('info', 1, f'{extract(target)} Dateien')
    on('step', 2)
    uv = ensure_uv()
    on('info', 2, str(uv))
    on('step', 3)
    stop_bibble(target)
    sync = [uv, 'sync', '--no-dev', '--managed-python', '--python', PYTHON, '--directory', str(target)]
    result = run(sync, check=False, quiet=True)
    if result.returncode != 0:
        text = result.stderr or result.stdout or ''
        if 'os error 32' in text and server_exe(target).exists():
            run(sync + ['--no-install-project', '--inexact'], quiet=True)
            on('info', 3, 'win-fast läuft noch in einer KI-Sitzung, Pakete trotzdem aktualisiert')
        else:
            raise RuntimeError('uv meldet einen Fehler: ' + ' | '.join(text.strip().splitlines()[-3:]))
    if not server_exe(target).exists():
        raise RuntimeError('win-fast.exe wurde nicht erstellt')
    on('info', 3, 'fertig')
    on('step', 4)
    if not connect:
        on('skip', 4)
    else:
        for link in (connect_claude, connect_codex):
            try:
                on('info', 4, link(target))
            except Exception as exc:
                notes.append(f'{link.__name__}: {exc}')
                on('info', 4, f'Problem: {exc}')
    on('step', 5)
    on('skip', 5) if not auto else on('info', 5, autostart(target))
    on('step', 6)
    on('info', 6, str(prompts(target)))
    on('step', 7)
    if not start:
        on('skip', 7)
    elif not (has_claude() or has_codex()):
        notes.append(NEEDS_AI)
        on('skip', 7, 'Claude Code oder Codex fehlt')
    else:
        on('info', 7, start_bibble(target) + ('' if has_claude() else ', mit Codex'))
    if connect and has_codex():
        notes.append('Codex einmal neu starten, damit win-fast dort erscheint.')
    return notes


def console(argv_yes, target, args):
    say('Bibble / win-fast Setup')
    say('=======================')
    say(f'Ziel: {target}')
    say('Das Setup installiert win-fast (schnelle Windows-Steuerung für KIs) und Bibble (den Punkt am Desktop).')
    if not argv_yes:
        answer = input('\nJetzt installieren? [J/n] ').strip().lower()
        if answer not in ('', 'j', 'ja', 'y', 'yes'):
            say('Abgebrochen.')
            return 1

    def on(kind, n, text=''):
        if kind == 'step':
            step(n, len(STEPS), STEPS[n - 1])
        elif kind == 'skip':
            say('      übersprungen' + (f': {text}' if text else ''))
        elif text:
            say('      ' + text)

    try:
        notes = install(target, not args.no_connect, not args.no_autostart, not args.no_start, on)
    except Exception as exc:
        say(f'\nFehler: {exc}')
        if not argv_yes:
            input('\nEnter zum Schließen ')
        return 2
    say('\nFertig.')
    for note in notes:
        say('Hinweis: ' + note)
    if not argv_yes:
        open_file(target / 'KI-Prompts.md')
        input('\nEnter zum Schließen ')
    return 0


def open_file(path):
    try:
        os.startfile(str(path))
    except OSError:
        pass


class Session:
    def __init__(self, target):
        self.target = target
        self.key = secrets.token_urlsafe(24)
        self.lock = threading.Lock()
        self.phase = 'idle'
        self.error = ''
        self.notes = []
        self.steps = [{'state': 'wait', 'detail': ''} for _ in STEPS]
        self.finished = threading.Event()
        self.proc = None
        self.closing = False

    def on(self, kind, n, text=''):
        with self.lock:
            item = self.steps[n - 1]
            if kind == 'step':
                for prev in self.steps[:n - 1]:
                    if prev['state'] in ('wait', 'active'):
                        prev['state'] = 'done'
                item['state'] = 'active'
            elif kind == 'skip':
                item['state'] = 'skip'
                item['detail'] = text or 'übersprungen'
            elif text:
                item['detail'] = text

    def state(self):
        with self.lock:
            return {'phase': self.phase, 'error': self.error, 'notes': self.notes, 'target': str(self.target),
                    'steps': [dict(s) for s in self.steps]}

    def start(self, opts):
        with self.lock:
            if self.phase != 'idle':
                return
            self.phase = 'running'
        threading.Thread(target=self.work, args=(opts,), daemon=True).start()

    def work(self, opts):
        try:
            notes = install(self.target, bool(opts.get('connect', True)), bool(opts.get('autostart', True)),
                            bool(opts.get('start', True)), self.on)
            with self.lock:
                for item in self.steps:
                    if item['state'] == 'active':
                        item['state'] = 'done'
                self.notes, self.phase = notes, 'done'
        except Exception as exc:
            log(f'fehler: {exc}')
            with self.lock:
                for item in self.steps:
                    if item['state'] == 'active':
                        item['state'] = 'fail'
                self.error, self.phase = str(exc), 'error'
        finally:
            self.finished.set()


def handler(session, page):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body, kind='application/json'):
            data = body if isinstance(body, bytes) else json.dumps(body).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', kind)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def allowed(self):
            return secrets.compare_digest(self.headers.get('X-Key', ''), session.key)

        def do_GET(self):
            if self.path == f'/?k={session.key}':
                return self.reply(200, page, 'text/html; charset=utf-8')
            if self.path == '/state' and self.allowed():
                close_splash()
                return self.reply(200, session.state())
            self.reply(404, {})

        def do_POST(self):
            if not self.allowed():
                return self.reply(403, {})
            size = int(self.headers.get('Content-Length') or 0)
            body = json.loads(self.rfile.read(size) or b'{}') if size else {}
            if self.path == '/start':
                session.start(body)
            elif self.path == '/prompts':
                open_file(session.target / 'KI-Prompts.md')
            elif self.path == '/close':
                session.closing = True
            self.reply(200, session.state())

    return Handler


def browser():
    roots = [os.environ.get(k) for k in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA')]
    for rel in (('Microsoft', 'Edge', 'Application', 'msedge.exe'), ('Google', 'Chrome', 'Application', 'chrome.exe')):
        for root in roots:
            if root and Path(root, *rel).exists():
                return str(Path(root, *rel))
    return find('msedge') or find('chrome')


def window_box(width=520, height=690):
    try:
        user32 = ctypes.windll.user32
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    except Exception:
        return width, height, 100, 60
    return width, min(height, sh - 80), max(0, (sw - width) // 2), max(0, (sh - min(height, sh - 80)) // 2 - 20)


def gui(target, exe):
    session = Session(target)
    page = (bundle_dir() / 'ui.html').read_bytes()
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler(session, page))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_address[1]}/?k={session.key}'
    profile = tempfile.mkdtemp(prefix='bibble-setup-')
    w, h, x, y = window_box()
    proc = session.proc = subprocess.Popen([exe, f'--app={url}', f'--user-data-dir={profile}', '--no-first-run',
                             '--no-default-browser-check', '--disable-extensions', '--disable-sync',
                             '--disable-features=Translate,msEdgeSidebarV2,msUndersideButton',
                             f'--window-size={w},{h}', f'--window-position={x},{y}'])
    log(f'browser {exe} pid {proc.pid} profile {profile} port {server.server_address[1]}')
    fallback = threading.Timer(25, close_splash)
    fallback.daemon = True
    fallback.start()
    watch(session, proc, profile)
    close_splash()
    server.shutdown()
    for _ in range(20):
        if not browser_open(profile):
            break
        time.sleep(0.25)
    shutil.rmtree(profile, ignore_errors=True)
    log(f'ende {session.phase}')
    return {'done': 0, 'error': 2}.get(session.phase, 1)


def browser_open(profile):
    lock = Path(profile) / 'lockfile'
    if not lock.exists():
        return False
    try:
        with open(lock, 'a'):
            return False
    except OSError:
        return True


def watch(session, proc, profile, limit=90, poll=0.5):
    start, seen, gone = time.monotonic(), False, 0
    while True:
        time.sleep(poll)
        if session.phase == 'running':
            continue
        if session.closing:
            log('fenster: Fertig geklickt')
            return
        if browser_open(profile):
            seen, gone = True, 0
            continue
        if proc.poll() is None:
            continue
        gone += 1
        if seen and gone >= 4:
            log('fenster geschlossen')
            return
        if not seen and time.monotonic() - start > limit:
            log('fenster nie erschienen')
            return


def sysconfig_platform():
    import sysconfig
    return sysconfig.get_platform()


def attach_console(create=False):
    if sys.stdout is not None:
        return
    kernel = ctypes.windll.kernel32
    if kernel.AttachConsole(-1) or (create and kernel.AllocConsole()):
        sys.stdout = open('CONOUT$', 'w', encoding='utf-8', errors='replace')
        sys.stderr = sys.stdout
        sys.stdin = open('CONIN$', 'r', encoding='utf-8', errors='replace')


def main(argv=None):
    parser = argparse.ArgumentParser(description='Bibble / win-fast Setup')
    parser.add_argument('--target', type=Path, default=default_target())
    parser.add_argument('--yes', action='store_true', help='ohne Rückfragen')
    parser.add_argument('--console', action='store_true', help='ohne Fenster, in der Konsole')
    parser.add_argument('--no-connect', action='store_true', help='Claude Code und Codex nicht verbinden')
    parser.add_argument('--no-autostart', action='store_true')
    parser.add_argument('--no-start', action='store_true')
    args = parser.parse_args(argv)
    target = args.target.resolve()
    sys.excepthook = log_crash
    threading.excepthook = lambda a: log_crash(a.exc_type, a.exc_value, a.exc_traceback)
    log(f'start {sysconfig_platform()} ziel {target}')
    exe = None if (args.yes or args.console) else browser()
    if exe:
        return gui(target, exe)
    close_splash()
    attach_console(create=not args.yes)
    return console(args.yes, target, args)


if __name__ == '__main__':
    sys.exit(main())
