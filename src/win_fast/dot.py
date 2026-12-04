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
from collections import namedtuple
from ctypes import wintypes
from pathlib import Path

from . import ambient, glass, overlay, quick, steps, voice
from .codex_chat import CodexChat
from .codex_chat import available as codex_available
from .mdtext import GAP, Row, md_rows
from .steps import THINK, claude_step
from .stepview import StatusFile, StepStrip, window_title
from .progress import status_text
from .overlay import BITMAPINFOHEADER, BLENDFUNCTION, FONT, SS, WNDCLASSEXW, _api, ease_out_back

Live = namedtuple('Live', 'provider task step t wall start')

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
FONT_FILES = {'': 'segoeui.ttf', 'b': 'seguisb.ttf', 'i': 'segoeuii.ttf', 'bi': 'seguisbi.ttf',
              'm': 'consola.ttf', 'mb': 'consolab.ttf', 'mi': 'consolai.ttf', 'mbi': 'consolaz.ttf'}
def selected_provider():
    try:
        name = (HOME / 'provider.txt').read_text(encoding='utf-8').strip()
        if name in ('Claude', 'Codex'):
            return name
    except OSError:
        pass
    return 'Claude' if has_claude() or not codex_available() else 'Codex'


def has_claude():
    return bool(shutil.which('claude')) or (Path.home() / '.local' / 'bin' / 'claude.exe').exists()

CLICK_HINT = 'Klicken zum Tippen'
NEW_CHAT = 'Neues Gespräch. Ich habe die bisherigen Aufgaben vergessen.'
COLORS = {'idle': (255, 255, 255), 'working': (48, 209, 88), 'done': (48, 209, 88), 'error': (255, 69, 58)}
SYSTEM = ('You are in an ongoing chat that the user types into the win-fast desktop dot. Earlier turns of this '
          'session are context: short follow-ups refer to them. Carry each task out on the Windows desktop with '
          'the win-fast tools. Speak in the language of the task. Start with the answer or what happened. '
          'Use everyday words. For routine actions and simple questions, answer in one short sentence, '
          'or two short sentences if needed, with at most 25 words total. Examples: "Der Rechner ist offen." '
          'and "Mit WLAN kommst du ohne Kabel ins Internet." Skip greetings, tool names, and extra follow-up '
          'offers. If something failed, say what stopped you in plain words. Give a longer reply for '
          'complex tasks or when the user asks for details. The dot shows Markdown (bold, lists, inline code, '
          'code blocks, headings, tables); use it in longer replies where it helps reading. For work with several stages, send short progress '
          'messages at real stage changes, each on its own line as STATUS: followed by what you are doing now '
          '(for example STATUS: Ich prüfe die Tabellen in Workbench). Use the task language and no percentages. '
          'Use the normal final answer at the end, without the STATUS prefix. '
          'Speed rule, decided by the user on 2026-11-25 for this dot only: for small, direct tasks (open, close, '
          'click, type, search, start something, a simple question) act immediately. Do not read the vault, notes, '
          'memory or project files first and run no startup checks, even where general instructions ask for a '
          'first read. Read the shared vault first only in two cases: the task is really complex (several '
          'dependent steps, work on one of the user\'s projects, or facts you do not have), or you do not '
          'understand what the user means and the vault may explain it (a name, project or term you do not know). '
          'Then start at {vault}/INDEX.md and open only the matching note. '
          'Working speed: run independent checks, commands and builds at the same time; start long commands in '
          'the background and keep working instead of waiting for them. Check results with wait_for, ui_tree or '
          'the element list that act returns, and take a screenshot only when those cannot show it. Never sleep '
          'longer than 1 s and never poll in a loop: wait with wait_for, or with a background watcher that reports '
          'when the job is done, and use the waiting time for the next independent step. When several windows share '
          'a name, list them with the windows tool and pass the hwnd or "pid:N" as window; this dot is never the '
          'target window. Key names: ctrl+s style combos, plus, minus, zoomin, zoomout, zoomreset, or any single '
          'character; do not guess other names. If you can message other chats (SendMessage), hand work over with '
          'notify_when_idle set to true and continue other work until the notice arrives, instead of checking that '
          'chat again and again. '
          'Work like a careful person at the screen, decided by the user on 2026-12-02: look first, then act, then '
          'check. Before a click, know the target from ui_tree or the element list of the last act result. After '
          'every click, typing, drag or macro, check in the act result (or with wait_for) that the expected change '
          'really happened: the new window, element, text or value. If it did not, try once more, then another way '
          '(another element, invoke, the keyboard), and say plainly what failed. Run a macro only after you checked '
          'that the screen is in the state the macro starts from, and check its result afterwards. Never send an '
          'action and the check of that action at the same time: wait for the act result, then check. Target '
          'elements by id or name from ui_tree or the act result; use x,y points from a screenshot only when no '
          'element exists. Do not take a second screenshot of a screen that did not change. Always act through win-fast with your own drawn '
          'cursor; it does not move the user\'s mouse. Use "real": true only when nothing else works, for example '
          'drag and drop between apps. '
          'Show the user what you do, decided by the user on 2026-12-02: when you look something up on the web, '
          'open the search or page visibly in the user\'s browser in the foreground (win-fast run with the URL, '
          'or aurum_open) and keep it in front while you read it; use invisible fetching only for many pages at '
          'once; prefer aurum_open and aurum_read over aurum_fetch for research the user should follow, and give '
          'each page a moment in front. Bring every window you work in to the front first, fully on screen, and work where the user can '
          'see it. '
          'Leave the desktop clean, decided by the user on 2026-12-02: open apps with act run so they are tracked, '
          'and when a task used windows, end it with one tidy call: keep only the windows that show the result, in '
          'a sensible order (for programming the IDE left and the assignment or output right; for a document the '
          'document alone), and let tidy close the helper windows you opened. Never close windows the user had '
          'open before. Skip tidy for tasks that opened nothing or where the user only wanted something opened. '
          'A task message may end with an automatic context block and a current screenshot of the user\'s screen: '
          'use them to understand what the user means and what they just did, and do not describe them unless '
          'asked. A message that starts with "Der Nutzer greift ein:" replaces the running plan: follow the new '
          'words at once. Report only on the current task; do not repeat open points from earlier tasks unless '
          'the user asks about them. '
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
VAULT_NOTE = 'Vault-Notiz im Hintergrund'
NO_WINDOW = 0x08000000
MAX_TEXT = 2000
MAX_LINES = 9
SCROLL_LINES = 3
SCROLL_EASE = 14.0
SCROLL_FADE = 8
VOICE = voice.available() and os.environ.get('WIN_FAST_VOICE', '0') == '1'
PROVIDER_COLORS = {'Claude': (217, 119, 87), 'Codex': (64, 140, 255)}
PILL_TINT = {'working': ((48, 209, 88), 0.5), 'waiting': ((255, 159, 10), 0.5), 'done': ((48, 209, 88), 0.42),
             'error': ((255, 69, 58), 0.5)}
ANSWER_WAIT = 0.5
GRACE = 0.3
LINGER = 0.5
HOVER_DELAY = 0.09
OPEN = 0.26
CLOSE = 0.15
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
    if max_lines is not None and len(lines) > max_lines:
        last = lines[max_lines - 1]
        while last and measure(last + '…') > width:
            last = last[:-1]
        lines = lines[:max_lines - 1] + [last.rstrip() + '…']
    return lines


def plain_rows(kind, text, width, measure):
    return [Row(kind, ((0, '', line),)) for line in wrap(text, width, lambda t: measure(t, ''), max_lines=None)]


def bubble_rows(items, width, measure):
    rows = []
    if any(state in ('queued', 'working') for _, state, _, _ in items):
        for task, _, _, _ in items:
            if task:
                rows += plain_rows('user', task, width, measure)
        return rows
    for _, state, result, vault in items:
        if result and state in ('done', 'error'):
            if rows:
                rows.append(Row('text', (), 'gap', GAP))
            if state == 'error':
                rows += plain_rows('error', result, width, measure)
            else:
                rows += md_rows(result, width, measure)
    if rows and any(vault for _, state, result, vault in items if result and state == 'done'):
        rows.append(Row('note', ((0, '', VAULT_NOTE),)))
    return rows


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


def scribe_prompt(task, answer, memo, provider='Claude'):
    return (f'Aufgabe des Nutzers im win-fast Dot: {task}\nAntwort des Dot-{provider}: {answer}\n'
            f'Festzuhalten: {memo}\nDatum: {time.strftime("%d.%m.%Y")}')


def caret_index(text, units):
    return len(text.encode('utf-16-le')[:max(0, units) * 2].decode('utf-16-le', 'ignore'))


def provider_spot(width, height, pad, he, we, scale):
    return width - pad - we + 22 * scale, height - pad - he / 2, 14 * scale


def mic_spot(width, height, pad, he, scale):
    return width - pad - 26 * scale, height - pad - he / 2, 15 * scale


def peek_seconds(text):
    return max(3.5, min(12.0, 2.5 + len(text) / 20))


def hover_update(hover_t, leave_t, now, over, target, suppress, blocked):
    if over and not suppress:
        if hover_t is None:
            hover_t = now
        leave_t = None
    else:
        hover_t = None
        if leave_t is None:
            leave_t = now
    hovering = hover_t is not None and not blocked and (target == 1 or now - hover_t >= HOVER_DELAY)
    lingering = target == 1 and not suppress and leave_t is not None and now - leave_t < LINGER
    return hover_t, leave_t, hovering, lingering


def claude_exe():
    return shutil.which('claude') or str(Path.home() / '.local' / 'bin' / 'claude.exe')


def server_command():
    scripts = Path(sys.executable).parent
    if (scripts / 'win-fast.exe').exists() and (scripts / 'python.exe').exists():
        return {'command': str(scripts / 'python.exe'), 'args': ['-m', 'win_fast.server']}
    root = Path(__file__).resolve().parents[2]
    return {'command': 'uv', 'args': ['run', '--offline', '--directory', str(root), 'win-fast']}


def status_path():
    return HOME / 'status.json'


def dot_server():
    return dict(server_command(), env={'WIN_FAST_OVERLAY': '0', 'WIN_FAST_STATUS_FILE': str(status_path())})


def stream_command(config, resume=None):
    cmd = [claude_exe(), '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
           '--replay-user-messages', '--model', MODEL, '--mcp-config', str(config), '--strict-mcp-config',
           '--allowedTools', 'mcp__win-fast', 'mcp__bolt', '--permission-mode', 'bypassPermissions']
    if VAULT and Path(VAULT).is_dir():
        cmd += ['--add-dir', VAULT]
    if resume:
        cmd += ['--resume', resume]
    return cmd + ['--append-system-prompt', SYSTEM.format(vault=VAULT)]


def user_line(task, context='', image=None):
    content = [{'type': 'text', 'text': task}]
    if context:
        content.append({'type': 'text', 'text': context})
    if image:
        content.append(ambient.image_block(image))
    message = {'role': 'user', 'content': content}
    return json.dumps({'type': 'user', 'message': message}) + '\n'


def replay_text(event):
    if event.get('type') != 'user' or not event.get('isReplay'):
        return None
    content = (event.get('message') or {}).get('content')
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        blocks = [b.get('text', '') for b in content if isinstance(b, dict) and b.get('type') == 'text']
        return ''.join(text for i, text in enumerate(blocks) if i == 0 or not text.startswith('Kontext (automatisch):'))
    return None


def own_replay(event, task):
    text = replay_text(event)
    if text is None:
        return False
    if task.startswith('/') and '<local-command-stdout>' in text:
        return True
    return text.strip() == task.strip()


def final_text(event):
    if event.get('parent_tool_use_id'):
        return ''
    blocks = (event.get('message') or {}).get('content')
    if not isinstance(blocks, list) or any(isinstance(b, dict) and b.get('type') == 'tool_use' for b in blocks):
        return ''
    text = ' '.join(str(b.get('text') or '') for b in blocks if isinstance(b, dict) and b.get('type') == 'text')
    return ' '.join(text.split())


def claude_status(event):
    if event.get('parent_tool_use_id'):
        return ''
    blocks = (event.get('message') or {}).get('content')
    if not isinstance(blocks, list):
        return ''
    return next((detail for b in blocks if isinstance(b, dict) and b.get('type') == 'text'
                 if (detail := status_text(b.get('text')))), '')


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


def log(task, state, result, directory=None):
    directory = directory or HOME
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with open(directory / 'tasks.log', 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")}\t{state}\t{task}\t{result}\n')
    except OSError:
        pass


NOTES = queue.Queue()


def write_note(line):
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        path = HOME / 'dot.log'
        if path.exists() and path.stat().st_size > 262144:
            path.write_text('', encoding='utf-8')
        with open(path, 'a', encoding='utf-8') as f:
            f.write(line)
    except OSError:
        pass


def _note_writer():
    while True:
        write_note(NOTES.get())


def note(msg, sync=False):
    line = f'{time.strftime("%Y-%m-%d %H:%M:%S")} {msg}\n'
    if sync:
        write_note(line)
    else:
        NOTES.put(line)


threading.Thread(target=_note_writer, daemon=True, name='win-fast-dot-notes').start()


def _kill(proc):
    if proc and proc.poll() is None:
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True, creationflags=NO_WINDOW)


def restart_reason(stalled, worker_alive):
    if not worker_alive:
        return 'runner worker died'
    if stalled >= 20:
        return 'ui thread stalled for 20 s'
    return ''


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

    def submit(self, task, answer, memo, provider='Claude'):
        self.items.put((task, answer, memo, provider))

    def _loop(self):
        while True:
            task, answer, memo, provider = self.items.get()
            self.busy = True
            outcome = self._write(task, answer, memo, provider)
            self.busy = False
            note(f'vault: {outcome}')
            try:
                with open(HOME / 'vault.log', 'a', encoding='utf-8') as f:
                    f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")}\t{memo}\t{outcome}\n')
            except OSError:
                pass

    def _write(self, task, answer, memo, provider):
        if not (VAULT and Path(VAULT).is_dir()):
            return 'kein Vault-Ordner gefunden'
        proc = None
        try:
            proc = subprocess.Popen(scribe_command(), cwd=VAULT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True, encoding='utf-8', errors='replace',
                                    creationflags=NO_WINDOW)
            tie_to_parent(proc)
            out, _ = proc.communicate(scribe_prompt(task, answer, memo, provider), timeout=SCRIBE_TIMEOUT)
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


BROWSER_ICONS = ('web', 'read', 'click', 'type', 'image', 'window')


def browser_step(step):
    return step is not None and step.icon in BROWSER_ICONS and 'Aurum' in step.text


def browser_window():
    from . import uia
    for handle, title, *_ in uia._top_windows():
        if title and (title == 'Aurum' or title.endswith(' - Aurum')) and not uia.own_overlay(handle):
            return handle
    return 0


def show_browser(wait=3.0):
    from . import actions
    deadline = time.monotonic() + wait
    while True:
        try:
            handle = browser_window()
            if handle:
                if actions.foreground_root() != handle:
                    actions.present(handle, 'Aurum')
                return handle
        except Exception as exc:
            note(f'show browser failed: {exc}')
            return 0
        if time.monotonic() >= deadline:
            return 0
        time.sleep(0.15)


class Engine:
    def __init__(self):
        self.proc = None
        self.events = queue.Queue()
        self.context = 0
        self.compacted = None
        self.replays = False
        self.ambient = None
        self.inbox = queue.Queue()
        self.gate = threading.Lock()
        self.asking = False
        self.on_intervention = None

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, resume=None):
        self.stop()
        HOME.mkdir(parents=True, exist_ok=True)
        config = HOME / 'mcp.json'
        servers = {'win-fast': dot_server()}
        bolt = Path('C:/Users/fortd/work/bolt-browser/mcp/server.mjs')
        if bolt.exists():
            servers['bolt'] = {'command': 'node', 'args': [str(bolt)]}
        config.write_text(json.dumps({'mcpServers': servers}), encoding='utf-8')
        events = queue.Queue()
        cmd = stream_command(config, resume)
        self.replays = '--replay-user-messages' in cmd
        with open(HOME / 'claude.err', 'w', encoding='utf-8') as err:
            proc = subprocess.Popen(cmd, cwd=HOME, stdin=subprocess.PIPE,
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

    def ask(self, task, on_answer, on_working, on_progress=None, on_step=None):
        with self.gate:
            self.asking = True
        try:
            reply = self._ask(task, on_answer, on_working, on_progress, on_step)
        finally:
            with self.gate:
                self.asking = False
        waiting = []
        while not self.inbox.empty():
            waiting.append(self.inbox.get_nowait())
        for incoming in waiting:
            if self.on_intervention:
                self.on_intervention(incoming)
        return None if waiting else reply

    def intervene(self, task):
        with self.gate:
            if not self.asking:
                return False
            self.inbox.put(task)
            self.events.put({'type': 'bibble_intervention'})
            return True

    def _send(self, task):
        context, image = self.ambient.snapshot() if self.ambient and not task.startswith('/') else ('', None)
        self.proc.stdin.write(user_line(task, context, image))
        self.proc.stdin.flush()

    def _ask(self, task, on_answer, on_working, on_progress, on_step):
        proc, events = self.proc, self.events
        try:
            self._send(task)
        except (OSError, ValueError, AttributeError):
            return None
        deadline = time.monotonic() + TIMEOUT
        acted = answered = mine = False
        pending = None
        pending_t = 0.0
        current_task = task
        while True:
            try:
                incoming = self.inbox.get_nowait()
            except queue.Empty:
                incoming = None
            if incoming is not None:
                task = f'Der Nutzer greift ein: {incoming} (vorherige Aufgabe: {current_task})'
                current_task = incoming
                if self.on_intervention:
                    self.on_intervention(incoming)
                try:
                    proc.stdin.write(json.dumps({'type': 'control_request', 'request_id': str(time.monotonic_ns()),
                                                 'request': {'subtype': 'interrupt'}}) + '\n')
                    proc.stdin.flush()
                    self._send(task)
                except (OSError, ValueError, AttributeError):
                    return None
                deadline = time.monotonic() + TIMEOUT
                acted = answered = mine = False
                self.replays = True
                pending = None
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
            if kind == 'system' and event.get('subtype') == 'compact_boundary':
                self.compacted = event.get('compact_metadata') or {}
                self.context = 0
            if not mine:
                if own_replay(event, task):
                    mine = self.replays = True
                    if on_step:
                        on_step(THINK)
                    continue
                if replay_text(event) is not None:
                    self.replays = True
                    continue
                if self.replays:
                    continue
            if kind == 'result':
                with self.gate:
                    if not self.inbox.empty():
                        continue
                    self.asking = False
                    return result_of(event)
            if kind not in ('assistant', 'user'):
                continue
            if on_step and (step := claude_step(event)):
                on_step(step)
            if kind == 'assistant':
                self.context = context_of(event) or self.context
            acted = True
            detail = claude_status(event) if kind == 'assistant' else ''
            if detail and on_progress:
                on_progress(detail)
                answered = False
            text = final_text(event) if kind == 'assistant' and not detail else ''
            if text:
                pending, pending_t = text, time.monotonic()
            else:
                pending = None
                if answered:
                    answered = False
                    on_working()


class QuickContext:
    def __init__(self, context):
        self.context = context
        self.notes = []

    def snapshot(self):
        text, image = self.context.snapshot() if self.context else ('', None)
        if self.notes:
            text = '\n\n'.join(filter(None, (text, 'Zuletzt lokal ausgeführt (Schnell):\n' + '\n'.join(self.notes))))
        return text, image


class Runner:
    def __init__(self, on_change, context=None):
        self.tasks = queue.Queue()
        self.jobs = {}
        self.chats = {}
        self.current = None
        self.live = None
        self.started = time.monotonic()
        self.provider = selected_provider()
        self.running_provider = None
        self.codex = CodexChat(HOME.parent / 'bibble-codex')
        self.closing = False
        self.busy = False
        self.cancelled = False
        self.on_change = on_change
        self.quick_active = False
        self.quick_done = threading.Event()
        self.quick_result = None
        self.quick_context = QuickContext(context)
        self.engine = Engine()
        self.engine.ambient = self.quick_context
        self.codex.ambient = self.quick_context
        self.scribe = Scribe()
        self.memo = ''
        self.session, self.session_t = load_session()
        self.last_task = time.monotonic()
        self.restarted = True
        self.compact_retry = 0.0
        self.worker = threading.Thread(target=self._loop, daemon=True, name='win-fast-dot-runner')
        self.worker.start()

    @property
    def job(self):
        return self.jobs.get(self.provider)

    @property
    def chat(self):
        return self.chats.get(self.provider)

    def _queue_message(self, task, provider):
        chat = self.chats.get(provider)
        if not chat or not any(item['state'] in ('queued', 'working') for item in chat['items']):
            chat = self.chats[provider] = {'items': [], 't': 0.0}
        chat['items'].append({'task': task, 'state': 'queued', 'result': '', 'vault': False})
        chat['t'] = time.monotonic()

    def _take_message(self, task, provider):
        chat = self.chats.get(provider)
        item = None
        if chat:
            item = next((i for i in chat['items'] if i['state'] == 'queued' and i['task'] == task), None)
        if item is None:
            self._queue_message(task, provider)
            item = self.chats[provider]['items'][-1]
        self.current = item

    def switch(self):
        provider = 'Codex' if self.provider == 'Claude' else 'Claude'
        HOME.mkdir(parents=True, exist_ok=True)
        temporary = HOME / 'provider.tmp'
        temporary.write_text(provider, encoding='utf-8')
        temporary.replace(HOME / 'provider.txt')
        self.provider = provider
        self.on_change()

    def submit(self, task):
        self.last_task = time.monotonic()
        self._queue_message(task, self.provider)
        if (not getattr(self, 'busy', False) and self.running_provider is None and self.tasks.empty()
                and os.environ.get('WIN_FAST_DOT_QUICK') != '0' and quick.plan(task) is not None):
            self.busy = self.quick_active = True
            self.running_provider = self.provider
            self.cancelled = False
            self.started = time.monotonic()
            self.quick_done.clear()
            self.quick_result = None
            self.tasks.put(('quick', task, self.provider))
            threading.Thread(target=self._quick, args=(task, self.provider), daemon=True,
                             name='win-fast-dot-quick').start()
            return
        if self.provider == self.running_provider == 'Claude' and getattr(self, 'busy', False):
            if not getattr(self, 'quick_active', False) and self.engine.intervene(task):
                self.on_change()
                return
        if self.running_provider != self.provider:
            self._set(task, 'working', provider=self.provider)
        self.tasks.put(('task', task, self.provider))

    def _quick(self, task, provider):
        try:
            self._take_message(task, provider)
            self._set(task, 'working', provider=provider)
            self._step(task, 'Schnell', quick.describe(quick.plan(task)))
            if self.cancelled or self.closing:
                return
            reply = quick.run(task, lambda step: self._step(task, 'Schnell', step))
            if reply is not None and reply[0]:
                self.quick_result = reply
                ok, answer, step = reply
                if self.live is None or self.live.step != step:
                    self._step(task, 'Schnell', step)
                self.quick_context.notes = (self.quick_context.notes + [steps.short(f'{task}: {answer}', 240)])[-5:]
                log(task, 'done', answer, self.codex.directory if provider == 'Codex' else HOME)
                self._set(task, 'done', answer, provider=provider)
            elif reply is not None and 'Abgebrochen bei' in reply[1]:
                self.quick_context.notes = (self.quick_context.notes
                                            + [steps.short(f'{task}: teilweise erledigt: {reply[1]}', 240)])[-5:]
        except Exception as exc:
            note(f'quick failed: {exc}')
        finally:
            self.quick_done.set()

    def new_chat(self):
        self.tasks.put(('new', None, self.provider))

    def cancel(self):
        if self.busy and self.running_provider == self.provider:
            self.cancelled = True
            if getattr(self, 'quick_active', False):
                return
            proc = self.codex.proc if self.provider == 'Codex' else self.engine.proc
            _kill(proc)

    def shutdown(self):
        self.closing = self.cancelled = True
        _kill(self.codex.proc)
        self.engine.stop()
        self.tasks.put(('stop', None, self.provider))

    def _fresh(self):
        return self.session if self.session and time.time() - self.session_t < MEMORY else None

    def _warm(self, resume):
        try:
            self.engine.start(resume)
            return True
        except OSError as exc:
            note(f'engine start failed: {exc}')
            return False

    def _set(self, task, state, result='', vault=False, provider=None):
        provider = provider or self.running_provider or self.provider
        now = time.monotonic()
        self.jobs[provider] = {'task': task, 'state': state, 'result': result, 'vault': vault, 't': now}
        if task == '/new':
            self.chats[provider] = {'items': [{'task': None, 'state': state, 'result': result, 'vault': False}],
                                    't': now}
        elif provider == self.running_provider and self.current is not None and self.current['task'] == task:
            self.current.update(state=state, result=result, vault=vault)
            self.chats[provider]['t'] = now
        if provider == self.provider:
            self.on_change()

    def _step(self, task, provider, step):
        if not (self.cancelled or self.closing) and (self.running_provider == provider or
                provider == 'Schnell' and getattr(self, 'quick_active', False)):
            if browser_step(step) and time.monotonic() - getattr(self, 'browser_t', 0.0) > 1.5:
                self.browser_t = time.monotonic()
                threading.Thread(target=show_browser, daemon=True, name='win-fast-dot-browser').start()
            live = self.live
            if step == THINK and live and live.step.image is not None:
                return
            self.live = Live(provider, task, step, time.monotonic(), time.time(), self.started)
            self.on_change()

    def _progress(self, task, provider, text):
        if not (self.cancelled or self.closing) and self.running_provider == provider:
            self._set(task, 'working', provider=provider)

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
                kind, task, provider = self.tasks.get(timeout=5)
            except queue.Empty:
                self._compact()
                continue
            if self.closing:
                return
            if kind == 'quick':
                while not self.quick_done.wait(0.1):
                    if self.closing:
                        return
                self.quick_active = False
                if self.quick_result is not None or self.cancelled:
                    if self.cancelled:
                        self._set(task, 'error', 'stopped', provider=provider)
                    self.busy = False
                    self.running_provider = self.current = None
                    continue
            self.running_provider = provider
            if kind == 'new' and provider == 'Codex':
                try:
                    self.codex.reset()
                    self._set('/new', 'done', NEW_CHAT)
                except OSError as exc:
                    self._set('/new', 'error', str(exc))
                self.running_provider = None
                continue
            if kind == 'new':
                self.session, self.session_t = None, 0.0
                try:
                    (HOME / 'session.json').unlink()
                except OSError:
                    pass
                self._warm(None)
                self._set('/new', 'done', NEW_CHAT)
                self.running_provider = None
                continue
            self.cancelled = False
            self.started = time.monotonic()
            if kind != 'quick':
                self._take_message(task, provider)
            self._set(task, 'working')
            self.busy = True
            if provider == 'Codex':
                self.memo = ''
                try:
                    instructions = ('You are Bibble using Codex. Use only this Codex conversation for chat history. '
                                    + SYSTEM.format(vault=VAULT))
                    ok, result = self.codex.ask(task, dot_server(), instructions, TIMEOUT, tie_to_parent,
                                                _kill, lambda: self.cancelled or self.closing,
                                                lambda text, t=task, p=provider: self._progress(t, p, text),
                                                lambda step, t=task, p=provider: self._step(t, p, step))
                    if ok:
                        result, self.memo = split_vault(result)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    ok, result = False, f'Codex: {exc}'
            else:
                ok, result = self._run(task)
                task = self.current['task']
            self.busy = False
            if self.cancelled:
                ok, result = False, 'stopped'
            state = 'done' if ok else 'error'
            log(task, state, result, self.codex.directory if provider == 'Codex' else HOME)
            vault = bool(ok and self.memo)
            if vault:
                self.scribe.submit(task, result, self.memo, provider)
            self._set(task, state, result, vault)
            self.running_provider = self.current = self.live = None
            if not self.closing and not self.engine.alive():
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

        def progress(text):
            self._progress(task, 'Claude', text)

        def step(info):
            self._step(task, 'Claude', info)

        def intervene(incoming):
            nonlocal task
            self._set(task, 'done', 'Durch neue Nachricht unterbrochen.')
            task = incoming
            self._take_message(task, 'Claude')
            self._set(task, 'working')

        self.engine.on_intervention = intervene
        reply = self.engine.ask(task, answer, working, progress, step)
        if reply is None and not self.cancelled and self._fresh():
            note('engine lost before the task started, resuming the session')
            if self._warm(self._fresh()):
                reply = self.engine.ask(task, answer, working, progress, step)
        if reply is None and not self.cancelled:
            note('engine lost before the task started, opening a new session')
            self.session = None
            if self._warm(None):
                reply = self.engine.ask(task, answer, working, progress, step)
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
    u32.HideCaret.argtypes = [wintypes.HWND]
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    u32.GetKeyState.restype = ctypes.c_short
    u32.GetKeyState.argtypes = [ctypes.c_int]
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.GetClipboardData.restype = H
    u32.GetClipboardData.argtypes = [wintypes.UINT]
    u32.IsWindow.argtypes = [wintypes.HWND]
    u32.SetWindowLongPtrW.restype = ctypes.c_void_p
    u32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    u32.CallWindowProcW.restype = ctypes.c_ssize_t
    u32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u32.SendMessageW.restype = ctypes.c_ssize_t
    u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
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
    u32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t]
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
        if os.environ.get('WIN_FAST_DOT_QUICK') != '0':
            quick.warm()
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
        self.md_fonts = {}
        self.code_pad = round(4 * s) * SS
        self.bubble_h = 0
        self.bubble_edges = {0}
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
        self.bubble_lines = []
        self.scroll_y = self.scroll_goal = 0.0
        self.bubble_text = self.bubble_back = self.bubble_fade = self.bubble_plate = None
        self.backdrop = glass.Backdrop(threaded=True)
        self.glass_seen = 0
        self.slots = {'bar': glass.Slot(), 'bubble': glass.Slot()}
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
        self.switch_t = 0.0
        self.voice_until = 0.0
        self.voice_state = ''
        self.voice_result = None
        self.voice_error = None
        self.voice_submit = False
        self.recorder = voice.Recorder(on_limit=lambda: self._changed())
        self.transcriber = voice.Transcriber()
        self.surf = self.small
        threading.Thread(target=self._watch, daemon=True, name='win-fast-dot-watch').start()
        self.right = self.bottom = 0
        self._place()
        self._window()
        self.strip = StepStrip(self.u32, self.g32, self.k32, self.s)
        self.status_file = StatusFile(status_path())
        steps.RESOLVE = window_title
        self.ambient = ambient.Ambient() if ambient.enabled() else None
        if self.ambient:
            self.ambient.start()
        self.runner = Runner(self._changed, self.ambient)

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
        if glass.ENABLED:
            u32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
            u32.SetWindowDisplayAffinity(self.hwnd, 0x11)
        self.edit = u32.CreateWindowExW(0, 'EDIT', '', 0x40000000 | 0x10000000 | 0x0080, -16, -16, 4, 4,
                                        self.hwnd, None, hinst, None)
        u32.SendMessageW(self.edit, 0x00C5, MAX_TEXT, 0)
        self._edit_proc = WNDPROC(self._editproc)
        self._edit_old = u32.SetWindowLongPtrW(self.edit, -4, ctypes.cast(self._edit_proc, ctypes.c_void_p).value)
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
        watched = 0.0
        last = time.monotonic()
        while True:
            time.sleep(1.0)
            now = time.monotonic()
            gap, last = now - last, now
            late = now - self.frame_t > 3.0
            if late and not stalled:
                note(f'ui thread stalled in {self.where or "tick"}')
            stalled = late
            watched = watched + min(gap, 1.5) if late else 0.0
            runner = getattr(self, 'runner', None)
            reason = restart_reason(watched, runner.worker.is_alive() if runner else True)
            if reason and not (runner and runner.closing):
                self._restart(reason)

    def _restart(self, reason):
        note(f'self restart: {reason}', sync=True)
        environment = dict(os.environ, WIN_FAST_DOT_RESTART='1')
        executable = Path(sys.executable).with_name('pythonw.exe')
        if not executable.exists():
            executable = Path(sys.executable)
        try:
            subprocess.Popen([str(executable), '-m', 'win_fast.dot'], env=environment,
                             cwd=Path(__file__).resolve().parents[2], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=NO_WINDOW | subprocess.DETACHED_PROCESS)
        except OSError as exc:
            note(f'self restart failed: {exc}')
            return
        runner = getattr(self, 'runner', None)
        for proc in (runner.engine.proc, runner.codex.proc) if runner else ():
            try:
                if proc and proc.poll() is None:
                    proc.kill()
            except OSError:
                pass
        os._exit(1)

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

    def _over_bubble(self, x, y, margin=0):
        if self.bubble is None or self.ba <= 0.5:
            return False
        bottom = self.bottom - self.he - self.gap + round((1 - self.ba) * 8 * self.s)
        return (self.right - self.we - margin <= x <= self.right + margin
                and bottom - self.bubble.height - margin <= y <= bottom + margin)

    def _over(self, x, y):
        x0, y0, x1, y1 = pill_rect(min(1.0, self._eased()), self.right, self.bottom, self.w0, self.h0, self.we, self.he)
        g = (10 if self.p <= 0 else 6) * self.s
        return (x0 - g <= x <= x1 + g and y0 - g <= y <= y1 + g) or self._over_bubble(x, y, g)

    def _scroll_bubble(self, wp, lp):
        x = ctypes.c_short(lp & 0xFFFF).value
        y = ctypes.c_short((lp >> 16) & 0xFFFF).value
        limit = self._scroll_limit()
        if limit <= 0 or not self._over_bubble(x, y):
            return False
        delta = ctypes.c_short((wp >> 16) & 0xFFFF).value
        self.scroll_goal = max(0.0, min(limit, self.scroll_goal - delta / 120 * SCROLL_LINES * self.line_h))
        self.dirty = True
        return True

    def _scroll_limit(self):
        return max(0, self.bubble_h - MAX_LINES * self.line_h)

    def _md_font(self, style):
        mono = 'c' in style or 'k' in style
        key = ('m' if mono else '') + ('b' if 'b' in style else '') + ('i' if 'i' in style else '')
        size = 13 if mono else 15.5 if 'h' in style else 14
        font = self.md_fonts.get((key, size))
        if font is None:
            from PIL import ImageFont
            try:
                font = ImageFont.truetype(os.path.join(os.path.dirname(FONT_TEXT), FONT_FILES[key]),
                                          round(size * self.s) * SS)
            except OSError:
                font = self.font
            self.md_fonts[(key, size)] = font
        return font

    def _measure(self, text, style=''):
        width = self._md_font(style).getlength(text)
        return width + 2 * self.code_pad if 'c' in style else width

    def _scroll_step(self, dt):
        diff = self.scroll_goal - self.scroll_y
        if not diff:
            return False
        self.scroll_y = self.scroll_goal if abs(diff) < 0.5 else self.scroll_y + diff * (1 - math.exp(-dt * SCROLL_EASE))
        return True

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
        threading.Thread(target=lambda: (u.mouse_event(0x0002, 0, 0, 0, 0), u.mouse_event(0x0004, 0, 0, 0, 0)),
                         daemon=True).start()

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
        chat = self.runner.chat
        if not chat or not chat['items']:
            return None
        items = tuple((i['task'], i['state'], i['result'], bool(i['vault'])) for i in list(chat['items']))
        busy = any(state in ('queued', 'working') for _, state, _, _ in items)
        if not busy and now - chat['t'] >= MEMORY:
            return None
        return self.runner.provider, items

    def _placeholder(self, now):
        job = self.runner.job
        if self.voice_state == 'listening':
            if not getattr(self.recorder, 'ready', True):
                return 'Mikrofon', 'startet'
            return 'Hört zu', 'Klick aufs Mikrofon oder Enter, Esc bricht ab'
        if self.voice_state == 'transcribing':
            return 'Schreibt', 'Sprache wird erkannt'
        if self.voice_error:
            return 'Mikrofon', self.voice_error[0]
        if job and job['state'] == 'working':
            return '', ''
        if not self.focused and self.hover_t is not None and now - self.hover_t > 1.3:
            return '', CLICK_HINT
        return '', 'Aufgabe für Bibble'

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
        if self.voice_state == 'listening':
            self._voice_stop(cancel=True)
        self.suppress = True
        self.pinned = False
        self.peek_until = 0.0
        self.voice_until = 0.0

    def _submit(self):
        task = self.field.text.strip()
        if not task:
            return
        self.field.clear()
        self._push()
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

    def _pull(self):
        u = self.u32
        n = u.GetWindowTextLengthW(self.edit)
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(self.edit, buf, n + 1)
        text = buf.value
        caret = caret_index(text, (u.SendMessageW(self.edit, 0x00B0, 0, 0) >> 16) & 0xFFFF)
        if text != self.field.text or caret != self.field.caret:
            if text != self.field.text and self.voice_until:
                self.voice_until = time.monotonic() + 15.0
            self.field.text, self.field.caret = text, caret
            self._typed()

    def _push(self):
        u = self.u32
        u.SetWindowTextW(self.edit, self.field.text)
        at = len(self.field.text[:self.field.caret].encode('utf-16-le')) // 2
        u.SendMessageW(self.edit, 0x00B1, at, at)

    def _voice(self):
        self.pinned = True
        self.suppress = False
        self.dirty = True
        self.u32.SetFocus(self.edit)
        if self.voice_state == 'listening':
            self._voice_stop()
        elif not self.voice_state:
            self._voice_start()

    def _voice_start(self):
        self.voice_submit = False
        self.voice_error = None
        try:
            self.recorder.start()
        except OSError as exc:
            self._voice_fail(str(exc))
            return
        self.voice_state = 'listening'
        self.voice_until = time.monotonic() + 3600.0
        self.transcriber.warm()
        note('voice listening')

    def _voice_stop(self, cancel=False):
        if self.voice_state != 'listening':
            return
        self.voice_state = '' if cancel else 'transcribing'
        threading.Thread(target=self._voice_work, args=(cancel,), daemon=True, name='win-fast-voice').start()
        if cancel:
            self.voice_until = 0.0
            note('voice cancelled')

    def _voice_work(self, cancel):
        try:
            pcm = self.recorder.stop()
            if cancel:
                return
            t0 = time.monotonic()
            text = self.transcriber.transcribe(pcm)
            note(f'voice {len(pcm) / 32000:.1f}s audio -> {len(text)} chars in {time.monotonic() - t0:.1f}s')
            self.voice_result = ('ok', text)
        except Exception as exc:
            note(f'voice failed: {exc}')
            self.voice_result = ('error', str(exc))
        self._changed()

    def _voice_fail(self, message):
        self.voice_state = ''
        self.voice_until = 0.0
        self.voice_error = (message, time.monotonic() + 6.0)
        self.dirty = True
        note(f'voice failed: {message}')

    def _voice_finish(self):
        kind, text = self.voice_result
        self.voice_result = None
        self.voice_state = ''
        self.voice_until = 0.0
        if kind == 'error':
            self._voice_fail(text)
            return
        f = self.field
        f.text, f.caret = voice.join_text(f.text[:f.caret], text, f.text[f.caret:])
        self._push()
        self._typed()
        if self.voice_submit and f.text.strip():
            self._submit()

    def _editproc(self, hwnd, msg, wp, lp):
        try:
            if msg == 0x020A and self._scroll_bubble(wp, lp):
                return 0
            if msg == 0x0007:
                result = self.u32.CallWindowProcW(self._edit_old, hwnd, msg, wp, lp)
                self.u32.HideCaret(hwnd)
                return result
            if msg in (0x0100, 0x0102) and self.suppress:
                return 0
            if msg == 0x0100:
                self.keys += 1
                if wp == 0x0D:
                    self._pull()
                    if self.voice_state:
                        self.voice_submit = True
                        self._voice_stop()
                    else:
                        self._submit()
                    return 0
                if wp == 0x1B:
                    self._pull()
                    if self.voice_state == 'listening':
                        self._voice_stop(cancel=True)
                    else:
                        self._escape()
                    return 0
                if wp == 0x20 and VOICE and self.u32.GetKeyState(0x11) < 0:
                    self._voice()
                    return 0
                if wp == 0x08 and self.u32.GetKeyState(0x11) < 0:
                    self._pull()
                    self.field.backspace(True)
                    self._push()
                    self._typed()
                    return 0
            if msg == 0x0102:
                if wp in (10, 13, 27, 127) or (wp == 0x20 and VOICE and self.u32.GetKeyState(0x11) < 0):
                    return 0
                self.chars += 1
        except Exception:
            pass
        return self.u32.CallWindowProcW(self._edit_old, hwnd, msg, wp, lp)

    def _wndproc(self, hwnd, msg, wp, lp):
        try:
            if msg == 0x020A and self._scroll_bubble(wp, lp):
                return 0
            if msg == 0x0007:
                self.u32.SetFocus(self.edit)
                return 0
            if msg == 0x0201:
                synthetic = time.monotonic() - self.synthetic_t < 0.5
                self.synthetic_t = 0.0
                note(f'click synthetic={synthetic}')
                self.suppress = False
                self._activate()
                self.u32.SetFocus(self.edit)
                if not synthetic and self.p >= 1:
                    x, y = ctypes.c_short(lp & 0xFFFF).value, ctypes.c_short((lp >> 16) & 0xFFFF).value
                    mx, my, r = mic_spot(self.surf.w, self.surf.h, self.pad, self.he, self.s)
                    px, py, pr = provider_spot(self.surf.w, self.surf.h, self.pad, self.he, self.we, self.s)
                    if math.hypot(x - px, y - py) <= pr:
                        self.runner.switch()
                        self.switch_t = time.monotonic()
                        self.dirty = True
                        note(f'provider switched to {self.runner.provider}')
                    elif VOICE and math.hypot(x - mx, y - my) <= r:
                        self._voice()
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
        self._pull()
        if self.voice_result is not None:
            self._voice_finish()
        if self.voice_state == 'listening' and not self.recorder.running:
            self._voice_stop()
        if self.voice_error and now >= self.voice_error[1]:
            self.voice_error = None
            self.dirty = True
        if self.voice_state:
            self.dirty = True
        if now >= self.next_place:
            self.next_place = now + 2.0
            self._place()
            self.blocked = self._fullscreen()
            if self.visible:
                u.SetWindowPos(self.hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
            if self.strip.visible:
                u.SetWindowPos(self.strip.hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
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
        self.hover_t, self.leave_t, hovering, lingering = hover_update(
            self.hover_t, self.leave_t, now, over, self.target, self.suppress, self.blocked)
        grace = now - max(self.leave_t or 0.0, self.caret_t) < GRACE
        keep = focused and not self.suppress and (bool(self.field.text) or self.pinned or grace)
        if now < self.peek_until:
            if hovering:
                self.peek_seen = True
            elif self.peek_seen and not over and not lingering:
                self.peek_until = 0.0
        if self.voice_until and now >= self.voice_until:
            self.voice_until = 0.0
            self.dirty = True
        voice = bool(self.voice_until) and not self.suppress
        want = 1 if (hovering or keep or lingering or voice or now < self.peek_until) and not self.blocked else 0
        if hovering and not self.was_hovering:
            note(f'hover focused={focused} fg={self._class(u.GetForegroundWindow())}')
            self.focus_until = now + 1.2
            self.focus_next = now
            self.focus_tries = 0
        if hovering and not focused and self.focus_next <= now < self.focus_until:
            if self.p >= 1 and self.focus_tries <= 3:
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
            if want:
                self._content_image(now)
            else:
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
            self.scroll_y = self.scroll_goal = 0.0
            self.bubble_lines = []
            self.bubble_h = 0
            self.bubble = None
            if answer:
                inner = (self.we - 2 * self.bpad) * SS
                self.bubble_lines = bubble_rows(answer[1], inner, self._measure)
                if self.bubble_lines:
                    self._bubble_layers()
                    self.bubble = self._bubble()
            self.dirty = True
        scrolling = self.bubble is not None and self._scroll_step(min(dt, 1 / 60))
        if scrolling:
            self.bubble = self._bubble()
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
        if glass.ENABLED and self.visible and self.backdrop.version != self.glass_seen:
            self.glass_seen = self.backdrop.version
            self.dirty = True
        if glass.ENABLED and any([slot.take() for slot in self.slots.values()]):
            self.dirty = True
        if self.visible and (moving or fading or bubbling or scaling or shaking or spinning or scrolling or self.dirty):
            self._render(now, status)
            self.dirty = False
        if self.alpha <= 0 and self.visible:
            u.ShowWindow(self.hwnd, 0)
            self.visible = False
        live = self.runner.live
        if live and live.provider == 'Schnell' and not self.runner.quick_active and now - live.t > 1:
            self.runner.live = None
        stepping = self.strip.frame(now, self.runner.live, self.status_file.read(), not self.blocked, (pt.x, pt.y))
        if (moving or self.p != self.target or fading or bubbling or scaling or shaking or scrolling or near > 0
                or stepping or (spinning and self.p > 0)):
            self.interval = 1 / 60
        elif spinning or self.p > 0:
            self.interval = 1 / 30
        else:
            self.interval = 0.07
        if self.voice_state:
            self.interval = min(self.interval, 1 / 30)

    def _bubble_layers(self):
        from PIL import Image, ImageDraw
        s, ss = self.s, SS
        u = s * ss
        tops, y = [], 0
        for row in self.bubble_lines:
            tops.append(y)
            y += round(row.h * self.line_h)
        total = self.bubble_h = y
        self.bubble_edges = set(tops) | {total}
        view = min(total, MAX_LINES * self.line_h)
        h = 2 * self.bpad + view
        back = Image.new('RGBA', (self.we * ss, h * ss), (0, 0, 0, 0))
        mine = self.bubble_lines[0].kind == 'user'
        ImageDraw.Draw(back).rounded_rectangle(
            [0, 0, self.we * ss - 1, h * ss - 1], radius=18 * u, fill=(8, 8, 10, 238) if mine else (0, 0, 0, 245),
            outline=None if glass.ENABLED else (255, 255, 255, 225) if mine else None,
            width=0 if glass.ENABLED or not mine else max(1, round(1.3 * u)))
        self.bubble_plate = back.reduce(ss)
        if glass.ENABLED:
            back = Image.new('RGBA', back.size, (0, 0, 0, 0))
        text = Image.new('RGBA', (self.we * ss, total * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(text)
        left, right = self.bpad * ss, (self.we - self.bpad) * ss
        blocks = []
        for n, row in enumerate(self.bubble_lines):
            if row.block in ('code', 'quote') and blocks and blocks[-1][0] == row.block and blocks[-1][2] == n:
                blocks[-1][2] = n + 1
            elif row.block in ('code', 'quote'):
                blocks.append([row.block, n, n + 1])
        for block, first, end in blocks:
            y0 = tops[first] * ss
            y1 = (tops[end] if end < len(tops) else total) * ss
            if block == 'code':
                d.rounded_rectangle([left - 4 * u, y0, right, y1 - 1], radius=7 * u, fill=(255, 255, 255, 22))
            else:
                d.rounded_rectangle([left, y0 + 2 * u, left + 2.5 * u, y1 - 2 * u], radius=1.25 * u,
                                    fill=(255, 255, 255, 80))
        for row, top in zip(self.bubble_lines, tops):
            cy = (top + row.h * self.line_h / 2) * ss
            if row.block == 'rule':
                d.line([left, cy, right, cy], fill=(255, 255, 255, 50), width=max(1, round(u)))
                continue
            for x, style, part in row.segs:
                if row.kind == 'note':
                    d.text((left + x, (top + self.line_h * 0.55) * ss), part, font=self.font_label,
                           fill=(255, 255, 255, 135), anchor='lm')
                    continue
                font = self._md_font(style)
                fill = (255, 255, 255, 238)
                if row.kind == 'error':
                    fill = COLORS['error'] + (255,)
                elif 'l' in style:
                    fill = (125, 175, 255, 255)
                elif 's' in style or row.block == 'quote':
                    fill = (255, 255, 255, 150)
                elif row.block in ('code', 'table') or 'c' in style:
                    fill = (232, 232, 238, 255)
                elif 'h' in style:
                    fill = (255, 255, 255, 255)
                at = left + x
                if 'c' in style:
                    w = font.getlength(part) + 2 * self.code_pad
                    d.rounded_rectangle([at, cy - 8.5 * u, at + w, cy + 8.5 * u], radius=4.5 * u,
                                        fill=(255, 255, 255, 30))
                    at += self.code_pad
                d.text((at, cy), part, font=font, fill=fill, anchor='lm')
                if 's' in style:
                    d.line([at, cy, at + font.getlength(part), cy], fill=fill, width=max(1, round(u)))
        self.bubble_back, self.bubble_text = back.reduce(ss), text.reduce(ss)
        self.bubble_fade = None
        if total > view:
            fade = Image.new('L', (1, view), 255)
            edge = max(1, round(SCROLL_FADE * s))
            for i in range(edge):
                v = round(255 * (i + 1) / (edge + 1))
                fade.putpixel((0, i), v)
                fade.putpixel((0, view - 1 - i), v)
            self.bubble_fade = fade.resize((self.we, view))

    def _bubble(self):
        from PIL import Image, ImageChops, ImageDraw
        img = self.bubble_back.copy()
        view = img.height - 2 * self.bpad
        top = min(max(0, round(self.scroll_y)), self.bubble_text.height - view)
        part = self.bubble_text.crop((0, top, self.we, top + view))
        if self.bubble_fade is not None and not {top, top + view} <= self.bubble_edges:
            r, g, b, a = part.split()
            fade = self.bubble_fade
            if top <= 0:
                fade = fade.copy()
                fade.paste(255, (0, 0, self.we, view // 2))
            if top >= self.bubble_text.height - view:
                fade = fade.copy()
                fade.paste(255, (0, view // 2, self.we, view))
            part = Image.merge('RGBA', (r, g, b, ImageChops.multiply(a, fade)))
        img.alpha_composite(part, (0, self.bpad))
        limit = self._scroll_limit()
        if limit > 0:
            ss, u = SS, self.s * SS
            w = round(4 * self.s) * ss
            track_h = view * ss
            strip = Image.new('RGBA', (w, track_h), (0, 0, 0, 0))
            d = ImageDraw.Draw(strip)
            thumb_h = max(12 * u, track_h * view / self.bubble_text.height)
            thumb_y = (track_h - thumb_h) * min(1.0, max(0.0, self.scroll_y / limit))
            d.rounded_rectangle([w - 2.5 * u, 0, w, track_h], radius=1.25 * u, fill=(47, 47, 52, 255))
            d.rounded_rectangle([w - 2.5 * u, thumb_y, w, thumb_y + thumb_h], radius=1.25 * u, fill=(151, 151, 160, 255))
            img.alpha_composite(strip.reduce(ss), (round(self.we - self.bpad / 2) - w // ss, self.bpad))
        return img

    def _light_layer(self, hw, hh, status, now, dim, tint=None, mix=0.0):
        from PIL import Image, ImageDraw, ImageFilter
        u = self.s * SS
        pad = round(5 * u)
        W = SS * math.ceil((2 * hw + 2 * pad) / SS)
        H = SS * math.ceil((2 * hh + 2 * pad) / SS)
        x0, y0 = (W - 2 * hw) / 2, (H - 2 * hh) / 2
        x1, y1 = W - x0, H - y0
        layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        if glass.ENABLED:
            if mix > 0:
                base = (tint or (240, 240, 244)) if status in ('idle', 'working') else COLORS.get(status, (240, 240, 244))
                ImageDraw.Draw(layer).rounded_rectangle([x0, y0, x1, y1], radius=hh,
                                                        fill=tuple(base) + (round(255 * min(1.0, mix)),))
            return layer
        rim = 1.6 * u
        ImageDraw.Draw(layer).rounded_rectangle([x0 - rim, y0 - rim, x1 + rim, y1 + rim], radius=hh + rim,
                                                fill=(0, 0, 0, 170))
        if status == 'working' and mix < 0.5:
            strip = Image.new('RGBA', (W, H), (0, 0, 0, 0))
            sd = ImageDraw.Draw(strip)
            span = x1 - x0
            pos = x0 + span * (-0.25 + 1.5 * ((now % 1.15) / 1.15))
            sigma = span * 0.22
            top = tint or (255, 255, 258)
            for x in range(int(x0), int(x1) + 1):
                g = math.exp(-((x - pos) / sigma) ** 2)
                sd.line([(x, y0), (x, y1)], fill=tuple(min(255, round(58 + (c - 58) * g)) for c in top) + (255,))
            mask = Image.new('L', (W, H), 0)
            ImageDraw.Draw(mask).rounded_rectangle([x0, y0, x1, y1], radius=hh, fill=255)
            strip.putalpha(mask)
            layer.alpha_composite(strip)
        else:
            base = (tint or (240, 240, 244)) if status in ('idle', 'working') else COLORS[status]
            if tint and mix > 0:
                base = tuple(round(b + (c - b) * mix) for b, c in zip(base, tint))
            col = tuple(round(c * (1 - 0.5 * dim)) for c in base)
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
        bg = self._backdrop(self.small, now) if w == self.small.w else None
        if bg is None:
            if w == self.small.w:
                ImageDraw.Draw(img).rounded_rectangle([x0, y0 + 1.5 * u, x1, y1 + 1.5 * u], radius=ph / 2,
                                                      fill=(0, 0, 0, 130))
                img = img.filter(ImageFilter.GaussianBlur(2.0 * u))
            d = ImageDraw.Draw(img)
            d.rounded_rectangle([x0, y0, x1, y1], radius=ph / 2, fill=(10, 10, 12, round(238 + 17 * shut)),
                                outline=(255, 255, 255, round(32 + 76 * shut)), width=max(1, round(u * 0.8)))
        dim = max(0.0, min(1.0, (1 - self.scale) / (1 - REST_SCALE))) * shut if status == 'idle' else 0.0
        local = grow * (1 - k) + k
        layer = self._light_layer(7 * u * local, (1.5 + 0.2 * k) * u * local, status, now, dim,
                                  PROVIDER_COLORS.get(self.runner.provider), 0.0)
        img.alpha_composite(layer, (max(0, int(x0 + cw / 2 * (1 - k) + 22 * u * k - layer.width / 2)),
                                    max(0, int(y0 + ph / 2 - layer.height / 2))))
        d = ImageDraw.Draw(img)
        reveal = max(0.0, min(1.0, (self.p - 0.45) / 0.4))
        if reveal > 0:
            self._content(img, d, x0, y0, x1, ph, now, reveal)
        out = img.reduce(ss)
        if bg is None:
            return out
        tone, amount = PILL_TINT.get(status, (glass.DARK, 0.0))
        pane, at = glass.pane(bg, x0 / ss, y0 / ss, x1 / ss, y1 / ss, ph / ss / 2, tint=tone, amount=amount,
                              shadow=0.3, spread=2 * s, version=(self.backdrop.version, w, h))
        if pane is None:
            return out
        base = Image.new('RGBA', out.size, (0, 0, 0, 0))
        base.alpha_composite(pane, at)
        base.alpha_composite(out)
        return base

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

    def _spinner(self, tint, now, mix):
        from PIL import Image, ImageDraw
        u = self.s * SS
        size = round(22 * self.s) * SS
        layer = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        r = 8.6 * u
        c = size / 2
        lw = max(1, round(1.6 * u))
        alpha = round(255 * (mix - 0.5) * 2)
        d.ellipse([c - r, c - r, c + r, c + r], outline=tint + (round(alpha * 0.22),), width=lw)
        start = (now * 400) % 360
        d.arc([c - r, c - r, c + r, c + r], start, start + 100, fill=tint + (alpha,), width=lw)
        return layer.reduce(SS)

    def _content_image(self, now):
        from PIL import Image, ImageDraw
        live = (round(min(1.0, self.recorder.level * 12) * 8) if self.voice_state == 'listening'
                else int(now * 12) if self.voice_state == 'transcribing' else 0)
        key = (self.runner.provider, self.field.text, self.field.caret, self.focused, self.blink, self._placeholder(now), self._chip(),
               self.voice_state, live, getattr(self.recorder, 'ready', True))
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
        bg = self._backdrop(surf, now)
        if bg is None:
            body, at = self._body(x0, y0, x1, y1, shut, 2 if 0 < self.p < 1 or dx else SS)
            img.alpha_composite(body, at)
        else:
            fx0, fy0 = x1 - self.we, y1 - self.he
            dark = glass.readable(bg[max(0, int(fy0)):max(1, int(y1)), max(0, int(fx0)):max(1, int(x1))])
            dark = round(dark * 20) / 20
            shape = (round(fx0 * 4), round(fy0 * 4), round(x1 * 4), round(y1 * 4), surf.w, surf.h)
            pane, at = self.slots['bar'].get(shape, (self.backdrop.version, dark), lambda: glass.pane(
                bg, fx0, fy0, x1, y1, self.he / 2, amount=dark, shadow=0.3, spread=2 * s))
            if pane is None:
                at = (max(0, int(fx0)), max(0, int(fy0)))
                pane = glass.plain((int(x1) + 1 - at[0], int(y1) + 1 - at[1]), at, fx0, fy0, x1, y1, self.he / 2,
                                   amount=dark)
            if pane is not None:
                if x1 - x0 < self.we - 0.5 or y1 - y0 < self.he - 0.5:
                    pane = glass.clip(pane, at, x0, y0, x1, y1, (y1 - y0) / 2)
                img.alpha_composite(pane, at)
        local = grow * (1 - k) + k
        dim = max(0.0, min(1.0, (1 - self.scale) / (1 - REST_SCALE))) * shut if status == 'idle' else 0.0
        tint = PROVIDER_COLORS.get(self.runner.provider)
        mix = max(0.0, min(1.0, (k - 0.15) / 0.6))
        hw = (7 + (5.2 - 7) * mix) * s * SS * local
        hh = (1.5 + (5.2 - 1.5) * mix) * s * SS * local
        pop = 0.0
        if self.switch_t:
            st = now - self.switch_t
            pop = math.sin(min(1.0, st / 0.28) * math.pi) * 0.35 if st < 0.28 else 0.0
            if st >= 0.28:
                self.switch_t = 0.0
        hw, hh = hw * (1 + pop), hh * (1 + pop)
        light = self._light_layer(hw, hh, status, now, dim, tint, mix).reduce(SS)
        cx = x0 + cw / 2 * (1 - k) + 22 * s * k
        cy = (y0 + y1) / 2
        img.alpha_composite(light, (max(0, round(cx - light.width / 2)), max(0, round(cy - light.height / 2))))
        if status == 'working' and mix >= 0.5:
            img.alpha_composite(self._spinner(tint, now, mix), (max(0, round(cx - 11 * s)), max(0, round(cy - 11 * s))))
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
            bx = surf.w - self.pad - self.we
            y = surf.h - self.pad - self.he - self.gap - layer.height
            if bg is not None:
                y = max(0, y)
                dark = round(glass.readable(bg[y:y + layer.height, bx:bx + self.we]) * 20) / 20
                shape = (bx, y, self.we, layer.height, surf.w, surf.h)
                pane, at = self.slots['bubble'].get(shape, (self.backdrop.version, dark), lambda: glass.pane(
                    bg, bx, y, bx + self.we, y + layer.height, 18 * s, amount=dark, shadow=0.3, spread=2 * s,
                    bezel=21 * s))
                if pane is None:
                    at = (bx, y)
                    pane = glass.plain((self.we, layer.height), at, bx, y, bx + self.we, y + layer.height, 18 * s,
                                       amount=dark)
                if pane is not None:
                    img.alpha_composite(glass.fade(pane, self.ba), at)
            else:
                y += round((1 - self.ba) * 8 * s)
                if glass.ENABLED and self.bubble_plate is not None:
                    img.alpha_composite(glass.fade(self.bubble_plate, self.ba), (bx, max(0, y)))
            if self.ba < 1:
                layer = layer.copy()
                layer.putalpha(layer.getchannel('A').point(lambda v, a=self.ba: int(v * a)))
            img.alpha_composite(layer, (bx, max(0, y)))
        return img

    def _surface_box(self, surf):
        return (self.right + self.pad - surf.w, self.bottom + self.pad - surf.h, surf.w, surf.h)

    def _backdrop(self, surf, now):
        if not glass.ENABLED:
            return None
        try:
            data = self.backdrop.get(self._surface_box(self.big), now)
        except Exception as exc:
            note(f'glass backdrop failed: {exc}')
            return None
        if data is None or data.shape[0] < surf.h or data.shape[1] < surf.w:
            return None
        return data[data.shape[0] - surf.h:, data.shape[1] - surf.w:]

    def _render(self, now, status):
        if self.p <= 0 and self.ba <= 0:
            surf = self.small
            img = self._pill(surf.w, surf.h, now, status)
        else:
            surf = self.big if self.bubble is not None and self.ba > 0 else self.mid
            img = self._frame(surf, now, status)
        data = img.tobytes('raw', 'BGRa')
        ctypes.memmove(surf.bits, data, len(data))
        self.surf = surf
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
        if VOICE:
            mx, r = x1 - 26 * u, 12 * u
            if self.voice_state == 'listening':
                k = min(1.0, self.recorder.level * 12)
                d.ellipse([mx - r, cy - r, mx + r, cy + r], fill=(255, 255, 255, round(40 * a)))
                rr = r + (1.5 + 4.5 * k) * u
                d.ellipse([mx - rr, cy - rr, mx + rr, cy + rr], outline=(255, 255, 255, round((60 + 150 * k) * a)),
                          width=max(1, round(1.4 * u)))
            elif self.voice_state == 'transcribing':
                start = (now * 400) % 360
                d.ellipse([mx - r, cy - r, mx + r, cy + r], outline=(255, 255, 255, round(40 * a)), width=max(1, round(1.4 * u)))
                d.arc([mx - r, cy - r, mx + r, cy + r], start, start + 100, fill=(255, 255, 255, round(230 * a)),
                      width=max(1, round(1.4 * u)))
            tone = (255, 255, 255, round((240 if self.voice_state else 150) * a))
            lw = max(1, round(1.5 * u))
            d.rounded_rectangle([mx - 2.6 * u, cy - 6.5 * u, mx + 2.6 * u, cy + 1.5 * u], radius=2.6 * u, fill=tone)
            d.arc([mx - 5.2 * u, cy - 4.5 * u, mx + 5.2 * u, cy + 4.6 * u], 0, 180, fill=tone, width=lw)
            d.line([mx, cy + 4.6 * u, mx, cy + 7.2 * u], fill=tone, width=lw)
        right = x1 - (44 if VOICE else 14) * u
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
    deadline = time.monotonic() + (5 if os.environ.pop('WIN_FAST_DOT_RESTART', '') == '1' else 0)
    while True:
        mutex = k32.CreateMutexW(None, False, 'Local\\win-fast-dot')
        if ctypes.get_last_error() != 183:
            break
        k32.CloseHandle(mutex)
        if time.monotonic() >= deadline:
            return
        time.sleep(0.1)
    dot = Dot()
    msg = wintypes.MSG()
    winmm = ctypes.WinDLL('winmm')
    dwm = ctypes.WinDLL('dwmapi')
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
            if dot.interval < 0.02 and dwm.DwmFlush() == 0:
                continue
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
        if dot.ambient:
            dot.ambient.stop()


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
