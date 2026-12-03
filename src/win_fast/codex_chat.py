"""A dedicated Codex CLI conversation for Bibble, with the same win-fast server as Claude."""
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from uuid import UUID

from .progress import status_text
from .steps import codex_step


def executable():
    # Prefer the native binary belonging to the npm CLI on PATH over a batch wrapper.
    launcher = shutil.which('codex.cmd')
    if launcher:
        package = Path(launcher).parent / 'node_modules/@openai/codex'
        for exe in package.glob('node_modules/@openai/codex-win32-*/vendor/*/bin/codex.exe'):
            return str(exe)
    exe = shutil.which('codex.exe') or app_executable()
    if not exe:
        raise FileNotFoundError('Codex wurde nicht gefunden.')
    return exe


def app_executable():
    root = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local') / 'OpenAI' / 'Codex' / 'bin'
    found = sorted(root.glob('*/codex.exe'), key=lambda path: path.stat().st_mtime, reverse=True)
    return str(found[0]) if found else None


def available():
    try:
        return bool(executable())
    except FileNotFoundError:
        return False


def command(server, instructions, thread_id, image=None):
    config = {'mcp_servers.win-fast.command': server['command'],
              'mcp_servers.win-fast.args': server['args'],
              'mcp_servers.win-fast.required': True,
              'mcp_servers.win-fast.startup_timeout_sec': 60,
              'approval_policy': 'never',
              'model_reasoning_effort': os.environ.get('WIN_FAST_DOT_CODEX_EFFORT', 'low'),
              'developer_instructions': instructions}
    if os.environ.get('WIN_FAST_DOT_CODEX_MODEL'):
        config['model'] = os.environ['WIN_FAST_DOT_CODEX_MODEL']
    if os.environ.get('WIN_FAST_MACROS'):
        config['mcp_servers.win-fast.env.WIN_FAST_MACROS'] = os.environ['WIN_FAST_MACROS']
    for key, value in (server.get('env') or {}).items():
        config[f'mcp_servers.win-fast.env.{key}'] = value
    args = [executable(), 'exec', '--ignore-user-config', '--skip-git-repo-check', '--json',
            '--sandbox', 'danger-full-access']
    for key, value in config.items():
        args.extend(['-c', f'{key}={json.dumps(value, ensure_ascii=False)}'])
    if thread_id:
        args.extend(['resume', thread_id])
    if image:
        args.extend(['--image', str(image)])
    return args + ['-']


def collect_events(stream, events, on_progress, finished, on_step=None):
    with stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if on_step and not finished.is_set() and (step := codex_step(event)):
                on_step(step)
            kind = event.get('type')
            item = event.get('item') or {}
            agent_message = kind == 'item.completed' and item.get('type') == 'agent_message'
            if agent_message or kind in ('thread.started', 'turn.completed', 'turn.failed', 'error'):
                events.append(event)
            if agent_message and on_progress and not finished.is_set():
                detail = status_text(item.get('text'))
                if detail:
                    on_progress(detail)


class CodexChat:
    def __init__(self, directory):
        self.directory = directory
        self.session = directory / 'thread.json'
        self.proc = None
        self.ambient = None

    def reset(self):
        self.session.unlink(missing_ok=True)

    def ask(self, task, server, instructions, timeout, tie, kill, cancelled, on_progress=None, on_step=None):
        self.directory.mkdir(parents=True, exist_ok=True)
        thread_id = None
        if self.session.exists():
            try:
                thread_id = str(UUID(json.loads(self.session.read_text(encoding='utf-8'))['id']))
            except (ValueError, KeyError, TypeError, AttributeError):
                return False, 'Codex-Verlauf unlesbar. Mit /new kannst du neu beginnen.'
        events = []
        finished_reading = threading.Event()
        timed_out = False
        context, image = self.ambient.snapshot() if self.ambient else ('', None)
        if context:
            task += '\n\n' + context
        with TemporaryDirectory(prefix='win-fast-ambient-') as temporary, \
                TemporaryFile(mode='w+', encoding='utf-8', errors='replace') as error_stream:
            image_path = Path(temporary) / 'screen.jpg' if image else None
            if image_path:
                image_path.write_bytes(image)
            proc = subprocess.Popen(command(server, instructions, thread_id, image_path), cwd=self.directory,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=error_stream,
                                    text=True, encoding='utf-8', errors='replace',
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.proc = proc
            try:
                tie(proc)
                if cancelled():
                    kill(proc)
                    proc.stdin.close()
                    proc.stdout.close()
                    return False, 'Abgebrochen.'
                reader = threading.Thread(target=collect_events, args=(proc.stdout, events, on_progress, finished_reading, on_step),
                                          daemon=True, name='win-fast-codex-events')
                reader.start()
                try:
                    with proc.stdin:
                        proc.stdin.write(task)
                except OSError:
                    pass
                deadline = time.monotonic() + timeout
                try:
                    proc.wait(timeout=timeout)
                    reader.join(max(0.0, deadline - time.monotonic()))
                    timed_out = reader.is_alive()
                except subprocess.TimeoutExpired:
                    timed_out = True
                if timed_out:
                    finished_reading.set()
                    kill(proc)
                    reader.join(1)
                error_stream.seek(0)
                errors = 'Zeitlimit erreicht.' if timed_out else error_stream.read()
            finally:
                finished_reading.set()
                self.proc = None

        answer = failure = ''
        finished = False
        for event in list(events):
            kind = event.get('type')
            if kind == 'thread.started':
                received = str(UUID(event['thread_id']))
                if thread_id and received != thread_id:
                    return False, 'Codex hat den gespeicherten Verlauf nicht fortgesetzt.'
                if not thread_id:
                    temporary = self.session.with_suffix('.tmp')
                    temporary.write_text(json.dumps({'id': received}), encoding='utf-8')
                    temporary.replace(self.session)
                    thread_id = received
            elif kind == 'item.completed' and event['item'].get('type') == 'agent_message':
                text = event['item'].get('text', '')
                if not status_text(text):
                    answer = text
            elif kind == 'turn.completed':
                finished = True
            elif kind == 'turn.failed':
                failure = event.get('error', {}).get('message', '')
            elif kind == 'error':
                failure = event.get('message', '')
        if not timed_out and proc.returncode == 0 and finished and answer and thread_id:
            return True, answer
        if timed_out:
            return False, f'Codex: {errors}'
        diagnostic = failure or (errors.strip().splitlines() or ['Keine vollständige Antwort.'])[-1]
        return False, f'Codex: {diagnostic[:400]}'

