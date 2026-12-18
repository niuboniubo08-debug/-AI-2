# -*- coding: utf-8 -*-
"""A 表：行类型识别 + 全量统计 + 公式探查"""
import openpyxl, re, collections
from openpyxl.utils import get_column_letter

path = r"数据\生产在制总表参考.xlsx"
wbv = openpyxl.load_workbook(path, data_only=True)
wbf = openpyxl.load_workbook(path, data_only=False)
ws = wbv["生产总表"]; wsf = wbf["生产总表"]

print("max_row", ws.max_row, "max_col", ws.max_column)
print("--- 公式抽样 R2..R6 / R4 / R17 / R38 / R97 ---")
for r in (4, 5, 16, 17, 37, 38, 96, 97):
    fs = [(get_column_letter(c) + str(r), wsf.cell(r, c).value) for c in range(1, 36)
          if isinstance(wsf.cell(r, c).value, str) and wsf.cell(r, c).value.startswith("=")]
    print(f"R{r} formulas:", fs[:8])

def s(v):
    return "" if v is None else str(v).strip()

# 行分类
types = collections.Counter()
special = []
detail_rows = []
for r in range(5, ws.max_row + 1):
    A, B, D, E = s(ws[f"A{r}"].value), s(ws[f"B{r}"].value), s(ws[f"D{r}"].value), s(ws[f"E{r}"].value)
    H, I, J, K = ws[f"H{r}"].value, ws[f"I{r}"].value, ws[f"J{r}"].value, s(ws[f"K{r}"].value)
    rowvals = [ws.cell(r, c).value for c in range(1, 36)]
    nonempty = sum(1 for v in rowvals if v is not None and s(v) != "")
    if nonempty == 0:
        types["空行"] += 1
        continue
    if re.match(r"^YM\d{2}-", A):
        types["明细行(生产编号YMxx-)"] += 1
        detail_rows.append(r)
    else:
        types["非明细行"] += 1
        special.append((r, A, B, D, E, H, I, J, K, nonempty))
print("types:", dict(types))
print("--- 非明细行全部（前80条）---")
for t in special[:80]:
    print("  R%d A=%r B=%r D=%r E=%r H=%r I=%r J=%r K=%r nonempty=%d" % t)
print("非明细行总数:", len(special))

# 明细行统计
stat = collections.Counter()
kdist = collections.Counter()
i_pos = []
contra = []
b_empty = 0
b_filled = []
j_nonempty = 0
h_sum = 0; i_sum = 0
ow_nonempty = []
for r in detail_rows:
    I = ws[f"I{r}"].value; K = s(ws[f"K{r}"].value); B = s(ws[f"B{r}"].value)
    H = ws[f"H{r}"].value; J = ws[f"J{r}"].value
    kdist[K if K else "<空>"] += 1
    try:
        iv = float(I) if I not in (None, "") else 0.0
    except Exception:
        iv = None
    if iv is None:
        stat["I非数值"] += 1
    elif iv > 0:
        i_pos.append((r, s(ws[f"A{r}"].value), K, I, s(ws[f"E{r}"].value)))
    if H not in (None, ""):
        try: h_sum += float(H)
        except Exception: pass
    if I not in (None, ""):
        try: i_sum += float(I)
        except Exception: pass
    if B:
        b_filled.append(r)
    else:
        b_empty += 1
    if J not in (None, ""):
        j_nonempty += 1
    # 矛盾：已交付但 I>0
    if K == "已交付" and iv and iv > 0:
        contra.append((r, s(ws[f"A{r}"].value), K, I, s(ws[f"E{r}"].value), B))
    # 未交付但 I=0
    if K != "已交付" and (iv == 0) and K != "":
        stat["K非已交付且I=0"] += 1
    # O..W 非空
    for c in range(15, 24):
        v = ws.cell(r, c).value
        if v is not None and s(v) != "":
            ow_nonempty.append((r, get_column_letter(c), v))

print("\n明细行数:", len(detail_rows), "H合计:", h_sum, "I合计:", i_sum)
print("I>0 行数:", len(i_pos))
print("K分布:", kdist.most_common())
print("B(订单编号)为空行数:", b_empty, " 非空行数:", len(b_filled), "样例非空行:", b_filled[:10])
print("J(实际交付日期)非空:", j_nonempty)
print("矛盾(已交付且I>0):", len(contra))
for c in contra[:15]:
    print("   ", c)
print("O..W 非空单元格数:", len(ow_nonempty), ow_nonempty[:10])
print("\nI>0 样例前10:", i_pos[:10])