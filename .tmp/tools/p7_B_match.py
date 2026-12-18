# -*- coding: utf-8 -*-
"""B 表 Sheet1 分析 + 宽表 5 图号 × Sheet1 × A 表 三向匹配"""
import openpyxl, collections, json, unicodedata

def s(v): return "" if v is None else str(v).strip()

pB = r"数据\技术工时统计-参考.xlsm"
wbB = openpyxl.load_workbook(pB, data_only=True)
sh1 = wbB["Sheet1"]
print("[Sheet1] dims", sh1.dimensions, sh1.max_row, sh1.max_column)
# 表头原文（R2/R3）
hdr = {}
for c in range(1, sh1.max_column + 1):
    v2 = sh1.cell(2, c).value; v3 = sh1.cell(3, c).value
    hdr[c] = (v2, v3)
print("headers(r2,r3):", {k: v for k, v in hdr.items() if v[0] or v[1]})

# 明细行：A 列非空且形如 YM..
import re
rows = [r for r in range(4, sh1.max_row + 1) if s(sh1.cell(r, 1).value)]
print("A 列非空行数:", len(rows), "首末:", rows[:3], rows[-3:])

fig_col = 6
vals = [sh1.cell(r, fig_col).value for r in rows]
print("F 列(F%s) 非空数:" % fig_col, sum(1 for v in vals if s(v)))
uniq = collections.Counter()
for v in vals:
    uniq[s(v)] += 1
uniq.pop("", None)
print("F 列去重值数:", len(uniq))
top10 = [k for k, _ in uniq.most_common(10)]
print("F 列前10(按出现次数):", top10)
raw_ws = [v for v in vals if v is not None and str(v) != str(v).strip()]
print("F 列含前后空白条目:", len(raw_ws), raw_ws[:5])
fw = [v for v in vals if v is not None and "\u3000" in str(v)]
print("F 列含全角空格条目:", len(fw), fw[:5])
print("F 列样例3个:", [v for v in vals if s(v)][:3])

# 宽表 5 图号
wide = wbB["Sheet1 (3)"]
wide_figs = [wide.cell(r, 3).value for r in range(5, wide.max_row + 1)]
print("\n宽表 5 图号 raw:", wide_figs)
print("宽表 5 图号 strip:", [s(v) for v in wide_figs])

# A 表
wbA = openpyxl.load_workbook(r"数据\生产在制总表参考.xlsx", data_only=True)
wsA = wbA["生产总表"]
def s_(v): return "" if v is None else str(v).strip()
detail = [r for r in range(5, wsA.max_row + 1) if re.match(r"^YM\d{2}-", s_(wsA[f"A{r}"].value))]
idx = collections.defaultdict(list)
for r in detail:
    idx[s_(wsA[f"E{r}"].value)].append(r)
print("\nA 表图号索引条目:", len(idx), "明细行:", len(detail))

setF = {s(v) for v in vals if s(v)}
for wf in wide_figs:
    key = s(wf)
    print("\n" + "=" * 80)
    print("宽表图号:", repr(wf), "-> strip:", repr(key), "len", len(key))
    hits = idx.get(key, [])
    print("  A表命中明细行:", len(hits), hits[:10])
    for r in hits[:5]:
        print("    R%d 生产编号=%s 状态=%r 未完成=%r 数量=%r 订单=%r 计划=%r 实际=%r" % (
            r, s_(wsA[f"A{r}"].value), s_(wsA[f"K{r}"].value), wsA[f"I{r}"].value,
            wsA[f"H{r}"].value, s_(wsA[f"B{r}"].value), wsA[f"N{r}"].value, wsA[f"J{r}"].value))
    print("  Sheet1 命中:", sum(1 for v in vals if s(v) == key), " (raw equal:", sum(1 for v in vals if str(v) == str(wf)), ")")
    # 近似命中（strip 后相等但 raw 不等）
    approx = [(repr(v), repr(wf)) for v in vals if s(v) == key and str(v) != str(wf)]
    print("  近似命中(strip后相等):", approx[:5])
    near = [v for v in vals if s(v) and (s(v).replace(" ", "") == key.replace(" ", "") or unicodedata.normalize("NFKC", s(v)) == unicodedata.normalize("NFKC", key)) and s(v) != key]
    print("  规范化后近似:", [(repr(v)) for v in near[:5]])
    # A 表近似
    an = [k for k in idx if k and (k.replace(" ", "") == key.replace(" ", "") or unicodedata.normalize("NFKC", k) == unicodedata.normalize("NFKC", key)) and k != key]
    print("  A表近似(规范化后):", an[:5])
wbB.close(); wbA.close()