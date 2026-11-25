import re
import sys
import zipfile

z = zipfile.ZipFile(sys.argv[1])
x = z.read('ppt/slides/slide1.xml').decode('utf-8')
rels = z.read('ppt/slides/_rels/slide1.xml.rels').decode('utf-8')
bg = re.search(r'<p:bg>.*?</p:bg>', x, re.S)
print('hintergrund:', 'Bild' if bg and 'blipFill' in bg.group(0) else (bg.group(0)[:80] if bg else 'keiner (Layout)'))
for rid, target in re.findall(r'Id="(rId\d+)"[^>]*Target="([^"]+)"', rels):
    if 'media' in target:
        data = z.read('ppt/' + target.replace('../', ''))
        print('  bilddatei:', target, len(data), 'Bytes')
for shape in re.findall(r'<p:sp>.*?</p:sp>', x, re.S):
    ph = re.search(r'<p:ph(?: type="(\w+)")?', shape)
    text = ' | '.join(''.join(re.findall(r'<a:t>([^<]*)</a:t>', p)) for p in re.findall(r'<a:p>.*?</a:p>', shape, re.S))
    colors = sorted(set(re.findall(r'<a:(?:srgbClr val|schemeClr val)="(\w+)"', shape)))
    fonts = sorted(set(re.findall(r'<a:latin typeface="([^"]*)"', shape)))
    sizes = sorted(set(int(s) // 100 for s in re.findall(r'<a:rPr[^>]*\ssz="(\d+)"', shape)))
    print(f'{ph.group(1) if ph else "shape"}: {text}\n   farbe={colors} schrift={fonts} groesse={sizes or "Layout"}')
