# -*- coding: utf-8 -*-
"""A 表：补充统计 + 导出图号清单"""
import openpyxl, json, collections, re

path = r"数据\生产在制总表参考.xlsx"
wb = openpyxl.load_workbook(path, data_only=True)
ws = wb["生产总表"]

def s(v): return "" if v is None else str(v).strip()

detail = [r for r in range(5, ws.max_row + 1) if re.match(r"^YM\d{2}-", s(ws[f"A{r}"].value))]
print("detail rows:", len(detail), "first/last:", detail[0], detail[-1])

kdist = collections.Counter(); cross = collections.Counter(); ldist = collections.Counter()
k_empty_j_filled = 0; k_done_j_empty = 0
bcount = collections.Counter()
pn_unique = collections.OrderedDict()
fig_raw = collections.Counter(); fig_strip_issue = []
for r in detail:
    K = s(ws[f"K{r}"].value); I = ws[f"I{r}"].value; J = ws[f"J{r}"].value; B = s(ws[f"B{r}"].value)
    L = s(ws[f"L{r}"].value)
    ldist[L if L else "<空>"] += 1
    try: iv = float(I) if I not in (None, "") else 0.0
    except Exception: iv = -1
    cross[(K or "<空>", "I>0" if iv > 0 else ("I=0" if iv == 0 else "I非数值"))] += 1
    if K == "" and J not in (None, ""): k_empty_j_filled += 1
    if K == "已交付" and J in (None, ""): k_done_j_empty += 1
    if B: bcount[B] += 1
    pn_unique[s(ws[f"A{r}"].value)] = pn_unique.get(s(ws[f"A{r}"].value), 0) + 1
    E = ws[f"E{r}"].value
    fig_raw[E] += 1

print("K x I 交叉:", dict(cross))
print("L(在制品状态) 分布:", ldist.most_common(12))
print("K空但J有值:", k_empty_j_filled, " K=已交付但J空:", k_done_j_empty)
print("生产编号去重数:", len(pn_unique), " 重复编号样例:", [k for k, v in pn_unique.items() if v > 1][:10])
print("订单编号不同值数:", len(bcount), " 出现>1次的订单号:", [(k, v) for k, v in bcount.items() if v > 1][:10])
print("订单编号样例(前5):", list(bcount)[:5])

figs = sorted({s(v) for v in fig_raw if s(v)})
print("图号去重数(去空白后):", len(figs))
print("图号原值含前后空白的条目数:", sum(1 for v in fig_raw if v is not None and str(v) != str(v).strip()))
for v in fig_raw:
    if v is not None and str(v) != str(v).strip():
        fig_strip_issue.append((repr(v), repr(str(v).strip()), fig_raw[v]))
print("前后空白样例:", fig_strip_issue[:5])

json.dump({"figs": figs}, open(r".tmp\tools\pn_A_figs.json", "w", encoding="utf-8"), ensure_ascii=False)
print("saved", len(figs))
print("图号样例20:", figs[:20])