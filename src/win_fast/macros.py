import json
import os
import re
import tempfile
from pathlib import Path

from . import actions
from .uia import UIError, clean

NAME = re.compile(r'^[A-Za-z0-9_\-]{1,64}$')
PARAM = re.compile(r'\{([A-Za-z_][A-Za-z0-9_]*)\}')


def store_path():
    env = os.environ.get('WIN_FAST_MACROS')
    if env:
        return Path(env)
    return Path(os.environ.get('APPDATA', Path.home())) / 'win-fast' / 'macros.json'


def load():
    p = store_path()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise UIError(f'macro store {p} is unreadable: {exc}')
    return data if isinstance(data, dict) else {}


def dump(data):
    p = store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, suffix='.tmp')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def placeholders(obj, found=None):
    found = set() if found is None else found
    if isinstance(obj, str):
        found.update(PARAM.findall(obj))
    elif isinstance(obj, list):
        for v in obj:
            placeholders(v, found)
    elif isinstance(obj, dict):
        for v in obj.values():
            placeholders(v, found)
    return found


def substitute(obj, args):
    if isinstance(obj, str):
        return PARAM.sub(lambda m: str(args[m.group(1)]), obj)
    if isinstance(obj, list):
        return [substitute(v, args) for v in obj]
    if isinstance(obj, dict):
        return {k: substitute(v, args) for k, v in obj.items()}
    return obj


def validate(name, steps, params):
    if not isinstance(name, str) or not NAME.match(name):
        raise UIError('macro name: 1-64 chars of letters, digits, _ or -')
    if not isinstance(steps, list) or not steps:
        raise UIError('macro needs a non-empty step list')
    if not isinstance(params, list) or not all(isinstance(p, str) for p in params):
        raise UIError('params must be a list of names')
    for n, step in enumerate(steps, 1):
        try:
            actions.validate_step(step, allow_id=False)
        except UIError as exc:
            raise UIError(f'step {n}: {exc}; macros need selectors like {{"name":"Save","type":"Button"}}, not ids')
    used = placeholders(steps)
    missing = used - set(params)
    if missing:
        raise UIError('placeholders not declared in params: ' + ', '.join(sorted(missing)))


def save(name, steps, description='', params=None):
    params = list(params or [])
    validate(name, steps, params)
    data = load()
    data[name] = {'description': str(description), 'params': params, 'steps': steps}
    dump(data)
    return f'saved macro {name}({", ".join(params)}) with {len(steps)} steps'


def get(name):
    data = load()
    if name not in data:
        known = ', '.join(sorted(data)) or 'none'
        raise UIError(f'no macro "{clean(name, 64)}"; known: {known}')
    return data[name]


def expand(name, args):
    m = get(name)
    args = dict(args or {})
    missing = [p for p in m['params'] if p not in args]
    if missing:
        raise UIError(f'macro {name} needs: ' + ', '.join(missing))
    return substitute(m['steps'], args)


def listing():
    data = load()
    if not data:
        return 'no macros saved'
    return '\n'.join(f'{k}({", ".join(v.get("params", []))}) - {clean(v.get("description", ""), 80)} - {len(v.get("steps", []))} steps'
                     for k, v in sorted(data.items()))


def delete(name):
    data = load()
    if name not in data:
        raise UIError(f'no macro "{clean(name, 64)}"')
    del data[name]
    dump(data)
    return f'deleted macro {name}'


def show(steps):
    return '\n'.join('  ' + json.dumps(s, ensure_ascii=False) for s in steps)
