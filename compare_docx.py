import re
import sys
import zipfile


def summary(path):
    x = zipfile.ZipFile(path).read('word/document.xml').decode('utf-8')
    body = re.sub(r'<w:tbl>.*?</w:tbl>', '<TABLE/>', x, flags=re.S)
    out = []
    for p in re.findall(r'<w:p[ >].*?</w:p>', body, re.S):
        text = ''.join(re.findall(r'<w:t[^>]*>([^<]*)</w:t>', p))
        style = re.search(r'<w:pStyle w:val="([^"]+)"', p)
        if text:
            out.append(f'absatz [{style.group(1) if style else "Standard"}]: {text}')
    for tbl in re.findall(r'<w:tbl>.*?</w:tbl>', x, re.S):
        rows = re.findall(r'<w:tr[ >].*?</w:tr>', tbl, re.S)
        out.append(f'tabelle {len(rows)} zeilen')
        for r in rows:
            cells = [''.join(re.findall(r'<w:t[^>]*>([^<]*)</w:t>', c)) for c in re.findall(r'<w:tc>.*?</w:tc>', r, re.S)]
            out.append('  | ' + ' | '.join(cells))
    return out


a, b = summary(sys.argv[1]), summary(sys.argv[2])
for la, lb in zip(a, b):
    print(('   ' if la == lb else '!= ') + la + ('' if la == lb else f'    |    {lb}'))
for extra in a[len(b):]:
    print('A+ ' + extra)
for extra in b[len(a):]:
    print('B+ ' + extra)
print('IDENTISCH' if a == b else 'UNTERSCHIEDE')
