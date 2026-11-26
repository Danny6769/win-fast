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
WIN = 'win-fast setbed'
BED_ARGS = f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{HERE / "testbed_set.ps1"}"'


def text_of(res):
    return '\n'.join(c.text for c in res.content if getattr(c, 'type', '') == 'text')


async def call(s, name, args):
    t = time.perf_counter()
    out = text_of(await s.call_tool(name, args))
    return out, (time.perf_counter() - t) * 1000


def sel(name, kind):
    return {'name': name, 'type': kind, 'window': WIN}


async def flow(s):
    tools = {t.name: t for t in (await s.list_tools()).tools}
    assert {'root', 'name', 'type', 'outline'} <= set(tools['ui_tree'].input_schema['properties'])
    report = {}
    out, ms = await call(s, 'act', {'steps': [
        {'run': 'powershell', 'args': BED_ARGS},
        {'wait_for': {'name': 'Uebernehmen', 'type': 'Button', 'window': WIN, 'timeout': 20}},
        {'set': 'Text per MCP', 'into': sel('Eingabe', 'Edit')},
        {'set': True, 'into': sel('Newsletter', 'CheckBox')},
        {'set': 40, 'into': sel('Lautstaerke', 'Slider')},
        {'set': 'Gelb', 'into': sel('Farbe', 'ComboBox')},
        {'scroll': sel('Zeilen', 'List'), 'by': 'bottom'},
        {'sleep': 0.4},
    ], 'tree_after': False})
    assert 'failed' not in out, out
    report['act_set_scroll'] = {'ms': round(ms), 'lines': out.splitlines()}
    out, ms = await call(s, 'ui_tree', {'window': WIN, 'name': 'Ergebnis', 'type': 'Text'})
    for part in ('text=Text per MCP', 'haken=True', 'regler=40', 'farbe=Gelb'):
        assert part in out, out
    report['filter'] = {'ms': round(ms), 'chars': len(out), 'text': out.splitlines()[-1]}
    out, ms = await call(s, 'ui_tree', {'window': WIN})
    assert '|disabled' in out and 'Zeile' in out, out
    report['tree'] = {'ms': round(ms), 'chars': len(out), 'items': len(out.splitlines()) - 1}
    out, ms = await call(s, 'ui_tree', {'window': WIN, 'outline': True})
    report['outline'] = {'ms': round(ms), 'lines': out.splitlines()}
    out, ms = await call(s, 'ui_tree', {'window': WIN, 'root': sel('Zeilen', 'List')})
    assert out.splitlines()[0].startswith('win ') and ' root ' in out.splitlines()[0], out
    report['root'] = {'ms': round(ms), 'chars': len(out), 'items': len(out.splitlines()) - 1}
    out, ms = await call(s, 'act', {'steps': [{'invoke': sel('Schliessen', 'Button')}], 'tree_after': False})
    report['close'] = out.splitlines()
    return report


async def main():
    os.environ['WIN_FAST_MACROS'] = str(Path(tempfile.gettempdir()) / 'win-fast-e2e-macros.json')
    params = StdioServerParameters(command=sys.executable, args=['-m', 'win_fast.server'], cwd=str(HERE), env=dict(os.environ))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            print(json.dumps(await flow(s), indent=1, ensure_ascii=False))


asyncio.run(main())
