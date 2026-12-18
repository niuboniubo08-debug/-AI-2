# -*- coding: utf-8 -*-
import pymupdf, hashlib, os, sys

p = '06-初赛在制交付方案/WJ-2026-04-精密加工AI智能排产与进度管控系统-初赛参赛初方案.pdf'
m = '06-初赛在制交付方案/WJ-2026-04-精密加工AI智能排产与进度管控系统-初赛参赛初方案.md'
d = pymupdf.open(p)
print('pages', d.page_count)
print('meta', {k: v for k, v in d.metadata.items() if k in ('title', 'author', 'subject', 'creator', 'producer')})
txt = ''.join(pg.get_text() for pg in d)
print('chars', len(txt))
for ch in ['"', '?', '\u201c', '\u201d']:
    print(repr(ch), txt.count(ch))
for k in ['2026.12.18', '2370', '2751', '405', '1930', '12.9', '1:1', '84%']:
    print(k, txt.count(k))
print('quotelines', [n + 1 for n, L in enumerate(open(m, encoding='utf-8').read().split('\n')) if '"' in L])
for f in (p, m):
    b = open(f, 'rb').read()
    print(os.path.basename(f), len(b), hashlib.sha256(b).hexdigest().upper())
