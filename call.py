import asyncio
import json
import sys
import time
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

HERE = Path(__file__).parent


async def main(tool, args):
    params = StdioServerParameters(command=sys.executable, args=['-m', 'win_fast.server'], cwd=str(HERE))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            t = time.perf_counter()
            res = await s.call_tool(tool, args)
            ms = (time.perf_counter() - t) * 1000
    out = '\n'.join(c.text for c in res.content if getattr(c, 'type', '') == 'text')
    for i, c in enumerate(c for c in res.content if getattr(c, 'type', '') == 'image'):
        import base64
        p = HERE / 'test-output' / f'last_shot_{i}.jpg'
        p.write_bytes(base64.b64decode(c.data))
        out += f'\n[image saved: {p}]'
    print(out)
    print(f'--- {tool}: {ms:.0f} ms, {len(out)} chars')


if __name__ == '__main__':
    spec = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    asyncio.run(main(spec['tool'], spec['args']))
