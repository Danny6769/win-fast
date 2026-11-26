import ctypes
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from win_fast import actions, uia

HERE = Path(__file__).parent
WIN = 'win-fast setbed'
u32 = ctypes.windll.user32


def pointer():
    p = wintypes.POINT()
    u32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def sel(name, kind):
    return {'name': name, 'type': kind, 'window': WIN}


def wait_window(timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if any(w[1] == WIN for w in uia._top_windows()):
            return True
        time.sleep(0.1)
    return False


def label():
    text = uia.ui_tree(WIN, name='Ergebnis', type='Text')
    return next((ln.split('|')[2] for ln in text.splitlines()[1:] if 'Ergebnis' in ln), '')


def body():
    before = u32.GetForegroundWindow()
    proc = subprocess.Popen(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden',
                             '-File', str(HERE / 'testbed_set.ps1')], creationflags=0x08000000)
    try:
        assert wait_window(), 'setbed did not open'
        time.sleep(0.6)
        if before:
            try:
                uia.focus_window(str(before))
            except uia.UIError as exc:
                print('note: could not restore previous foreground:', exc)
        time.sleep(0.3)
        fg0, mouse0 = u32.GetForegroundWindow(), pointer()
        tree = uia.ui_tree(WIN)
        print(tree)
        assert '|disabled' in next(ln for ln in tree.splitlines() if 'Gesperrt' in ln), 'disabled flag missing'
        steps = [
            {'set': 'Hallo ohne Fokus', 'into': sel('Eingabe', 'Edit')},
            {'set': True, 'into': sel('Newsletter', 'CheckBox')},
            {'set': 65, 'into': sel('Lautstaerke', 'Slider')},
            {'set': 'Blau', 'into': sel('Farbe', 'ComboBox')},
            {'scroll': sel('Zeilen', 'List'), 'by': 'bottom'},
        ]
        t = time.perf_counter()
        ok, lines, _, _, _ = actions.run_steps(steps)
        took = time.perf_counter() - t
        print('\n'.join(lines))
        time.sleep(0.5)
        result = label()
        print(result)
        fg1, mouse1 = u32.GetForegroundWindow(), pointer()
        print(f'steps ok={ok} in {took:.2f}s; foreground unchanged={fg0 == fg1} ({uia.window_title(fg0)!r} -> {uia.window_title(fg1)!r}); pointer moved={mouse0 != mouse1}')
        assert fg0 == fg1 and mouse0 == mouse1 and 'fokus=False' in result, 'focus or pointer was taken'
        for part in ('text=Hallo ohne Fokus', 'haken=True', 'regler=65', 'farbe=Blau'):
            assert part in result, f'missing {part}'
        top = int(result.split('top=')[1].split()[0])
        assert top > 50, f'list not at bottom: top={top}'
        ok2, lines2, _, _, _ = actions.run_steps([{'scroll': sel('Zeile 3', 'ListItem'), 'by': 'view'},
                                                  {'set': False, 'into': sel('Newsletter', 'CheckBox')}])
        print('\n'.join(lines2))
        time.sleep(0.5)
        result2 = label()
        print(result2)
        assert ok2 and 'haken=False' in result2 and int(result2.split('top=')[1].split()[0]) <= 3, 'view/uncheck failed'
        return 'PASS'
    finally:
        try:
            actions.invoke(sel('Schliessen', 'Button'))
        except Exception:
            proc.kill()


print(uia.on_ui_thread(body))
sys.exit(0)
