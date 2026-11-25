import re
import sys
import zipfile


def summary(path):
    z = zipfile.ZipFile(path)
    names = z.namelist()
    slides = sorted((n for n in names if re.match(r'ppt/slides/slide\d+\.xml$', n)), key=lambda n: int(re.search(r'\d+', n.split('/')[-1]).group()))
    out = [f'folien: {len(slides)}']
    for s in slides:
        xml = z.read(s).decode('utf-8')
        rels = z.read(s.replace('slides/', 'slides/_rels/') + '.rels').decode('utf-8')
        layout = re.search(r'Target="\.\./slideLayouts/(slideLayout\d+\.xml)"', rels).group(1)
        lxml = z.read('ppt/slideLayouts/' + layout).decode('utf-8')
        lname = re.search(r'<p:cSld name="([^"]*)"', lxml)
        out.append(f'{s.split("/")[-1]} layout={lname.group(1) if lname else layout}')
        for shape in re.findall(r'<p:sp>.*?</p:sp>', xml, re.S):
            ph = re.search(r'<p:ph(?: type="(\w+)")?', shape)
            paras = [''.join(re.findall(r'<a:t>([^<]*)</a:t>', p)) for p in re.findall(r'<a:p>.*?</a:p>', shape, re.S)]
            out.append(f'  {ph.group(1) or "body" if ph else "shape"}: ' + ' | '.join(p for p in paras))
            fonts = sorted(set(re.findall(r'<a:latin typeface="([^"]*)"', shape)))
            sizes = sorted(set(int(s) // 100 for s in re.findall(r'<a:rPr[^>]*\ssz="(\d+)"', shape)))
            algn = sorted(set(re.findall(r'<a:pPr[^>]*\salgn="(\w+)"', shape)))
            out.append(f'    schrift={",".join(fonts) or "Design"} groesse={",".join(map(str, sizes)) or "Design"} ausrichtung={",".join(algn) or "Layout"}')
    theme = z.read('ppt/theme/theme1.xml').decode('utf-8')
    out.append('design: ' + re.search(r'<a:theme [^>]*name="([^"]*)"', theme).group(1))
    out.append('farben: ' + re.search(r'<a:clrScheme name="([^"]*)"', theme).group(1))
    out.append('schrift: ' + re.search(r'<a:fontScheme name="([^"]*)"', theme).group(1))
    return out


if len(sys.argv) == 2:
    print('\n'.join(summary(sys.argv[1])))
else:
    a, b = summary(sys.argv[1]), summary(sys.argv[2])
    for la, lb in zip(a, b):
        print(('   ' if la == lb else '!= ') + la + ('' if la == lb else f'    |    {lb}'))
    for extra in a[len(b):]:
        print('A+ ' + extra)
    for extra in b[len(a):]:
        print('B+ ' + extra)
    print('IDENTISCH' if a == b else 'UNTERSCHIEDE')
