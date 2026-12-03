# win-fast und Bibble

win-fast ist ein schneller MCP-Server, mit dem KIs wie Claude und Codex den Windows-Desktop steuern. Bibble ist der kleine Punkt unten rechts: Maus drüber, Aufgabe tippen, fertig.

## Installieren

1. `BibbleSetup-x64.exe` (oder `BibbleSetup-arm64.exe` für ARM-Geräte) von der [Download-Seite](https://claude.ai/artifact/4msZgstYafJeZ32bVHQHwF) oder aus den [Releases](https://github.com/Danny6769/win-fast/releases/latest) laden und starten.
2. Das Setup kopiert win-fast nach `%LOCALAPPDATA%\Programs\win-fast`, richtet Python mit uv ein, verbindet Claude Code und Codex, trägt Bibble in den Autostart ein und startet ihn.
3. Am Ende öffnet sich `KI-Prompts.md` mit fertigen Prompts, um weitere KIs zu verbinden.

Optionen: `BibbleSetup.exe --yes` (ohne Rückfragen), `--target <Ordner>`, `--no-connect`, `--no-autostart`, `--no-start`.

Voraussetzungen: Windows 10/11. Für Bibble zusätzlich Claude Code mit Anmeldung. uv und Python lädt das Setup selbst.

## Was Bibble kann

- Desktop-Aufgaben per Claude oder Codex, mit eigenem gezeichnetem Cursor statt deiner Maus
- Schnellspur ohne KI für einfache Befehle
- Live-Schritte oben in der Notch, Fehler und Wiederholungen in Rot
- Fenster nach vorn holen, am Ende aufräumen und nebeneinander anordnen

## Entwickeln

```
uv sync
uv run pytest -q
uv run --with pyinstaller python installer/build.py
```
