import ctypes
import json
import math
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
from ctypes import wintypes
from pathlib import Path

from .overlay import BITMAPINFOHEADER, BLENDFUNCTION, FONT, SS, WNDCLASSEXW, _api, ease_out_back

CLASS = 'winfast_dot'
MODEL = os.environ.get('WIN_FAST_DOT_MODEL', 'sonnet')
TIMEOUT = float(os.environ.get('WIN_FAST_DOT_TIMEOUT', '900'))
MEMORY = float(os.environ.get('WIN_FAST_DOT_MEMORY_MIN', '10080')) * 60
COMPACT_MIN = int(os.environ.get('WIN_FAST_DOT_COMPACT_MIN', '80000'))
COMPACT_MAX = int(os.environ.get('WIN_FAST_DOT_COMPACT_MAX', '140000'))
COMPACT_IDLE = float(os.environ.get('WIN_FAST_DOT_COMPACT_IDLE', '180'))
COMPACT_SOON = float(os.environ.get('WIN_FAST_DOT_COMPACT_SOON', '20'))
VAULT = os.environ.get('WIN_FAST_DOT_VAULT', 'C:/Users/fortd/work/Insta/vault')
HOME = Path(os.environ.get('APPDATA') or Path.home()) / 'win-fast' / 'dot'
FONT_TEXT = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts', 'segoeui.ttf')
PLACEHOLDER = 'Aufgabe für Claude'
CLICK_HINT = 'Klicken zum Tippen'
NEW_CHAT = 'Neues Gespräch. Ich habe die bisherigen Aufgaben vergessen.'
LABELS = {'working': 'Working', 'done': 'Claude', 'error': 'Error'}
COLORS = {'idle': (255, 255, 255), 'working': (48, 209, 88), 'done': (48, 209, 88), 'error': (255, 69, 58)}
SYSTEM = ('You are in an ongoing chat that the user types into the win-fast desktop dot. Earlier turns of this '
          'session are context: short follow-ups refer to them. Carry each task out on the Windows desktop with '
          'the win-fast tools. Answer briefly, one to three sentences, in the language of the task. '
          'Speed rule, decided by the user on 2026-11-25 for this dot only: for small, direct tasks (open, close, '
          'click, type, search, start something, a simple question) act immediately. Do not read the vault, notes, '
          'memory or project files first and run no startup checks, even where general instructions ask for a '
          'first read. Read the shared vault first only in two cases: the task is really complex (several '
          'dependent steps, work on one of the user\'s projects, or facts you do not have), or you do not '
          'understand what the user means and the vault may explain it (a name, project or term you do not know). '
          'Then start at {vault}/INDEX.md and open only the matching note. '
          'Never write into the vault yourself. When a task leaves something that belongs in the vault (a decision '
          'of the user, a durable finding, a new state of one of the user\'s projects, or the user asks you to '
          'note or remember something), end your answer with one extra last line in exactly this form: '
          'VAULT: <one or two sentences saying what to record and for which topic>. The dot hides that line and '
          'a background writer files it, so you stay free for the next task. Add no such line for ordinary small '
          'desktop tasks.')
SCRIBE_MODEL = os.environ.get('WIN_FAST_DOT_SCRIBE_MODEL', 'sonnet')
SCRIBE_TIMEOUT = float(os.environ.get('WIN_FAST_DOT_SCRIBE_TIMEOUT', '300'))
SCRIBE_SYSTEM = ('You are the background vault writer of the win-fast dot. Your working directory is the user\'s '
                 'shared vault. Follow Zusammenarbeit/KONTEXT.md: read INDEX.md, find the one responsible note, '
                 're-read it right before writing and apply a small targeted patch. Never rewrite a whole note and '
                 'never create a loose new note when a responsible one exists. Record the date, the editor '
                 '"Claude (win-fast Dot)", the kind (Nutzerentscheidung, beobachteter Stand, getestetes Ergebnis, '
                 'Vorschlag or Annahme) and the source "Dot-Aufgabe" with the user\'s wording. Mark your own '
                 'suggestions as Vorschlag, never as a user decision. If the note is claimed by another writer in '
                 'Zusammenarbeit/ARBEITSSTAND.md, or nothing durable is worth recording, or the right note is '
                 'unclear, change nothing and say so. Answer with one sentence naming the file you changed.')
VAULT_HINT = ' · Vault-Notiz im Hintergrund'
NO_WINDOW = 0x08000000
MAX_TEXT = 2000
MAX_LINES = 9
ANSWER_WAIT = 0.5
GRACE = 1.5
LINGER = 0.18
OPEN = 0.26
CLOSE = 0.2
REST_AFTER = 1.2
REST_SCALE = 0.8
REST_ALPHA = 0.7
NEAR = 80
GROW = 0.18
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class TextField:
    def __init__(self):
        self.text = ''
        self.caret = 0
        self._high = ''

    def insert(self, s):
        s = ''.join(' ' if c in '\r\n\t' else c for c in s if c in '\r\n\t' or (ord(c) >= 32 and ord(c) != 127))
        s = s[:max(0, MAX_TEXT - len(self.text))]
        self.text = self.text[:self.caret] + s + self.text[self.caret:]
        self.caret += len(s)

    def char(self, code):
        if 0xD800 <= code <= 0xDBFF:
            self._high = chr(code)
            return
        if 0xDC00 <= code <= 0xDFFF:
            if self._high:
                pair = (self._high + chr(code)).encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'replace')
                self._high = ''
                self.insert(pair)
            return
        self._high = ''
        if code >= 32 and code != 127:
            self.insert(chr(code))

    def backspace(self, word=False):
        if not self.caret:
            return
        start = self._word_left() if word else self.caret - 1
        self.text = self.text[:start] + self.text[self.caret:]
        self.caret = start

    def delete(self):
        self.text = self.text[:self.caret] + self.text[self.caret + 1:]

    def move(self, delta):
        self.caret = max(0, min(len(self.text), self.caret + delta))

    def home(self):
        self.caret = 0

    def end(self):
        self.caret = len(self.text)

    def clear(self):
        self.text = ''
        self.caret = 0

    def _word_left(self):
        i = self.caret
        while i and self.text[i - 1] == ' ':
            i -= 1
        while i and self.text[i - 1] != ' ':
            i -= 1
        return i


def pill_rect(e, right, bottom, w0, h0, we, he):
    w = w0 + (we - w0) * e
    h = h0 + (he - h0) * min(1.0, e)
    return right - w, bottom - h, right, bottom


def fit(text, width, measure):
    if measure(text) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if measure(text[:mid].rstrip() + '…') <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + '…' if lo else ''


def wrap(text, width, measure, max_lines=MAX_LINES):
    lines = []
    line = ''
    for word in text.split():
        trial = word if not line else line + ' ' + word
        if measure(trial) <= width:
            line = trial
            continue
        if line:
            lines.append(line)
        while len(word) > 1 and measure(word) > width:
            cut = len(word) - 1
            while cut > 1 and measure(word[:cut]) > width:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        line = word
    if line:
        lines.append(line)
    if len(lines) > max_lines:
        last = lines[max_lines - 1]
        while last and measure(last + '…') > width:
            last = last[:-1]
        lines = lines[:max_lines - 1] + [last.rstrip() + '…']
    return lines


def split_vault(text):
    at = text.rfind('VAULT:')
    if at < 0 or (at > 0 and not text[at - 1].isspace()):
        return text, ''
    memo = text[at + 6:].strip()
    if not memo:
        return text, ''
    return text[:at].rstrip() or 'Notiert.', memo


def scribe_command():
    return [claude_exe(), '-p', '--output-format', 'json', '--model', SCRIBE_MODEL, '--strict-mcp-config',
            '--permission-mode', 'acceptEdits', '--allowedTools', 'Read', 'Glob', 'Grep',
            '--append-system-prompt', SCRIBE_SYSTEM]


def scribe_prompt(task, answer, memo):
    return (f'Aufgabe des Nutzers im win-fast Dot: {task}\nAntwort des Dot-Claude: {answer}\n'
            f'Festzuhalten: {memo}\nDatum: {time.strftime("%d.%m.%Y")}')


def peek_seconds(text):
    return max(3.5, min(12.0, 2.5 + len(text) / 20))


def claude_exe():
    return shutil.which('claude') or str(Path.home() / '.local' / 'bin' / 'claude.exe')


def server_command():
    exe = Path(sys.executable).parent / 'win-fast.exe'
    if exe.exists():
        return {'command': str(exe), 'args': []}
    root = Path(__file__).resolve().parents[2]
    return {'command': 'uv', 'args': ['run', '--offline', '--directory', str(root), 'win-fast']}


def stream_command(config, resume=None):
    cmd = [claude_exe(), '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
           '--model', MODEL, '--mcp-config', str(config), '--strict-mcp-config', '--allowedTools', 'mcp__win-fast', '--permission-mode', 'bypassPermissions']
    if VAULT and Path(VAULT).is_dir():
        cmd += ['--add-dir', VAULT]
    if resume:
        cmd += ['--resume', resume]
    return cmd + ['--append-system-prompt', SYSTEM.format(vault=VAULT)]


def user_line(task):
    message = {'role': 'user', 'content': [{'type': 'text', 'text': task}]}
    return json.dumps({'type': 'user', 'message': message}) + '\n'


def final_text(event):
    if event.get('parent_tool_use_id'):
        return ''
    blocks = (event.get('message') or {}).get('content')
    if not isinstance(blocks, list) or any(isinstance(b, dict) and b.get('type') == 'tool_use' for b in blocks):
        return ''
    text = ' '.join(str(b.get('text') or '') for b in blocks if isinstance(b, dict) and b.get('type') == 'text')
    return ' '.join(text.split())


def result_of(event):
    text = ' '.join(str(event.get('result') or '').split())
    ok = not event.get('is_error') and event.get('subtype', 'success') == 'success'
    session = event.get('session_id')
    return ok, text or ('finished' if ok else 'failed'), session if isinstance(session, str) and session else None


def load_session(now=None):
    try:
        data = json.loads((HOME / 'session.json').read_text(encoding='utf-8'))
        sid, t = data.get('id'), float(data.get('t', 0))
        if isinstance(sid, str) and sid and (now or time.time()) - t < MEMORY:
            return sid, t
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None, 0.0


def save_session(sid, t, context=0):
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        (HOME / 'session.json').write_text(json.dumps({'id': sid, 't': t, 'context': context}), encoding='utf-8')
    except OSError:
        pass


def saved_context():
    try:
        return int(json.loads((HOME / 'session.json').read_text(encoding='utf-8')).get('context') or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return 0


def context_of(event):
    if event.get('parent_tool_use_id'):
        return 0
    usage = (event.get('message') or {}).get('usage')
    if not isinstance(usage, dict):
        return 0
    return sum(int(usage.get(k) or 0) for k in ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens'))


def compact_due(context, idle, soon):
    if context < COMPACT_MIN:
        return False
    return idle >= (COMPACT_SOON if soon or context >= COMPACT_MAX else COMPACT_IDLE)


def log(task, state, result):
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        with open(HOME / 'tasks.log', 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")}\t{state}\t{task}\t{result}\n')
    except OSError:
        pass


def note(msg):
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        path = HOME / 'dot.log'
        if path.exists() and path.stat().st_size > 262144:
            path.write_text('', encoding='utf-8')
        with open(path, 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {msg}\n')
    except OSError:
        pass


def _kill(proc):
    if proc and proc.poll() is None:
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True, creationflags=NO_WINDOW)


class _BASIC(ctypes.Structure):
    _fields_ = [('PerProcessUserTimeLimit', ctypes.c_longlong), ('PerJobUserTimeLimit', ctypes.c_longlong),
                ('LimitFlags', wintypes.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD), ('SchedulingClass', wintypes.DWORD)]


class _EXTENDED(ctypes.Structure):
    _fields_ = [('Basic', _BASIC), ('IoInfo', ctypes.c_ulonglong * 6), ('ProcessMemoryLimit', ctypes.c_size_t),
                ('JobMemoryLimit', ctypes.c_size_t), ('PeakProcessMemoryUsed', ctypes.c_size_t),
                ('PeakJobMemoryUsed', ctypes.c_size_t)]


_JOB = []


def tie_to_parent(proc):
    try:
        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        if not _JOB:
            job = k32.CreateJobObjectW(None, None)
            info = _EXTENDED()
            info.Basic.LimitFlags = 0x2000
            if not job or not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                return False
            _JOB.append(job)
        return bool(k32.AssignProcessToJobObject(_JOB[0], wintypes.HANDLE(int(proc._handle))))
    except Exception:
        return False


class Scribe:
    def __init__(self):
        self.items = queue.Queue()
        self.busy = False
        threading.Thread(target=self._loop, daemon=True, name='win-fast-dot-scribe').start()

    def submit(self, task, answer, memo):
        self.items.put((task, answer, memo))

    def _loop(self):
        while True:
            task, answer, memo = self.items.get()
            self.busy = True
            outcome = self._write(task, answer, memo)
            self.busy = False
            note(f'vault: {outcome}')
            try:
                with open(HOME / 'vault.log', 'a', encoding='utf-8') as f:
                    f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")}\t{memo}\t{outcome}\n')
            except OSError:
                pass

    def _write(self, task, answer, memo):
        if not (VAULT and Path(VAULT).is_dir()):
            return 'kein Vault-Ordner gefunden'
        proc = None
        try:
            proc = subprocess.Popen(scribe_command(), cwd=VAULT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True, encoding='utf-8', errors='replace',
                                    creationflags=NO_WINDOW)
            tie_to_parent(proc)
            out, _ = proc.communicate(scribe_prompt(task, answer, memo), timeout=SCRIBE_TIMEOUT)
            try:
                ok, text, _ = result_of(json.loads(out))
            except (ValueError, TypeError, AttributeError):
                return f'keine lesbare Antwort (Code {proc.returncode})'
            return text if ok else f'fehlgeschlagen: {text}'
        except subprocess.TimeoutExpired:
            _kill(proc)
            return 'abgebrochen nach Zeitlimit'
        except OSError as exc:
            return f'nicht gestartet: {exc}'


class Engine:
    def __init__(self):
        self.proc = None
        self.events = queue.Queue()
        self.context = 0
        self.compacted = None

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, resume=None):
        self.stop()
        HOME.mkdir(parents=True, exist_ok=True)
        config = HOME / 'mcp.json'
        config.write_text(json.dumps({'mcpServers': {'win-fast': server_command()}}), encoding='utf-8')
        events = queue.Queue()
        with open(HOME / 'claude.err', 'w', encoding='utf-8') as err:
            proc = subprocess.Popen(stream_command(config, resume), cwd=HOME, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=err, text=True, encoding='utf-8',
                                    errors='replace', creationflags=NO_WINDOW)
        tied = tie_to_parent(proc)
        threading.Thread(target=self._read, args=(proc, events), daemon=True, name='win-fast-dot-reader').start()
        self.proc, self.events = proc, events
        note(f'engine started pid={proc.pid} resume={bool(resume)} tied={tied}')

    @staticmethod
    def _read(proc, events):
        try:
            for line in proc.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    events.put(event)
        except Exception:
            pass
        events.put(None)

    def stop(self):
        proc, self.proc = self.proc, None
        _kill(proc)

    def ask(self, task, on_answer, on_working):
        proc, events = self.proc, self.events
        try:
            proc.stdin.write(user_line(task))
            proc.stdin.flush()
        except (OSError, ValueError, AttributeError):
            return None
        deadline = time.monotonic() + TIMEOUT
        acted = answered = False
        pending = None
        pending_t = 0.0
        while True:
            try:
                event = events.get(timeout=0.15)
            except queue.Empty:
                now = time.monotonic()
                if pending and now - pending_t >= ANSWER_WAIT:
                    on_answer(pending)
                    pending, answered = None, True
                if proc.poll() is not None and events.empty():
                    return (False, 'Claude wurde unterbrochen', None) if acted else None
                if now > deadline:
                    self.stop()
                    return False, 'timeout', None
                continue
            if event is None:
                return (False, 'Claude wurde unterbrochen', None) if acted else None
            kind = event.get('type')
            if kind == 'result':
                return result_of(event)
            if kind == 'system' and event.get('subtype') == 'compact_boundary':
                self.compacted = event.get('compact_metadata') or {}
                self.context = 0
            if kind not in ('assistant', 'user'):
                continue
            if kind == 'assistant':
                self.context = context_of(event) or self.context
            acted = True
            text = final_text(event) if kind == 'assistant' else ''
            if text:
                pending, pending_t = text, time.monotonic()
            else:
                pending = None
                if answered:
                    answered = False
                    on_working()


class Runner:
    def __init__(self, on_change):
        self.tasks = queue.Queue()
        self.job = None
        self.busy = False
        self.cancelled = False
        self.on_change = on_change
        self.engine = Engine()
        self.scribe = Scribe()
        self.memo = ''
        self.session, self.session_t = load_session()
        self.last_task = time.monotonic()
        self.restarted = True
        self.compact_retry = 0.0
        threading.Thread(target=self._loop, daemon=True, name='win-fast-dot-runner').start()

    def submit(self, task):
        self.last_task = time.monotonic()
        self.tasks.put(('task', task))
        if not self.busy:
            self._set(task, 'working')

    def new_chat(self):
        self.tasks.put(('new', None))

    def cancel(self):
        proc = self.engine.proc
        if self.busy and proc and proc.poll() is None:
            self.cancelled = True
            _kill(proc)

    def shutdown(self):
        self.engine.stop()

    def _fresh(self):
        return self.session if self.session and time.time() - self.session_t < MEMORY else None

    def _warm(self, resume):
        try:
            self.engine.start(resume)
            return True
        except OSError as exc:
            note(f'engine start failed: {exc}')
            return False

    def _set(self, task, state, result='', vault=False):
        self.job = {'task': task, 'state': state, 'result': result, 'vault': vault, 't': time.monotonic()}
        self.on_change()

    def _compact(self):
        now = time.monotonic()
        if now < self.compact_retry or not self.engine.alive():
            return
        if not compact_due(self.engine.context, now - self.last_task, self.restarted):
            return
        before = self.engine.context
        self.engine.compacted = None
        reply = self.engine.ask('/compact', lambda text: None, lambda: None)
        meta = self.engine.compacted
        self.restarted = False
        if reply and reply[0] and meta is not None:
            note(f'compacted context {before} -> conversation {meta.get("post_tokens")} tokens in {meta.get("duration_ms")} ms')
            if self.session:
                save_session(self.session, self.session_t, 0)
        else:
            note(f'compact failed: {reply}')
            self.compact_retry = time.monotonic() + 600
            if not self.engine.alive():
                self._warm(self._fresh())

    def _loop(self):
        resume = self._fresh()
        self._warm(resume)
        self.engine.context = saved_context() if resume else 0
        while True:
            try:
                kind, task = self.tasks.get(timeout=5)
            except queue.Empty:
                self._compact()
                continue
            if kind == 'new':
                self.session, self.session_t = None, 0.0
                try:
                    (HOME / 'session.json').unlink()
                except OSError:
                    pass
                self._warm(None)
                self._set('/new', 'done', NEW_CHAT)
                continue
            self.cancelled = False
            self._set(task, 'working')
            self.busy = True
            ok, result = self._run(task)
            self.busy = False
            if self.cancelled:
                ok, result = False, 'stopped'
            state = 'done' if ok else 'error'
            log(task, state, result)
            vault = bool(ok and self.memo)
            if vault:
                self.scribe.submit(task, result, self.memo)
            self._set(task, state, result, vault)
            if not self.engine.alive():
                self._warm(self._fresh())

    def _run(self, task):
        self.memo = ''
        if self.session and not self._fresh():
            self.session = None
            self._warm(None)
        elif not self.engine.alive():
            self._warm(self._fresh())

        def answer(text):
            if not self.cancelled:
                shown, memo = split_vault(text)
                self._set(task, 'done', shown, bool(memo))

        def working():
            if not self.cancelled:
                self._set(task, 'working')

        reply = self.engine.ask(task, answer, working)
        if reply is None and not self.cancelled:
            note('engine lost before the task started, opening a new session')
            self.session = None
            if self._warm(None):
                reply = self.engine.ask(task, answer, working)
        if reply is None:
            return False, 'stopped' if self.cancelled else 'Claude konnte nicht gestartet werden'
        ok, text, sid = reply
        if sid:
            self.session, self.session_t = sid, time.time()
            save_session(sid, self.session_t, self.engine.context)
        self.last_task = time.monotonic()
        self.restarted = False
        text, memo = split_vault(text)
        self.memo = memo if ok else ''
        return ok, text


def _extend(u32, k32):
    H = wintypes.HANDLE
    u32.DefWindowProcW.restype = ctypes.c_ssize_t
    u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u32.WindowFromPoint.restype = wintypes.HWND
    u32.WindowFromPoint.argtypes = [wintypes.POINT]
    u32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
    u32.GetForegroundWindow.restype = wintypes.HWND
    u32.GetShellWindow.restype = wintypes.HWND
    u32.SetForegroundWindow.argtypes = [wintypes.HWND]
    u32.SetFocus.restype = wintypes.HWND
    u32.SetFocus.argtypes = [wintypes.HWND]
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    u32.GetKeyState.restype = ctypes.c_short
    u32.GetKeyState.argtypes = [ctypes.c_int]
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.GetClipboardData.restype = H
    u32.GetClipboardData.argtypes = [wintypes.UINT]
    u32.IsWindow.argtypes = [wintypes.HWND]
    u32.IsHungAppWindow.argtypes = [wintypes.HWND]
    u32.IsZoomed.argtypes = [wintypes.HWND]
    u32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u32.DestroyWindow.argtypes = [wintypes.HWND]
    u32.PostQuitMessage.argtypes = [ctypes.c_int]
    u32.MsgWaitForMultipleObjectsEx.restype = wintypes.DWORD
    u32.MsgWaitForMultipleObjectsEx.argtypes = [wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                                wintypes.DWORD, wintypes.DWORD]
    u32.FindWindowW.restype = wintypes.HWND
    u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    u32.LoadCursorW.restype = H
    u32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    k32.GetCurrentThreadId.restype = wintypes.DWORD
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [H]
    k32.GlobalUnlock.argtypes = [H]
    k32.CloseHandle.argtypes = [H]
    k32.CreateMutexW.restype = H
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]


class Surface:
    def __init__(self, u32, g32, w, h):
        self.w, self.h = w, h
        hdc = u32.GetDC(None)
        self.dc = g32.CreateCompatibleDC(hdc)
        u32.ReleaseDC(None, hdc)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        self.bmp = g32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        g32.SelectObject(self.dc, self.bmp)


class Dot:
    def __init__(self):
        from PIL import ImageFont
        self.u32, self.g32, self.k32 = _api()
        _extend(self.u32, self.k32)
        try:
            self.u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        try:
            dpi = self.u32.GetDpiForSystem()
        except Exception:
            dpi = 96
        s = self.s = dpi / 96
        self.w0 = round(26 * s)
        self.h0 = round(13 * s)
        self.we = round(380 * s)
        self.he = round(42 * s)
        self.pad = round(6 * s)
        self.pad_l = round(18 * s)
        self.margin = round(16 * s)
        self.gap = round(8 * s)
        self.line_h = round(20 * s)
        self.bpad = round(14 * s)
        self.label_h = round(20 * s)
        self.bh_max = 2 * self.bpad + self.label_h + MAX_LINES * self.line_h
        self.font = ImageFont.truetype(FONT_TEXT, round(14 * s) * SS)
        self.font_b = ImageFont.truetype(FONT, round(13.5 * s) * SS)
        self.font_chip = ImageFont.truetype(FONT, round(10.5 * s) * SS)
        self.font_label = ImageFont.truetype(FONT, round(11 * s) * SS)
        self.field = TextField()
        self.scroll = 0.0
        self.p = 0.0
        self.target = 0
        self.alpha = 1.0
        self.ba = 0.0
        self.scale = 1.0
        self.rest_t = time.monotonic()
        self.peek_seen = False
        self.bubble = None
        self.bubble_key = None
        self.visible = True
        self.blocked = False
        self.focused = False
        self.suppress = False
        self.pinned = False
        self.synthetic_t = 0.0
        self.was_hovering = False
        self.hover_t = None
        self.leave_t = None
        self.peek_until = 0.0
        self.focus_until = 0.0
        self.focus_next = 0.0
        self.focus_tries = 0
        self.chars = self.keys = self.syskeys = 0
        self.shake_t = None
        self.caret_t = 0.0
        self.blink = 0
        self.key = None
        self.prev_fg = None
        self.dirty = True
        self.changed = False
        self.next_place = 0.0
        self.last = time.monotonic()
        self.interval = 0.07
        self.big = Surface(self.u32, self.g32, self.pad_l + self.we + self.pad,
                           self.pad + self.bh_max + self.gap + self.he + self.pad)
        self.small = Surface(self.u32, self.g32, self.w0 + 2 * self.pad, self.h0 + 2 * self.pad)
        self.mid = Surface(self.u32, self.g32, self.big.w, self.he + 2 * self.pad)
        self.body_key = self.body_img = self.content_key = self.content_img = None
        self.frame_t = time.monotonic()
        self.where = ''
        threading.Thread(target=self._watch, daemon=True, name='win-fast-dot-watch').start()
        self.right = self.bottom = 0
        self._place()
        self._window()
        self.runner = Runner(self._changed)

    def _window(self):
        u32 = self.u32
        hinst = self.k32.GetModuleHandleW(None)
        self._proc = WNDPROC(self._wndproc)
        wc = WNDCLASSEXW(ctypes.sizeof(WNDCLASSEXW), 0, ctypes.cast(self._proc, ctypes.c_void_p).value, 0, 0, hinst,
                         None, u32.LoadCursorW(None, ctypes.c_void_p(32512)), None, None, CLASS, None)
        u32.RegisterClassExW(ctypes.byref(wc))
        x, y = self.right - self.w0 - self.pad, self.bottom - self.h0 - self.pad
        self.hwnd = u32.CreateWindowExW(0x80000 | 0x8 | 0x80, CLASS, 'win-fast dot', 0x80000000, x, y,
                                        self.small.w, self.small.h, None, None, hinst, None)
        u32.SetWindowPos(self.hwnd, wintypes.HWND(-1), x, y, self.small.w, self.small.h, 0x0010 | 0x0040)

    def _place(self):
        r = wintypes.RECT()
        if self.u32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0):
            right, bottom = r.right - self.margin, r.bottom - self.margin
            if (right, bottom) != (self.right, self.bottom):
                self.right, self.bottom = right, bottom
                self.dirty = True

    def _watch(self):
        stalled = False
        while True:
            time.sleep(1.0)
            late = time.monotonic() - self.frame_t > 3.0
            if late and not stalled:
                note(f'ui thread stalled in {self.where or "tick"}')
            stalled = late

    def _changed(self):
        self.changed = True
        try:
            self.u32.PostMessageW(self.hwnd, 0, 0, 0)
        except Exception:
            pass

    def _class(self, hwnd):
        if not hwnd:
            return '-'
        buf = ctypes.create_unicode_buffer(64)
        self.u32.GetClassNameW(hwnd, buf, 64)
        return buf.value

    def _fullscreen(self):
        u = self.u32
        fg = u.GetForegroundWindow()
        if not fg or fg == self.hwnd or u.IsZoomed(fg):
            return False
        if self._class(fg) in ('Progman', 'WorkerW', 'Shell_TrayWnd'):
            return False
        r = wintypes.RECT()
        if not u.GetWindowRect(fg, ctypes.byref(r)):
            return False
        return r.left <= 0 and r.top <= 0 and r.right >= u.GetSystemMetrics(0) and r.bottom >= u.GetSystemMetrics(1)

    def _eased(self):
        if self.target:
            return ease_out_back(self.p, 0.6)
        return self.p * self.p * (3 - 2 * self.p)

    def _over(self, x, y):
        x0, y0, x1, y1 = pill_rect(min(1.0, self._eased()), self.right, self.bottom, self.w0, self.h0, self.we, self.he)
        g = (10 if self.p <= 0 else 6) * self.s
        if x0 - g <= x <= x1 + g and y0 - g <= y <= y1 + g:
            return True
        if self.bubble is not None and self.ba > 0.5:
            top = self.bottom - self.he - self.gap - self.bubble.height
            return self.right - self.we - g <= x <= self.right + g and top - g <= y <= self.bottom - self.he
        return False

    def _activate(self):
        u = self.u32
        fg = u.GetForegroundWindow()
        if fg == self.hwnd:
            return
        if fg:
            self.prev_fg = fg
        self.where = 'activate'
        u.SetForegroundWindow(self.hwnd)
        self.where = ''
        note(f'activate ok={u.GetForegroundWindow() == self.hwnd} from={self._class(fg)}')

    def _click_self(self):
        u = self.u32
        pt = wintypes.POINT()
        u.GetCursorPos(ctypes.byref(pt))
        hit = u.WindowFromPoint(pt) == self.hwnd
        note(f'self click hit={hit}')
        if not hit:
            return
        fg = u.GetForegroundWindow()
        if fg and fg != self.hwnd:
            self.prev_fg = fg
        self.synthetic_t = time.monotonic()
        u.mouse_event(0x0002, 0, 0, 0, 0)
        u.mouse_event(0x0004, 0, 0, 0, 0)

    def _release(self):
        u = self.u32
        if u.GetForegroundWindow() != self.hwnd:
            return
        usable = self.prev_fg and u.IsWindow(self.prev_fg) and not u.IsHungAppWindow(self.prev_fg)
        target = self.prev_fg if usable else u.GetShellWindow()
        if target:
            self.where = 'release'
            u.SetForegroundWindow(target)
            self.where = ''

    def _status(self, now):
        job = self.runner.job
        if not job:
            return 'idle'
        if job['state'] == 'working':
            return 'working'
        return job['state'] if now - job['t'] < (8 if job['state'] == 'done' else 12) else 'idle'

    def _answer(self, now):
        job = self.runner.job
        if job and job['state'] != 'working' and job['result'] and now - job['t'] < MEMORY:
            return job['state'], job['result'], bool(job.get('vault'))
        return None

    def _placeholder(self, now):
        job = self.runner.job
        if job and job['state'] == 'working':
            return LABELS['working'], job['task']
        if not self.focused and self.hover_t is not None and now - self.hover_t > 1.3:
            return '', CLICK_HINT
        return '', PLACEHOLDER

    def _chip(self):
        if not self.focused:
            return ''
        if self.field.text.strip():
            return 'Enter'
        job = self.runner.job
        return 'Esc' if job and job['state'] == 'working' else ''

    def _typed(self):
        self.dirty = True
        self.caret_t = time.monotonic()

    def _dismiss(self):
        self.suppress = True
        self.pinned = False
        self.peek_until = 0.0

    def _submit(self):
        task = self.field.text.strip()
        if not task:
            return
        self.field.clear()
        if task == '/quit':
            self.u32.DestroyWindow(self.hwnd)
            return
        if task == '/new':
            self.runner.new_chat()
        else:
            self.runner.submit(task)
        self._dismiss()

    def _escape(self):
        job = self.runner.job
        if not self.field.text and job and job['state'] == 'working':
            self.runner.cancel()
        else:
            self._dismiss()

    def _clipboard(self):
        u, k = self.u32, self.k32
        if not u.OpenClipboard(self.hwnd):
            return ''
        try:
            h = u.GetClipboardData(13)
            p = k.GlobalLock(h) if h else None
            if not p:
                return ''
            try:
                return ctypes.wstring_at(p)
            finally:
                k.GlobalUnlock(h)
        finally:
            u.CloseClipboard()

    def _key(self, vk):
        ctrl = self.u32.GetKeyState(0x11) < 0
        f = self.field
        if vk == 0x0D:
            self._submit()
        elif vk == 0x1B:
            self._escape()
        elif vk == 0x08:
            f.backspace(ctrl)
        elif vk == 0x2E:
            f.delete()
        elif vk == 0x25:
            f.move(-1)
        elif vk == 0x27:
            f.move(1)
        elif vk == 0x24:
            f.home()
        elif vk == 0x23:
            f.end()
        elif vk == 0x56 and ctrl:
            f.insert(self._clipboard())
        else:
            return False
        self._typed()
        return True

    def _wndproc(self, hwnd, msg, wp, lp):
        try:
            if self.suppress and msg in (0x0100, 0x0102):
                return 0
            if msg == 0x0102:
                self.chars += 1
                self.field.char(wp)
                self._typed()
                return 0
            if msg == 0x0100:
                self.keys += 1
                if self._key(wp):
                    return 0
            if msg == 0x0201:
                synthetic = time.monotonic() - self.synthetic_t < 0.5
                self.synthetic_t = 0.0
                note(f'click synthetic={synthetic}')
                if not synthetic:
                    self.pinned = True
                self.suppress = False
                self._activate()
                return 0
            if msg in (0x0104, 0x0105) or (msg == 0x0112 and (wp & 0xFFF0) == 0xF100):
                self.syskeys += msg == 0x0104
                return 0
            if msg == 0x0010:
                self.u32.DestroyWindow(hwnd)
                return 0
            if msg == 0x0002:
                self.u32.PostQuitMessage(0)
                return 0
        except Exception:
            pass
        return self.u32.DefWindowProcW(hwnd, msg, wp, lp)

    def tick(self):
        now = self.frame_t = time.monotonic()
        u = self.u32
        if now >= self.next_place:
            self.next_place = now + 2.0
            self._place()
            self.blocked = self._fullscreen()
            if self.visible:
                u.SetWindowPos(self.hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        if self.changed:
            self.changed = False
            self.dirty = True
            job = self.runner.job
            if job and job['state'] != 'working':
                self.peek_until = now + peek_seconds(job['result'])
                self.peek_seen = False
                if job['state'] == 'error':
                    self.shake_t = now
        pt = wintypes.POINT()
        u.GetCursorPos(ctypes.byref(pt))
        over = self._over(pt.x, pt.y)
        focused = u.GetForegroundWindow() == self.hwnd
        if focused != self.focused:
            self.focused = focused
            self.dirty = True
            self.caret_t = now
            if focused:
                self.chars = self.keys = self.syskeys = 0
                note('focus gained')
            else:
                note(f'focus lost keys={self.keys} chars={self.chars} syskeys={self.syskeys} '
                     f'to={self._class(u.GetForegroundWindow())}')
        if not over and not focused:
            self.suppress = False
        if over and not self.suppress:
            if self.hover_t is None:
                self.hover_t = now
            self.leave_t = None
        else:
            self.hover_t = None
            if self.leave_t is None:
                self.leave_t = now
        hovering = self.hover_t is not None and now - self.hover_t >= 0.09 and not self.blocked
        grace = now - max(self.leave_t or 0.0, self.caret_t) < GRACE
        keep = focused and not self.suppress and (bool(self.field.text) or self.pinned or grace)
        lingering = self.target == 1 and not self.suppress and self.leave_t is not None and now - self.leave_t < LINGER
        if now < self.peek_until:
            if hovering:
                self.peek_seen = True
            elif self.peek_seen and not over and not lingering:
                self.peek_until = 0.0
        want = 1 if (hovering or keep or lingering or now < self.peek_until) and not self.blocked else 0
        if hovering and not self.was_hovering:
            note(f'hover focused={focused} fg={self._class(u.GetForegroundWindow())}')
            self.focus_until = now + 1.2
            self.focus_next = now
            self.focus_tries = 0
        if hovering and not focused and self.focus_next <= now < self.focus_until:
            if self.p > 0.2 and self.focus_tries <= 3:
                self._click_self()
                self.focus_tries += 1
                self.focus_next = now + 0.2
        self.was_hovering = hovering
        dt = now - self.last
        self.last = now
        if want != self.target:
            note(f'target={want} hovering={hovering} keep={keep} lingering={lingering} over={over} '
                 f'suppress={self.suppress} blocked={self.blocked} text={len(self.field.text)}')
            self.target = want
            dt = 0.0
            if not want:
                self.pinned = False
        old = self.p
        self.p = min(1.0, self.p + dt / OPEN) if self.target else max(0.0, self.p - dt / CLOSE)
        moving = self.p != old
        if moving and self.p <= 0:
            self._release()
            self.last = time.monotonic()
        status = self._status(now)
        near = max(0.0, 1.0 - math.hypot(pt.x - (self.right - self.w0 / 2), pt.y - (self.bottom - self.h0 / 2)) / (NEAR * self.s))
        if self.target or self.p > 0 or status != 'idle' or near > 0 or focused:
            self.rest_t = now
        resting = now - self.rest_t > REST_AFTER
        sgoal = REST_SCALE if resting else 1.0 + GROW * near * near
        scaling = abs(sgoal - self.scale) > 0.004
        if scaling:
            self.scale += (sgoal - self.scale) * min(1.0, min(dt, 1 / 30) * 16)
        goal = 0.0 if self.blocked else REST_ALPHA if resting else 1.0
        fading = self.alpha != goal
        if fading:
            step = min(dt, 1 / 30) / 0.25
            self.alpha = min(goal, self.alpha + step) if goal > self.alpha else max(goal, self.alpha - step)
            if self.alpha > 0 and not self.visible:
                u.ShowWindow(self.hwnd, 4)
                self.visible = True
        answer = self._answer(now)
        if answer != self.bubble_key:
            self.bubble_key = answer
            self.bubble = self._bubble(*answer) if answer else None
            self.dirty = True
        bgoal = 1.0 if self.bubble is not None and self.target and self.p >= 0.7 else 0.0
        bubbling = self.ba != bgoal
        if bubbling:
            step = dt / (0.2 if bgoal else 0.1)
            self.ba = min(bgoal, self.ba + step) if bgoal > self.ba else max(bgoal, self.ba - step)
        key = (status, self._placeholder(now))
        if key != self.key:
            self.key = key
            self.dirty = True
        blink = int((now - self.caret_t) / 0.53) % 2 if focused and self.p >= 1 else 0
        if blink != self.blink:
            self.blink = blink
            self.dirty = True
        shaking = self.shake_t is not None and now - self.shake_t < 0.45
        spinning = status == 'working'
        if self.visible and (moving or fading or bubbling or scaling or shaking or spinning or self.dirty):
            self._render(now, status)
            self.dirty = False
        if self.alpha <= 0 and self.visible:
            u.ShowWindow(self.hwnd, 0)
            self.visible = False
        if moving or self.p != self.target or fading or bubbling or scaling or shaking or near > 0 or (spinning and self.p > 0):
            self.interval = 1 / 60
        elif spinning or self.p > 0:
            self.interval = 1 / 30
        else:
            self.interval = 0.07

    def _bubble(self, state, text, vault=False):
        from PIL import Image, ImageDraw
        s, ss = self.s, SS
        u = s * ss
        inner = (self.we - 2 * self.bpad) * ss
        lines = wrap(text, inner, self.font.getlength)
        h = 2 * self.bpad + self.label_h + len(lines) * self.line_h
        img = Image.new('RGBA', (self.we * ss, h * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, self.we * ss - 1, h * ss - 1], radius=18 * u, fill=(8, 8, 10, 238),
                            outline=(255, 255, 255, 32), width=max(1, round(0.8 * u)))
        x = self.bpad * ss
        y = self.bpad * ss
        col = COLORS[state] if state == 'error' else (255, 255, 255)
        d.text((x, y + self.label_h * ss * 0.4), LABELS[state] + (VAULT_HINT if vault else ''), font=self.font_label,
               fill=col + (255 if state == 'error' else 135,), anchor='lm')
        y += self.label_h * ss
        for line in lines:
            d.text((x, y + self.line_h * ss / 2), line, font=self.font, fill=(255, 255, 255, 238), anchor='lm')
            y += self.line_h * ss
        return img.reduce(ss)

    def _light_layer(self, hw, hh, status, now, dim):
        from PIL import Image, ImageDraw, ImageFilter
        u = self.s * SS
        pad = round(5 * u)
        W = SS * math.ceil((2 * hw + 2 * pad) / SS)
        H = SS * math.ceil((2 * hh + 2 * pad) / SS)
        x0, y0 = (W - 2 * hw) / 2, (H - 2 * hh) / 2
        x1, y1 = W - x0, H - y0
        layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        rim = 1.6 * u
        ImageDraw.Draw(layer).rounded_rectangle([x0 - rim, y0 - rim, x1 + rim, y1 + rim], radius=hh + rim,
                                                fill=(0, 0, 0, 170))
        if status == 'working':
            strip = Image.new('RGBA', (W, H), (0, 0, 0, 0))
            sd = ImageDraw.Draw(strip)
            span = x1 - x0
            pos = x0 + span * (-0.25 + 1.5 * ((now % 1.15) / 1.15))
            sigma = span * 0.22
            for x in range(int(x0), int(x1) + 1):
                c = int(58 + 197 * math.exp(-((x - pos) / sigma) ** 2))
                sd.line([(x, y0), (x, y1)], fill=(c, c, min(255, c + 3), 255))
            mask = Image.new('L', (W, H), 0)
            ImageDraw.Draw(mask).rounded_rectangle([x0, y0, x1, y1], radius=hh, fill=255)
            strip.putalpha(mask)
            layer.alpha_composite(strip)
        else:
            base = (240, 240, 244) if status == 'idle' else COLORS[status]
            col = tuple(round(c + (118 - c) * dim) for c in base)
            if dim < 1:
                glow = Image.new('RGBA', (W, H), (0, 0, 0, 0))
                ImageDraw.Draw(glow).rounded_rectangle([x0, y0, x1, y1], radius=hh,
                                                       fill=col + (round((120 if status == 'idle' else 190) * (1 - dim)),))
                layer.alpha_composite(glow.filter(ImageFilter.GaussianBlur(1.7 * u)))
            ImageDraw.Draw(layer).rounded_rectangle([x0, y0, x1, y1], radius=hh, fill=col + (round(255 - 70 * dim),))
        return layer

    def _pill(self, w, h, now, status):
        from PIL import Image, ImageDraw, ImageFilter
        s, ss = self.s, SS
        u = s * ss
        img = Image.new('RGBA', (w * ss, h * ss), (0, 0, 0, 0))
        dx = 0.0
        if self.shake_t is not None:
            st = now - self.shake_t
            if st < 0.45:
                dx = math.sin(st * 42) * 3.2 * u * (1 - st / 0.45)
            else:
                self.shake_t = None
        e = self._eased()
        k = max(0.0, min(1.0, e))
        shut = 1.0 - max(0.0, min(1.0, self.p * 3))
        grow = 1 + (self.scale - 1) * shut
        cw, ch = self.w0 * ss * grow, self.h0 * ss * grow
        x0, y0, x1, y1 = pill_rect(e, (w - self.pad) * ss + dx + (cw - self.w0 * ss) / 2 * (1 - k),
                                   (h - self.pad) * ss + (ch - self.h0 * ss) / 2 * (1 - k),
                                   cw, ch, self.we * ss, self.he * ss)
        ph = y1 - y0
        if w == self.small.w:
            ImageDraw.Draw(img).rounded_rectangle([x0, y0 + 1.5 * u, x1, y1 + 1.5 * u], radius=ph / 2,
                                                  fill=(0, 0, 0, 130))
            img = img.filter(ImageFilter.GaussianBlur(2.0 * u))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([x0, y0, x1, y1], radius=ph / 2, fill=(10, 10, 12, round(238 + 17 * shut)),
                            outline=(255, 255, 255, round(32 + 76 * shut)), width=max(1, round(u * 0.8)))
        dim = max(0.0, min(1.0, (1 - self.scale) / (1 - REST_SCALE))) * shut if status == 'idle' else 0.0
        local = grow * (1 - k) + k
        layer = self._light_layer(7 * u * local, (1.5 + 0.2 * k) * u * local, status, now, dim)
        img.alpha_composite(layer, (max(0, int(x0 + cw / 2 * (1 - k) + 22 * u * k - layer.width / 2)),
                                    max(0, int(y0 + ph / 2 - layer.height / 2))))
        d = ImageDraw.Draw(img)
        reveal = max(0.0, min(1.0, (self.p - 0.45) / 0.4))
        if reveal > 0:
            self._content(img, d, x0, y0, x1, ph, now, reveal)
        return img.reduce(ss)

    def _body(self, x0, y0, x1, y1, shut, ss):
        from PIL import Image, ImageDraw
        bx, by = math.floor(x0) - 1, math.floor(y0) - 1
        bw, bh = math.ceil(x1) + 1 - bx, math.ceil(y1) + 1 - by
        key = (round((x1 - x0) * 4), round((y1 - y0) * 4), round((x0 - bx) * 4), round((y0 - by) * 4),
               round(shut * 20), ss)
        if key != self.body_key:
            img = Image.new('RGBA', (bw * ss, bh * ss), (0, 0, 0, 0))
            ImageDraw.Draw(img).rounded_rectangle(
                [(x0 - bx) * ss, (y0 - by) * ss, (x1 - bx) * ss, (y1 - by) * ss], radius=(y1 - y0) * ss / 2,
                fill=(10, 10, 12, round(238 + 17 * shut)), outline=(255, 255, 255, round(32 + 76 * shut)),
                width=max(1, round(self.s * ss * 0.8)))
            self.body_key, self.body_img = key, img.reduce(ss)
        return self.body_img, (max(0, bx), max(0, by))

    def _content_image(self, now):
        from PIL import Image, ImageDraw
        key = (self.field.text, self.field.caret, self.focused, self.blink, self._placeholder(now), self._chip())
        if key != self.content_key:
            img = Image.new('RGBA', (self.we * SS, self.he * SS), (0, 0, 0, 0))
            self._content(img, ImageDraw.Draw(img), 0, 0, self.we * SS, self.he * SS, now, 1.0)
            self.content_key, self.content_img = key, img.reduce(SS)
        return self.content_img

    def _frame(self, surf, now, status):
        from PIL import Image
        s = self.s
        img = Image.new('RGBA', (surf.w, surf.h), (0, 0, 0, 0))
        dx = 0.0
        if self.shake_t is not None:
            st = now - self.shake_t
            if st < 0.45:
                dx = math.sin(st * 42) * 3.2 * s * (1 - st / 0.45)
            else:
                self.shake_t = None
        e = self._eased()
        k = max(0.0, min(1.0, e))
        shut = 1.0 - max(0.0, min(1.0, self.p * 3))
        grow = 1 + (self.scale - 1) * shut
        cw, ch = self.w0 * grow, self.h0 * grow
        x0, y0, x1, y1 = pill_rect(e, surf.w - self.pad + dx + (cw - self.w0) / 2 * (1 - k),
                                   surf.h - self.pad + (ch - self.h0) / 2 * (1 - k), cw, ch, self.we, self.he)
        body, at = self._body(x0, y0, x1, y1, shut, 2 if 0 < self.p < 1 or dx else SS)
        img.alpha_composite(body, at)
        local = grow * (1 - k) + k
        dim = max(0.0, min(1.0, (1 - self.scale) / (1 - REST_SCALE))) * shut if status == 'idle' else 0.0
        light = self._light_layer(7 * s * SS * local, (1.5 + 0.2 * k) * s * SS * local, status, now, dim).reduce(SS)
        img.alpha_composite(light, (max(0, round(x0 + cw / 2 * (1 - k) + 22 * s * k - light.width / 2)),
                                    max(0, round((y0 + y1) / 2 - light.height / 2))))
        reveal = max(0.0, min(1.0, (self.p - 0.45) / 0.4))
        if reveal > 0:
            part = self._content_image(now)
            width = max(1, min(self.we, int(x1 - x0)))
            if width < self.we:
                part = part.crop((self.we - width, 0, self.we, self.he))
            if reveal < 1:
                part = part.copy()
                part.putalpha(part.getchannel('A').point(lambda v, a=reveal: int(v * a)))
            img.alpha_composite(part, (max(0, round(x1) - width), max(0, round(y1) - self.he)))
        if surf is self.big and self.bubble is not None and self.ba > 0:
            layer = self.bubble
            if self.ba < 1:
                layer = layer.copy()
                layer.putalpha(layer.getchannel('A').point(lambda v, a=self.ba: int(v * a)))
            y = surf.h - self.pad - self.he - self.gap - layer.height + round((1 - self.ba) * 8 * s)
            img.alpha_composite(layer, (surf.w - self.pad - self.we, max(0, y)))
        return img

    def _render(self, now, status):
        from PIL import Image, ImageChops
        if self.p <= 0 and self.ba <= 0:
            surf = self.small
            img = self._pill(surf.w, surf.h, now, status)
        else:
            surf = self.big if self.bubble is not None and self.ba > 0 else self.mid
            img = self._frame(surf, now, status)
        r_, g_, b_, a_ = img.split()
        r_, g_, b_ = (ImageChops.multiply(c, a_) for c in (r_, g_, b_))
        data = Image.merge('RGBA', (b_, g_, r_, a_)).tobytes()
        ctypes.memmove(surf.bits, data, len(data))
        pos = wintypes.POINT(self.right + self.pad - surf.w, self.bottom + self.pad - surf.h)
        size = wintypes.SIZE(surf.w, surf.h)
        src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, max(0, min(255, round(255 * self.alpha))), 1)
        self.u32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), ctypes.byref(size), surf.dc,
                                     ctypes.byref(src), 0, ctypes.byref(blend), 2)

    def _content(self, img, d, x0, y0, x1, h, now, a):
        from PIL import Image, ImageDraw
        s, ss = self.s, SS
        u = s * ss
        cy = y0 + h / 2
        left = x0 + 37.5 * u
        right = x1 - 14 * u
        chip = self._chip()
        if chip:
            cw = self.font_chip.getlength(chip) + 13 * u
            ch = 19 * u
            d.rounded_rectangle([right - cw, cy - ch / 2, right, cy + ch / 2], radius=5.5 * u,
                                fill=(255, 255, 255, round(28 * a)))
            d.text((right - cw / 2, cy), chip, font=self.font_chip, fill=(255, 255, 255, round(165 * a)), anchor='mm')
            right -= cw + 9 * u
        tw = int(right - left)
        th = int(h)
        if tw <= 0 or th <= 0 or left < 0:
            return
        layer = Image.new('RGBA', (tw, th), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        inset = 2 * u
        mid = th / 2
        text = self.field.text
        caret_x = None
        if text:
            cxp = self.font.getlength(text[:self.field.caret])
            room = tw - 2 * inset
            if self.font.getlength(text) <= room:
                self.scroll = 0.0
            else:
                if cxp - self.scroll > room:
                    self.scroll = cxp - room
                if cxp - self.scroll < 0:
                    self.scroll = cxp
            ld.text((inset - self.scroll, mid), text, font=self.font, fill=(255, 255, 255, round(255 * a)), anchor='lm')
            caret_x = inset + cxp - self.scroll
        else:
            self.scroll = 0.0
            label, rest = self._placeholder(now)
            x = inset
            if label:
                ld.text((x, mid), label, font=self.font_b, fill=(255, 255, 255, round(240 * a)), anchor='lm')
                x += self.font_b.getlength(label) + 9 * u
            else:
                caret_x = inset
                x += 3 * u
            rest = fit(rest, tw - x - inset, self.font.getlength)
            ld.text((x, mid), rest, font=self.font, fill=(255, 255, 255, round(118 * a)), anchor='lm')
        if caret_x is not None and self.focused and not self.blink:
            cw = max(1, round(1.4 * u))
            ld.rectangle([caret_x, mid - 9.5 * u, caret_x + cw, mid + 9.5 * u], fill=(255, 255, 255, round(235 * a)))
        img.alpha_composite(layer, (int(left), int(y0)))


def run():
    u32, _, k32 = _api()
    _extend(u32, k32)
    mutex = k32.CreateMutexW(None, False, 'Local\\win-fast-dot')
    if ctypes.get_last_error() == 183:
        return
    dot = Dot()
    msg = wintypes.MSG()
    winmm = ctypes.WinDLL('winmm')
    fine = False
    try:
        while True:
            while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                if msg.message == 0x0012:
                    k32.CloseHandle(mutex)
                    return
                u32.TranslateMessage(ctypes.byref(msg))
                u32.DispatchMessageW(ctypes.byref(msg))
            dot.tick()
            want = dot.interval < 0.02
            if want != fine:
                fine = want
                (winmm.timeBeginPeriod if fine else winmm.timeEndPeriod)(1)
            wait = max(0.0, dot.interval - (time.monotonic() - dot.frame_t))
            u32.MsgWaitForMultipleObjectsEx(0, None, int(wait * 1000), 0x04FF, 0x0004)
    finally:
        if fine:
            winmm.timeEndPeriod(1)
        dot.runner.shutdown()


def stop():
    u32, _, k32 = _api()
    _extend(u32, k32)
    hwnd = u32.FindWindowW(CLASS, None)
    if hwnd:
        u32.PostMessageW(hwnd, 0x0010, 0, 0)


def main():
    if '--stop' in sys.argv[1:]:
        stop()
        return
    try:
        run()
    except Exception:
        note(traceback.format_exc())


if __name__ == '__main__':
    main()
