import time

from win_fast import actions, uia


def run():
    n = 0
    handles = []
    for c in uia.auto().GetRootControl().GetChildren():
        try:
            if c.Name == 'win-fast testbed':
                handles.append(c.NativeWindowHandle)
        except Exception:
            pass
    for h in handles:
        try:
            actions.invoke({'name': 'Schliessen', 'type': 'Button', 'window': str(h)})
            n += 1
        except Exception as exc:
            print('fehler', exc)
    time.sleep(1)
    return f'{n} Testfenster geschlossen'


print(uia.on_ui_thread(run))
