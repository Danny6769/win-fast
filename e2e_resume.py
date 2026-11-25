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
BED = f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{HERE / "testbed.ps1"}"'


def text(res):
    out = [c.text for c in res.content if getattr(c, 'type', '') == 'text']
    imgs = sum(1 for c in res.content if getattr(c, 'type', '') == 'image')
    return '\n'.join(out) + (f'\n[{imgs} Bild(er) direkt in der Antwort]' if imgs else '')


async def call(s, name, args):
    t = time.perf_counter()
    r = await s.call_tool(name, args)
    out = text(r)
    print(f'--- {name}: {(time.perf_counter() - t) * 1000:.0f} ms, Argumente {len(json.dumps(args, ensure_ascii=False))} Zeichen')
    print(out)
    return out


async def main():
    os.environ['WIN_FAST_MACROS'] = str(Path(tempfile.gettempdir()) / 'win-fast-resume-macros.json')
    params = StdioServerParameters(command=sys.executable, args=['-m', 'win_fast.server'], cwd=str(HERE), env=dict(os.environ))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            plan = [
                {'run': 'powershell.exe', 'args': BED},
                {'wait_for': {'name': 'Uebernehmen', 'type': 'Button', 'window': '$new', 'timeout': 15}},
                {'type': 'Fortsetzen klappt', 'into': {'type': 'Edit', 'window': '$new'}, 'clear': True},
                {'invoke': {'name': 'Uebernehmn', 'type': 'Button', 'window': '$new'}},
                {'wait_for': {'name': 'Ergebnis: Fortsetzen klappt', 'window': '$new', 'timeout': 3}},
                {'invoke': {'name': 'Schliessen', 'type': 'Button', 'window': '$new'}},
            ]
            out = await call(s, 'act', {'steps': plan, 'tree_after': False, 'record_as': 'resume_test'})
            assert 'act_resume' in out, out
            fix = [{'invoke': {'name': 'Uebernehmen', 'type': 'Button', 'window': '$new'}}]
            out = await call(s, 'act_resume', {'fix': fix, 'tree_after': False})
            assert 'failed' not in out and 'saved macro resume_test' in out, out
            await call(s, 'macro_delete', {'name': 'resume_test'})


asyncio.run(main())
