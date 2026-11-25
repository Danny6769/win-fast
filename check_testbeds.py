from win_fast import uia


def run():
    out = []
    for c in uia.auto().GetRootControl().GetChildren():
        if c.Name == 'win-fast testbed':
            _, recs = uia.scan(c, False)
            result = next((r.name for r in recs if r.name.startswith('Ergebnis')), '?')
            out.append(f'handle {c.NativeWindowHandle}: {result}')
    return '\n'.join(out) or 'keine Testfenster'


print(uia.on_ui_thread(run))
