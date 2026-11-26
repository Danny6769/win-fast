import re
from collections import namedtuple

Row = namedtuple('Row', 'kind segs block h', defaults=('plain', 1.0))

GAP = 0.5
LIST_GAP = 0.25
HEAD_GAP = 0.2
CODE_PAD = 0.3
RULE_H = 0.7

FENCE = re.compile(r'^\s*(```+|~~~+)')
HEAD = re.compile(r'^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$')
ITEM = re.compile(r'^(\s*)([-*+•]|\d{1,3}[.)])\s+(.*)$')
QUOTE = re.compile(r'^\s{0,3}>\s?(.*)$')
RULE = re.compile(r'^\s{0,3}([-*_])(\s*\1){2,}\s*$')
TABLE_SEP = re.compile(r'^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$')
INLINE = re.compile(
    r'(?P<tick>`+)\s?(?P<c>.+?)\s?(?P=tick)'
    r'|(?<![\w*])\*\*\*(?=\S)(?P<bi>.+?)(?<=\S)\*\*\*'
    r'|(?<![\w*])\*\*(?=\S)(?P<b>.+?)(?<=\S)\*\*'
    r'|(?<![\w_])__(?=\S)(?P<b2>.+?)(?<=\S)__(?!\w)'
    r'|(?<![\w*])\*(?=[^\s*])(?P<i>.+?)(?<=[^\s*])\*(?![\w*])'
    r'|(?<![\w_])_(?=[^\s_])(?P<i2>.+?)(?<=[^\s_])_(?![\w_])'
    r'|~~(?=\S)(?P<s>.+?)(?<=\S)~~'
    r'|\[(?P<l>[^\]\n]+)\]\([^)\s]*(?:\s+"[^"]*")?\)'
    r'|<(?P<url>https?://[^>\s]+)>'
    r'|\\(?P<esc>[\\`*_{}\[\]()#+\-.!~>|])')
NESTED = (('bi', 'bi'), ('b', 'b'), ('b2', 'b'), ('i', 'i'), ('i2', 'i'), ('s', 's'), ('l', 'l'))


def with_style(style, flag):
    return ''.join(sorted(set(style) | set(flag)))


def inline_spans(text, style=''):
    spans = []
    pos = 0
    for m in INLINE.finditer(text):
        if m.start() > pos:
            spans.append((style, text[pos:m.start()]))
        g = m.groupdict()
        nested = next(((g[name], flag) for name, flag in NESTED if g[name]), None)
        if g['c']:
            spans.append(('c', g['c']))
        elif nested:
            spans += inline_spans(nested[0], with_style(style, nested[1]))
        elif g['url']:
            spans.append((with_style(style, 'l'), g['url']))
        else:
            spans.append((style, g['esc']))
        pos = m.end()
    if pos < len(text):
        spans.append((style, text[pos:]))
    merged = []
    for style_, part in spans:
        if not part:
            continue
        if merged and merged[-1][0] == style_:
            merged[-1] = (style_, merged[-1][1] + part)
        else:
            merged.append((style_, part))
    return merged


def table_cells(line):
    line = line.strip()
    if line.startswith('|'):
        line = line[1:]
    if line.endswith('|'):
        line = line[:-1]
    return [cell.strip() for cell in line.split('|')]


def md_blocks(text):
    lines = text.replace('\r\n', '\n').replace('\t', '    ').split('\n')
    blocks = []
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = FENCE.match(line)
        if fence:
            mark = fence.group(1)
            body = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(mark):
                body.append(lines[i].rstrip())
                i += 1
            i += 1
            indent = min((len(b) - len(b.lstrip()) for b in body if b.strip()), default=0)
            blocks.append(('code', [b[indent:] for b in body]))
            continue
        i += 1
        if not line.strip():
            blocks.append(('break',))
            continue
        if '|' in line and i < len(lines) and '-' in lines[i] and TABLE_SEP.match(lines[i]):
            rows = [table_cells(line)]
            i += 1
            while i < len(lines) and '|' in lines[i] and lines[i].strip():
                rows.append(table_cells(lines[i]))
                i += 1
            blocks.append(('table', rows))
            continue
        m = HEAD.match(line)
        if m:
            blocks.append(('head', len(m.group(1)), m.group(2)))
            continue
        if RULE.match(line):
            blocks.append(('rule',))
            continue
        m = ITEM.match(line)
        if m:
            marker = m.group(2)
            if not marker[0].isdigit():
                marker = '•' if len(m.group(1)) < 2 else '◦'
            blocks.append(('item', min(3, len(m.group(1)) // 2), marker, m.group(3)))
            continue
        m = QUOTE.match(line)
        if m:
            blocks.append(('quote', m.group(1)))
            continue
        if blocks and blocks[-1][0] == 'item' and line[:1].isspace():
            kind, depth, marker, body = blocks[-1]
            blocks[-1] = (kind, depth, marker, body + ' ' + line.strip())
            continue
        blocks.append(('line', line.strip()))
    return blocks


def fit_prefix(text, style, room, measure):
    lo, hi = 1, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if measure(text[:mid], style) <= room:
            lo = mid
        else:
            hi = mid - 1
    return lo


def wrap_spans(spans, width, measure):
    words = []
    pending = False
    for style, text in spans:
        pieces = [text] if style == 'c' else re.findall(r'\s+|\S+', text)
        for piece in pieces:
            if style != 'c' and piece.isspace():
                pending = True
                continue
            if words and not pending:
                words[-1][1].append((style, piece))
            else:
                words.append([bool(words), [(style, piece)]])
            pending = False
    lines, line, x = [], [], 0

    def space(style):
        return measure(' ', '' if style == 'c' else style)

    def put(style, text, spaced):
        nonlocal x
        if line and line[-1][1] == style and style != 'c':
            seg = line[-1]
            seg[2] += (' ' if spaced else '') + text
        else:
            line.append([x + (space(style) if spaced else 0), style, text])
        x = line[-1][0] + measure(line[-1][2], style)

    for spaced, parts in words:
        w = sum(measure(t, s) for s, t in parts)
        gap = space(parts[0][0]) if line and spaced else 0
        if line and x + gap + w > width:
            lines.append(line)
            line, x, gap = [], 0, 0
        if x + gap + w <= width:
            for n, (style, text) in enumerate(parts):
                put(style, text, n == 0 and bool(gap))
            continue
        for style, text in parts:
            while text:
                if measure(text, style) <= width - x:
                    put(style, text, False)
                    break
                cut = fit_prefix(text, style, width - x, measure)
                if line and measure(text[:cut], style) > width - x:
                    lines.append(line)
                    line, x = [], 0
                    continue
                put(style, text[:cut], False)
                lines.append(line)
                line, x = [], 0
                text = text[cut:]
    if line:
        lines.append(line)
    return [tuple((seg[0], seg[1], seg[2]) for seg in row) for row in lines]


def shifted(segs, dx):
    return tuple((x + dx, style, text) for x, style, text in segs)


def mono_rows(text, width, measure, style):
    if not text:
        return [()]
    per = max(1, int(width // max(1, measure('0', style))))
    return [((0, style, text[i:i + per]),) for i in range(0, len(text), per)]


def family(block):
    return {'line': 'para', 'item': 'list'}.get(block, block)


def md_rows(text, width, measure, kind='text'):
    rows = []
    step = measure('    ', '')
    broke = False
    last = None
    for block in md_blocks(text):
        t = block[0]
        if t == 'break':
            broke = True
            continue
        fam = family(t)
        if rows:
            if last == 'head':
                gap = HEAD_GAP
            elif fam == last == 'list':
                gap = LIST_GAP if broke else 0
            elif broke or fam != last or fam in ('code', 'table', 'rule', 'head'):
                gap = GAP
            else:
                gap = 0
            if gap:
                rows.append(Row(kind, (), 'gap', gap))
        broke = False
        last = fam
        if t == 'line':
            rows += [Row(kind, segs, 'para') for segs in wrap_spans(inline_spans(block[1]), width, measure)]
        elif t == 'head':
            rows += [Row(kind, segs, 'head') for segs in wrap_spans(inline_spans(block[2], 'bh'), width, measure)]
        elif t == 'item':
            _, depth, marker, body = block
            x0 = depth * step
            tx = x0 + max(measure(marker, ''), measure('0.', '')) + measure('  ', '')
            lines = wrap_spans(inline_spans(body), width - tx, measure) or [()]
            rows.append(Row(kind, ((x0, '', marker),) + shifted(lines[0], tx), 'item'))
            rows += [Row(kind, shifted(segs, tx), 'item') for segs in lines[1:]]
        elif t == 'quote':
            lines = wrap_spans(inline_spans(block[1]), width - step, measure) or [()]
            rows += [Row(kind, shifted(segs, step), 'quote') for segs in lines]
        elif t == 'code':
            pad = measure('  ', 'k')
            rows.append(Row(kind, (), 'code', CODE_PAD))
            for line in block[1] or ['']:
                rows += [Row(kind, shifted(segs, pad), 'code') for segs in mono_rows(line, width - 2 * pad, measure, 'k')]
            rows.append(Row(kind, (), 'code', CODE_PAD))
        elif t == 'table':
            cells = [[''.join(part for _, part in inline_spans(c)) for c in r] for r in block[1]]
            cols = max(len(r) for r in cells)
            cells = [r + [''] * (cols - len(r)) for r in cells]
            widths = [max(len(r[c]) for r in cells) for c in range(cols)]
            for n, r in enumerate(cells):
                line = '  '.join(c.ljust(w) for c, w in zip(r, widths)).rstrip()
                style = 'bk' if n == 0 else 'k'
                rows += [Row(kind, segs, 'table') for segs in mono_rows(line, width, measure, style)]
        elif t == 'rule':
            rows.append(Row(kind, (), 'rule', RULE_H))
    return rows


def plain(rows):
    return [(row.kind, ''.join(text for _, _, text in row.segs)) for row in rows if row.block != 'gap'
            and not (row.block == 'code' and row.h != 1.0)]
