import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageEnhance

TITLE = 'File:Moraine Lake 17092005.jpg'
OUT = Path(__file__).parent / 'test-output'
UA = {'User-Agent': 'win-fast-test/0.1 (local desktop automation test)'}

api = 'https://commons.wikimedia.org/w/api.php?' + urllib.parse.urlencode({
    'action': 'query', 'titles': TITLE, 'prop': 'imageinfo', 'iiprop': 'url|extmetadata',
    'iiurlwidth': 1920, 'format': 'json'})
with urllib.request.urlopen(urllib.request.Request(api, headers=UA), timeout=30) as r:
    page = next(iter(json.load(r)['query']['pages'].values()))
info = page['imageinfo'][0]
url = info.get('thumburl') or info['url']
meta = info.get('extmetadata', {})
print('quelle:', info.get('descriptionurl'))
print('lizenz:', meta.get('LicenseShortName', {}).get('value'), '| autor:', meta.get('Artist', {}).get('value', '')[:80])

dl = OUT / 'download'
dl.mkdir(parents=True, exist_ok=True)
raw = dl / 'moraine_lake.jpg'
with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
    raw.write_bytes(r.read())
print('geladen:', raw, raw.stat().st_size, 'Bytes')

img = Image.open(raw).convert('RGB')
w, h = img.size
target = 16 / 9
if w / h > target:
    nw = int(h * target)
    img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
else:
    nh = int(w / target)
    img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
img = img.resize((1920, 1080), Image.LANCZOS)
img = ImageEnhance.Brightness(img).enhance(float(sys.argv[1]) if len(sys.argv) > 1 else 0.5)
bg = OUT / 'hintergrund_dunkel.jpg'
img.save(bg, quality=90)
print('hintergrund:', bg, img.size)
