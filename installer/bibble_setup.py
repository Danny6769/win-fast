import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

APP = 'win-fast'
TASK = 'win-fast Bibble'
NO_WINDOW = 0x08000000
PYTHON = 'cpython-3.13-windows-x86_64-none'
UV_INSTALL = 'irm https://astral.sh/uv/install.ps1 | iex'


def bundle_dir():
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))


def say(text=''):
    print(text, flush=True)


def step(n, total, text):
    say(f'\n[{n}/{total}] {text}')


def run(cmd, check=True, cwd=None, quiet=False):
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace')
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


def pythonw(target):
    return target / '.venv' / 'Scripts' / 'pythonw.exe'


def connect_claude(target):
    claude = find('claude', [home() / '.local' / 'bin' / 'claude.exe'])
    if not claude:
        return 'Claude Code nicht gefunden, übersprungen (Prompt in KI-Prompts.md)'
    run([claude, 'mcp', 'remove', '--scope', 'user', APP], check=False, quiet=True)
    run([claude, 'mcp', 'add', '--scope', 'user', APP, '--', str(server_exe(target))], quiet=True)
    return 'Claude Code verbunden (win-fast als MCP-Server, für alle Projekte)'


def codex_block(target):
    path = str(server_exe(target)).replace('\\', '/')
    return f'[mcp_servers.{APP}]\ncommand = "{path}"\nargs = []\n'


def merge_codex(text, block):
    pattern = re.compile(r'(?ms)^\[mcp_servers\.' + re.escape(APP) + r'\]\n.*?(?=^\[|\Z)')
    if pattern.search(text):
        return pattern.sub(block + '\n', text, count=1)
    return text.rstrip() + ('\n\n' if text.strip() else '') + block


def connect_codex(target):
    config_dir = home() / '.codex'
    if not config_dir.exists() and not find('codex'):
        return 'Codex nicht gefunden, übersprungen (Prompt in KI-Prompts.md)'
    config_dir.mkdir(exist_ok=True)
    config = config_dir / 'config.toml'
    text = config.read_text(encoding='utf-8') if config.exists() else ''
    if config.exists():
        shutil.copy2(config, config.with_name('config.toml.bak-win-fast'))
    config.write_text(merge_codex(text, codex_block(target)), encoding='utf-8')
    return 'Codex verbunden (~/.codex/config.toml, Sicherung config.toml.bak-win-fast)'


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
    subprocess.run([str(py), '-m', 'win_fast.dot', '--stop'], cwd=target, capture_output=True)
    time.sleep(1.5)
    subprocess.Popen([str(py), '-m', 'win_fast.dot'], cwd=target, creationflags=NO_WINDOW | 0x00000008)
    return 'Bibble gestartet (Punkt unten rechts, mit der Maus drüberfahren und tippen)'


def prompts(target):
    template = (bundle_dir() / 'KI-Prompts.md').read_text(encoding='utf-8')
    text = template.replace('{SERVER}', str(server_exe(target))).replace('{SERVER_SLASH}',
                                                                         str(server_exe(target)).replace('\\', '/'))
    text = text.replace('{SERVER_JSON}', json.dumps(str(server_exe(target)))[1:-1])
    out = target / 'KI-Prompts.md'
    out.write_text(text, encoding='utf-8')
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description='Bibble / win-fast Setup')
    parser.add_argument('--target', type=Path, default=default_target())
    parser.add_argument('--yes', action='store_true', help='ohne Rückfragen')
    parser.add_argument('--no-connect', action='store_true', help='Claude Code und Codex nicht verbinden')
    parser.add_argument('--no-autostart', action='store_true')
    parser.add_argument('--no-start', action='store_true')
    args = parser.parse_args(argv)
    target = args.target.resolve()
    say('Bibble / win-fast Setup')
    say('=======================')
    say(f'Ziel: {target}')
    say('Das Setup installiert win-fast (schnelle Windows-Steuerung für KIs) und Bibble (den Punkt am Desktop).')
    if not args.yes:
        answer = input('\nJetzt installieren? [J/n] ').strip().lower()
        if answer not in ('', 'j', 'ja', 'y', 'yes'):
            say('Abgebrochen.')
            return 1
    total = 7
    notes = []
    try:
        step(1, total, 'Dateien entpacken')
        say(f'      {extract(target)} Dateien')
        step(2, total, 'uv (Python-Paketmanager) prüfen')
        uv = ensure_uv()
        say(f'      {uv}')
        step(3, total, 'Python-Umgebung einrichten (lädt beim ersten Mal Python und Pakete)')
        run([uv, 'sync', '--no-dev', '--managed-python', '--python', PYTHON, '--directory', str(target)], quiet=True)
        if not server_exe(target).exists():
            raise RuntimeError('win-fast.exe wurde nicht erstellt')
        say('      fertig')
        step(4, total, 'KIs verbinden')
        if args.no_connect:
            say('      übersprungen')
        else:
            for connect in (connect_claude, connect_codex):
                try:
                    say('      ' + connect(target))
                except Exception as exc:
                    notes.append(f'{connect.__name__}: {exc}')
                    say(f'      Problem: {exc}')
        step(5, total, 'Autostart')
        say('      übersprungen' if args.no_autostart else '      ' + autostart(target))
        step(6, total, 'KI-Prompts schreiben')
        file = prompts(target)
        say(f'      {file}')
        step(7, total, 'Bibble starten')
        if args.no_start:
            say('      übersprungen')
        elif not find('claude', [home() / '.local' / 'bin' / 'claude.exe']):
            say('      Bibble braucht Claude Code (claude.ai/download) und eine Anmeldung; danach Bibble über den Autostart oder neu einloggen starten.')
        else:
            say('      ' + start_bibble(target))
    except Exception as exc:
        say(f'\nFehler: {exc}')
        if not args.yes:
            input('\nEnter zum Schließen ')
        return 2
    say('\nFertig.')
    for note in notes:
        say('Hinweis: ' + note)
    if not args.yes:
        try:
            os.startfile(str(target / 'KI-Prompts.md'))
        except OSError:
            pass
        input('\nEnter zum Schließen ')
    return 0


if __name__ == '__main__':
    sys.exit(main())
