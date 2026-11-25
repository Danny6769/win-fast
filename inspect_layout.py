import re
import sys
import zipfile

z = zipfile.ZipFile(sys.argv[1])
for slide in ('slide1.xml', 'slide2.xml'):
    rels = z.read(f'ppt/slides/_rels/{slide}.rels').decode()
    lay = re.search(r'slideLayouts/(slideLayout\d+\.xml)', rels).group(1)
    x = z.read('ppt/slideLayouts/' + lay).decode()
    print(slide, lay)
    for sp in re.findall(r'<p:sp>.*?</p:sp>', x, re.S):
        ph = re.search(r'<p:ph[^>]*>', sp)
        print('  ', ph.group(0) if ph else 'shape', re.findall(r'algn="(\w+)"', sp)[:3], re.findall(r'sz="(\d+)"', sp)[:3])
