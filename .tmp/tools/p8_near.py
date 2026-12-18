# -*- coding: utf-8 -*-
"""子串/大小写/规范化 近似命中排查"""
import openpyxl, re, unicodedata, collections

def s(v): return "" if v is None else str(v).strip()

pA = r"数据\生产在制总表参考.xlsx"; pB = r"数据\技术工时统计-参考.xlsm"
wbA = openpyxl.load_workbook(pA, data_only=True); wsA = wbA["生产总表"]
detail = [r for r in range(5, wsA.max_row + 1) if re.match(r"^YM\d{2}-", s(wsA[f"A{r}"].value))]
a_figs = [(r, s(wsA[f"E{r}"].value)) for r in detail]

wbB = openpyxl.load_workbook(pB, data_only=True)
sh1 = wbB["Sheet1"]
b_figs = [(r, s(sh1.cell(r, 6).value)) for r in range(4, sh1.max_row + 1) if s(sh1.cell(r, 1).value)]

targets = ['D531-14476-200', '371-53-11-C2071-201', '371-53-16-C4387-203', '141A6121-16', '777-53-30-F2011-201']
stems = ['D531-14476', '371-53-11-C2071', '371-53-16-C4387', '141A6121', '777-53-30-F2011']
for t, stem in zip(targets, stems):
    ah = [(r, f) for r, f in a_figs if stem in f.upper()]
    bh = [(r, f) for r, f in b_figs if stem in f.upper()]
    print(f"{t}: 子串A命中{len(ah)} {ah[:4]} | 子串Sheet1命中{len(bh)} {bh[:4]}")

print("\n--- 大小写不敏感全等 ---")
a_up = collections.defaultdict(list)
for r, f in a_figs: a_up[f.upper()].append(r)
b_up = collections.defaultdict(list)
for r, f in b_figs: b_up[f.upper()].append(r)
for t in targets:
    print(f"  {t}: A={a_up.get(t.upper(), [])[:6]} Sheet1={b_up.get(t.upper(), [])[:6]}")

print("\n--- 含连字符变体：把 - 去掉比对 ---")
a_nodash = collections.defaultdict(list)
for r, f in a_figs: a_nodash[f.replace("-", "").upper()].append((r, f))
b_nodash = collections.defaultdict(list)
for r, f in b_figs: b_nodash[f.replace("-", "").upper()].append((r, f))
for t in targets:
    k = t.replace("-", "").upper()
    print(f"  {t}: A={a_nodash.get(k, [])[:4]} Sheet1={b_nodash.get(k, [])[:4]}")

print("\n--- Sheet1 中与 141A 相关 ---")
print([ (r,f) for r,f in b_figs if "141A6" in f.upper()][:10])
print("--- A 表中 141A6 相关 ---")
print([ (r,f) for r,f in a_figs if "141A6" in f.upper()][:10])
print("--- A 表 D531-1447 相关 ---")
print([(r,f) for r,f in a_figs if "D531-1447" in f.upper()][:10])
print("--- Sheet1 D531-1447 相关 ---")
print([(r,f) for r,f in b_figs if "D531-1447" in f.upper()][:10])
wbA.close(); wbB.close()