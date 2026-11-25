import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

HERE = Path(__file__).parent
OLD = Path(os.environ['APPDATA']) / 'Claude' / 'Claude Extensions' / 'ant.dir.cursortouch.windows-mcp'
WIN = 'win-fast testbed'
BED_ARGS = f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{HERE / "testbed.ps1"}"'


def text_of(res):
    parts = []
    for c in res.content:
        if getattr(c, 'type', '') != 'text':
            continue
        t = c.text
        if t.startswith('["'):
            try:
                t = '\n'.join(json.loads(t))
            except ValueError:
                pass
        parts.append(t)
    return '\n'.join(parts)


class Probe:
    def __init__(self, session, label):
        self.s, self.label, self.calls = session, label, []

    async def call(self, name, args=None, count=True):
        t = time.perf_counter()
        res = await self.s.call_tool(name, args or {})
        ms = (time.perf_counter() - t) * 1000
        out = text_of(res)
        if count:
            self.calls.append((name, ms, len(out)))
        print(f'[{self.label}] {name}: {ms:.0f} ms, {len(out)} chars')
        return out

    def summary(self):
        return {'server': self.label, 'calls': len(self.calls),
                'server_ms': round(sum(c[1] for c in self.calls)),
                'chars': sum(c[2] for c in self.calls)}


async def session(params, fn):
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            return await fn(s)


def flow_steps(text):
    return [
        {'run': 'powershell.exe', 'args': BED_ARGS},
        {'wait_for': {'name': 'Uebernehmen', 'type': 'Button', 'window': WIN, 'timeout': 15}},
        {'focus': WIN},
        {'type': text, 'into': {'type': 'Edit', 'window': WIN}, 'clear': True},
        {'invoke': {'name': 'Uebernehmen', 'type': 'Button', 'window': WIN}},
        {'wait_for': {'name': 'Ergebnis: ' + text, 'window': WIN, 'timeout': 3}},
        {'invoke': {'name': 'Schliessen', 'type': 'Button', 'window': WIN}},
    ]


async def new_flow(s):
    p = Probe(s, 'win-fast')
    print('tools:', ', '.join(t.name for t in (await s.list_tools()).tools))
    text = 'Hallo von win-fast'
    out = await p.call('act', {'steps': flow_steps(text), 'tree_after': False,
                               'record_as': 'e2e_testbed', 'params': {'text': text}})
    print(out)
    assert 'failed' not in out and 'saved macro e2e_testbed(text)' in out, out
    first = p.summary()
    await asyncio.sleep(0.5)
    print(await p.call('macro_list', count=False))
    out = await p.call('macro_run', {'name': 'e2e_testbed', 'args': {'text': 'Zweiter Lauf als Makro'}}, count=False)
    print(out)
    assert out.startswith('macro e2e_testbed: ok'), out
    replay_ms = p.calls[-1][1] if p.calls else None
    os.startfile('powershell.exe', arguments=BED_ARGS)
    await asyncio.sleep(3)
    tree = await p.call('ui_tree', {'window': WIN}, count=False)
    print(tree)
    await p.call('invoke', {'target': {'name': 'Schliessen', 'type': 'Button', 'window': WIN}}, count=False)
    await p.call('macro_delete', {'name': 'e2e_testbed'}, count=False)
    return first, len(tree)


async def old_flow(s):
    p = Probe(s, 'windows-mcp')
    tools = {t.name: t for t in (await s.list_tools()).tools}
    for k in ('PowerShell', 'Snapshot', 'Type', 'Click'):
        print(k, list(tools[k].input_schema.get('properties', {})))
    await p.call('PowerShell', {'command': f'Start-Process powershell.exe -ArgumentList \'{BED_ARGS}\''})
    await asyncio.sleep(3)
    snap = await p.call('Snapshot', {'use_annotation': False})
    lines = [l for l in snap.splitlines() if WIN in l]
    def xy(kind, name=''):
        for l in lines:
            parts = l.split('|')
            if len(parts) > 4 and kind in parts[2] and name in parts[3]:
                x, y = parts[4].strip('()').split(',')
                return [int(x), int(y)]
        raise SystemExit(f'old flow: {kind} {name} not found in snapshot:\n' + '\n'.join(lines))
    await p.call('Type', {'loc': xy('Bearbeiten'), 'text': 'Hallo von windows-mcp', 'clear': True})
    await p.call('Click', {'loc': xy('Schaltfläche', 'Uebernehmen')})
    snap2 = await p.call('Snapshot', {'use_annotation': False})
    print('old result visible:', 'Ergebnis: Hallo von windows-mcp' in snap2)
    await p.call('Click', {'loc': xy('Schaltfläche', 'Schliessen')})
    return p.summary(), len(snap)


async def main():
    os.environ['WIN_FAST_MACROS'] = str(Path(tempfile.gettempdir()) / 'win-fast-e2e-macros.json')
    new = StdioServerParameters(command=sys.executable, args=['-m', 'win_fast.server'], cwd=str(HERE), env=dict(os.environ))
    first, tree_len = await session(new, new_flow)
    result = {'new': first, 'new_tree_chars_testbed': tree_len}
    if '--old' in sys.argv:
        old = StdioServerParameters(command=str(OLD / '.venv' / 'Scripts' / 'windows-mcp.exe'), args=[], cwd=str(OLD), env=dict(os.environ))
        await asyncio.sleep(1)
        o, snap_len = await session(old, old_flow)
        result.update(old=o, old_snapshot_chars=snap_len)
    print(json.dumps(result, indent=1))


if __name__ == '__main__':
    asyncio.run(main())
