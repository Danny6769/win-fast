import time

from . import uia

PERMISSION_WORDS = ('benachrichtigung', 'notification', 'standort', 'location', 'kamera', 'camera',
                    'mikrofon', 'microphone', 'push-mitteilung')
DENY = ('Blockieren', 'Block', 'Nicht zulassen', "Don't allow", 'Nicht erlauben', 'Nein', 'No',
        'Ablehnen', 'Später', 'Nicht jetzt', 'Not now')
COOKIE_BUTTONS = ('Alle ablehnen', 'Reject all', 'Nur notwendige Cookies', 'Nur notwendige',
                  'Nur erforderliche Cookies', 'Nur erforderliche', 'Nur essenzielle Cookies',
                  'Only necessary', 'Necessary only', 'Use necessary cookies only', 'Ablehnen',
                  'Decline', 'Reject')
CLOSE = ('Schließen', 'Close', 'X', '×')
ALLOW = ('Zulassen', 'Allow', 'Erlauben', 'Immer zulassen', 'Beim Besuch der Website zulassen', 'Allow while visiting the site')
ACCEPT = ('Alle akzeptieren', 'Accept all', 'Akzeptieren', 'Accept', 'Alle zulassen', 'Allow all', 'Zustimmen', 'Agree', 'Einverstanden', 'Alle Cookies akzeptieren', 'Accept all cookies')
CLICKABLE = ('Button', 'Hyperlink', 'SplitButton')
EVENTS = []
_last = [0.0]


def _button(recs, names):
    by = {}
    for r in recs:
        if r.kind in CLICKABLE and r.name:
            by.setdefault(r.name.strip().casefold(), r)
    for n in names:
        hit = by.get(n.casefold())
        if hit:
            return hit
    return None


def decide(recs, popup):
    text = ' '.join(r.name.casefold() for r in recs)
    if popup and any(w in text for w in PERMISSION_WORDS) and _button(recs, ALLOW):
        b = _button(recs, DENY) or _button(recs, CLOSE)
        if b:
            return 'permission', b
    if 'cookie' in text and _button(recs, ACCEPT):
        b = _button(recs, COOKIE_BUTTONS)
        if b:
            return 'cookies', b
    return None


def _is_popup(control, screen_area):
    try:
        rc = control.BoundingRectangle
        return rc.width() * rc.height() < 0.4 * screen_area
    except Exception:
        return False


def check(target=None, min_interval=0.8):
    now = time.monotonic()
    if now - _last[0] < min_interval:
        return None
    _last[0] = now
    a = uia.auto()
    screen = a.GetRootControl().BoundingRectangle
    screen_area = max(1, screen.width() * screen.height())
    candidates = []
    fg = a.GetForegroundWindow()
    target_handle = target.NativeWindowHandle if target is not None else 0
    if fg and fg != target_handle:
        try:
            c = a.ControlFromHandle(fg)
            candidates.append((c, _is_popup(c, screen_area)))
        except Exception:
            pass
    if target is not None:
        candidates.append((target, False))
    for root, popup in candidates:
        try:
            _, recs = uia.scan(root, False)
        except Exception:
            continue
        hit = decide(recs, popup)
        if not hit:
            continue
        kind, b = hit
        where = uia.clean(root.Name, 40)
        try:
            from . import actions
            actions.invoke(b.id)
        except Exception as exc:
            EVENTS.append(f'auto: {kind} popup in "{where}": clicking {b.name!r} failed ({uia.clean(str(exc), 80)})')
            continue
        msg = f'auto: {kind} popup in "{where}" -> clicked {b.name!r}'
        EVENTS.append(msg)
        return msg
    return None


def drain():
    out = list(EVENTS)
    EVENTS.clear()
    return out
