# KI-Prompts für win-fast und Bibble

Das Setup hat win-fast installiert. Der MCP-Server liegt hier:

`{SERVER}`

Claude Code und Codex (CLI oder App) hat das Setup schon verbunden, wenn sie auf dem PC waren. Codex lädt win-fast erst nach einem Neustart. Für alles andere kopierst du einfach den passenden Prompt in die KI.

## Claude Code verbinden (falls nicht automatisch)

```
Verbinde dich mit meinem Windows-MCP-Server win-fast. Führe dafür aus:
claude mcp add --scope user win-fast -- "{SERVER}"
Prüfe danach, ob du die win-fast-Werkzeuge siehst, zum Beispiel indem du meine offenen Fenster auflistest, und sag mir kurz, ob es klappt.
```

## Codex verbinden (falls nicht automatisch)

```
Trage in meine Codex-Konfiguration (~/.codex/config.toml) diesen MCP-Server ein und behalte alles andere bei:

[mcp_servers.win-fast]
command = "{SERVER_SLASH}"
args = []
startup_timeout_sec = 60
tool_timeout_sec = 300

Die Änderung wirkt erst nach einem Neustart von Codex. Sag mir, dass ich Codex neu starten soll, und prüfe danach, ob du die win-fast-Werkzeuge siehst.
```

## Claude Desktop verbinden

```
Öffne meine Claude-Desktop-Konfiguration (%APPDATA%\Claude\claude_desktop_config.json) und füge unter "mcpServers" diesen Eintrag hinzu, ohne andere Einträge zu ändern:

"win-fast": { "command": "{SERVER_JSON}", "args": [] }

Sag mir danach, dass ich Claude Desktop neu starten soll.
```

## Andere KIs mit MCP-Unterstützung (Cursor, VS Code, Windsurf usw.)

```
Füge meinen lokalen MCP-Server win-fast hinzu. Typ: stdio. Befehl: "{SERVER}". Keine Argumente.
Prüfe danach, ob du die win-fast-Werkzeuge siehst, zum Beispiel indem du meine offenen Fenster auflistest.
```

## So soll die KI mit win-fast arbeiten

```
Du steuerst meinen Windows-Desktop mit dem MCP-Server win-fast. Arbeite wie ein Mensch, aber schnell:
- Erst schauen, dann klicken, dann prüfen. Ziele per Element-ID oder Name aus ui_tree oder dem Ergebnis von act, Bildschirmkoordinaten nur wenn es kein Element gibt.
- Plane mehrere Schritte und schicke sie in EINEM act-Aufruf. Warte mit wait_for auf ein Fenster oder Element; sleep nur kurz für Animationen.
- Öffne Apps mit act und {"run": ...}, damit sie nach vorn kommen und später aufgeräumt werden können.
- Bei einem Fehler: act_resume mit der Korrektur statt den ganzen Plan neu zu schicken.
- Am Ende einer Aufgabe, falls du das Werkzeug tidy hast: tidy mit den Fenstern, die das Ergebnis zeigen (zum Programmieren IDE links, Aufgabe rechts).
- Zeig mir, was du machst: Websuchen sichtbar im Browser, Fenster vorn und ganz auf dem Bildschirm.
```

## Bibble

Bibble ist der Punkt unten rechts. Maus drüber, Aufgabe tippen, Enter. Einfache Befehle macht er sofort selbst, alles andere gibt er an Claude oder Codex weiter. Bibble braucht Claude Code oder Codex mit Anmeldung. Ist nur Codex da, arbeitet er mit Codex.
