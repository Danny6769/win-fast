from collections import namedtuple

import pytest

from win_fast import steps
from win_fast.steps import THINK, Step, claude_step, codex_step, command_step, tool_step
from win_fast.stepview import ALERT_HOLD, Review

Live = namedtuple('Live', 'provider task step t wall start')


@pytest.mark.parametrize('command, text', [
    ('Start-Process mspaint', 'öffnet Paint'),
    ('Start-Process -FilePath "C:\\Program Files\\Aurum\\Aurum.exe" -ArgumentList x', 'öffnet Aurum'),
    ('start "" "C:\\Users\\x\\Kino_Stufen_2.pdf"', 'öffnet Kino_Stufen_2.pdf'),
    ('Invoke-Item C:\\x\\notiz.docx', 'öffnet notiz.docx'),
    ('explorer.exe C:\\Users\\fortd\\Downloads', 'öffnet Downloads'),
    ('& "C:\\Tools\\code.exe" .', 'öffnet VS Code'),
    ('.venv/Scripts/python -m pytest -q', 'testet'),
    ('git commit -m "x"', 'committet'),
    ('git push origin main', 'lädt auf GitHub hoch'),
    ('git status --short', 'prüft Git'),
    ('pip install requests', 'installiert requests'),
    ('npm run build', 'baut das Projekt'),
    ('python tools/render.py --fast', 'führt render.py aus'),
    ('Remove-Item -Recurse C:\\tmp\\alt', 'löscht alt'),
    ('Set-Content -Path C:\\x\\main.py -Value 1', 'schreibt Code · main.py'),
    ('Get-Content C:\\x\\log.txt -Tail 5', 'liest log.txt'),
    ('Stop-Process -Name mspaint', 'beendet Paint'),
    ('Get-Process | Select-Object Name', 'schaut, was läuft'),
    ('weird-tool --flag', 'Befehl: weird-tool --flag'),
])
def test_commands_say_what_happens(command, text):
    assert command_step(command).text == text


def test_command_falls_back_to_description():
    assert tool_step('Bash', {'command': 'foo bar', 'description': 'Baut den Cache'}).text == 'Befehl: Baut den Cache'


def test_files_and_apps_are_named_plainly():
    assert tool_step('Write', {'file_path': 'C:/x/dot.py'}).text == 'schreibt Code · dot.py'
    assert tool_step('Write', {'file_path': 'C:/x/notiz.md'}).text == 'schreibt notiz.md'
    assert tool_step('Edit', {'file_path': 'C:/x/App.cs'}).text == 'ändert Code · App.cs'
    assert tool_step('mcp__win-fast__act', {'steps': [{'run': 'C:/Windows/notepad.exe'}]}).text == 'öffnet Editor'
    assert tool_step('mcp__win-fast__act', {'steps': [{'run': 'https://youtube.com/x'}]}).text == 'öffnet youtube.com'
    assert tool_step('mcp__win-fast__macro_run', {'name': 'paint'}).text == 'führt Makro paint aus'
    assert tool_step('mcp__bolt__bolt_open', {'url': 'https://cineplexx.at/x'}).text == 'öffnet cineplexx.at in Aurum'
    assert tool_step('mcp__aurum__aurum_fetch', {'urls': ['https://a.at', 'https://b.at']}).text == 'liest a.at (+1)'


def test_codex_powershell_wrapper_is_unwrapped():
    event = {'type': 'item.started', 'item': {'type': 'command_execution', 'command':
             '"C:\\Program Files\\PowerShell\\7\\pwsh.exe" -NoProfile -Command \'Start-Process calc\''}}
    assert codex_step(event).text == 'öffnet Rechner'


def test_failures_become_red_steps():
    failed = {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': [
        {'type': 'text', 'text': 'step 1 ok\nstep 2 failed: element „OK“ not found'}]}]}}
    step = claude_step(failed)
    assert step.alert and step.icon == 'error' and step.text == 'klappt nicht: element „OK“ not found'
    error = {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'is_error': True,
                                                      'content': 'Exit code 1\nboom'}]}}
    assert claude_step(error).text == 'klappt nicht: Exit code 1'
    ok = {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'error: in a log file'}]}}
    assert claude_step(ok) == THINK
    codex = {'type': 'item.completed', 'item': {'type': 'command_execution', 'exit_code': 2,
                                                'aggregated_output': 'x\nfatal: no remote'}}
    assert codex_step(codex).alert and codex_step(codex).text == 'klappt nicht: fatal: no remote'


def test_resume_is_a_red_retry():
    step = tool_step('mcp__win-fast__act_resume', {'fix': [{'click': {'name': 'Speichern'}}]})
    assert step.alert and step.text == 'versucht nochmal: klickt „Speichern“'
    assert steps.server_step('error', 'step 2 failed').alert


def test_review_marks_repeats_red_and_holds_alerts():
    review = Review()
    click = Step('click', 'klickt „OK“ · Editor')
    shot = Step('image', 'macht einen Screenshot')
    assert review.step(0.0, Live('Claude', 'a', click, 1.0, 0, 0.0)) == click
    assert review.step(0.1, Live('Claude', 'a', THINK, 2.0, 0, 0.0)) == THINK
    again = review.step(0.2, Live('Claude', 'a', click, 3.0, 0, 0.0))
    assert again.alert and again.text == 'nochmal: klickt „OK“ · Editor'
    assert review.step(0.3, Live('Claude', 'a', THINK, 4.0, 0, 0.0)) == again
    assert review.step(0.3 + ALERT_HOLD, Live('Claude', 'a', THINK, 4.0, 0, 0.0)) == THINK
    assert review.step(5.0, Live('Claude', 'a', shot, 5.0, 0, 0.0)) == shot
    assert review.step(5.1, Live('Claude', 'a', shot, 6.0, 0, 0.0)) == shot
    assert review.step(6.0, Live('Claude', 'b', click, 7.0, 0, 6.0)) == click


def test_alert_text_is_drawn_red():
    pytest.importorskip('PIL')
    from win_fast.stepview import StepStrip
    strip = StepStrip.__new__(StepStrip)
    strip.setup(1.0)
    red = strip.content(Step('error', 'klappt nicht: x', alert=True), 0)
    white = strip.content(Step('click', 'klappt nicht: x'), 0)
    def reddish(img):
        return any((p := img.getpixel((x, y)))[3] > 200 and p[0] > 200 and p[1] < 120
                   for x in range(img.width) for y in range(img.height))
    assert reddish(red) and not reddish(white)
