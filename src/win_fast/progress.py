def status_text(text):
    """Extract a short, explicitly user-facing update from an assistant message."""
    if isinstance(text, str):
        for line in text.splitlines():
            line = line.strip()
            if line.startswith('STATUS:'):
                detail = ' '.join(line.removeprefix('STATUS:').split())
                if detail:
                    return detail[:120]
    return ''
