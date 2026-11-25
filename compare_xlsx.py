import re
import sys
import zipfile


def read(path):
    z = zipfile.ZipFile(path)
    names = z.namelist()
    shared = re.findall(r'<si>.*?<t[^>]*>([^<]*)</t>.*?</si>', z.read('xl/sharedStrings.xml').decode()) if 'xl/sharedStrings.xml' in names else []
    sheet = z.read('xl/worksheets/sheet1.xml').decode()
    cells = {}
    for ref, attrs, body in re.findall(r'<c r="([A-Z]+\d+)"([^>]*?)(?:/>|>(.*?)</c>)', sheet):
        v = re.search(r'<v>([^<]*)</v>', body or '')
        f = re.search(r'<f[^>]*>([^<]*)</f>', body or '')
        val = v.group(1) if v else ''
        if 't="s"' in attrs and val:
            val = shared[int(val)]
        s = re.search(r's="(\d+)"', attrs)
        cells[ref] = (val, f.group(1) if f else '', s.group(1) if s else '0')
    cols = re.findall(r'<col min="(\d+)" max="(\d+)" width="([\d.]+)"', sheet)
    tables = [n for n in names if n.startswith('xl/tables/')]
    tdef = z.read(tables[0]).decode() if tables else ''
    styles = z.read('xl/styles.xml').decode()
    numfmts = dict(re.findall(r'<numFmt numFmtId="(\d+)" formatCode="([^"]*)"', styles))
    xfs = re.search(r'<cellXfs[^>]*>(.*?)</cellXfs>', styles, re.S).group(1)
    xf_fmt = re.findall(r'<xf numFmtId="(\d+)"', xfs)
    return cells, cols, tdef, numfmts, xf_fmt


def summary(path):
    cells, cols, tdef, numfmts, xf_fmt = read(path)
    out = []
    for ref in sorted(cells, key=lambda r: (int(re.sub(r'\D', '', r)), re.sub(r'\d', '', r))):
        val, f, s = cells[ref]
        fmt_id = xf_fmt[int(s)] if int(s) < len(xf_fmt) else '0'
        fmt = numfmts.get(fmt_id, f'builtin {fmt_id}')
        out.append(f'{ref}: {val!r}' + (f' ={f}' if f else '') + (f' fmt[{fmt}]' if fmt_id != '0' else ''))
    m = re.search(r'<table [^>]*', tdef)
    head = m.group(0) if m else 'keine Tabelle'
    style = re.search(r'<tableStyleInfo [^>]*', tdef)
    out.append('table: ' + ' '.join(re.findall(r'(ref="[^"]*"|totalsRowCount="\d+"|totalsRowShown="\d+")', head)))
    out.append('style: ' + (style.group(0)[16:] if style else '-'))
    out.append('totals: ' + ', '.join(re.findall(r'totalsRowFunction="(\w+)"', tdef)))
    out.append('cols: ' + ', '.join(f'{a}-{b}:{float(w):.1f}' for a, b, w in cols))
    return out


a, b = summary(sys.argv[1]), summary(sys.argv[2])
same = a == b
for la, lb in zip(a, b):
    mark = '  ' if la == lb else '!='
    print(f'{mark} {la}' + ('' if la == lb else f'    |    {lb}'))
for extra in a[len(b):]:
    print('A+', extra)
for extra in b[len(a):]:
    print('B+', extra)
print('IDENTISCH' if same else 'UNTERSCHIEDE (mit != markiert)')
