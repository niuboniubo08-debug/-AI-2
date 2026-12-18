# -*- coding: utf-8 -*-
"""A 表收尾：I 非数值行、B 连续性；B 表结构探测"""
import openpyxl, re, collections, sys

def s(v): return "" if v is None else str(v).strip()

p = r"数据\生产在制总表参考.xlsx"
wb = openpyxl.load_workbook(p, data_only=True)
ws = wb["生产总表"]
for r in range(5, ws.max_row + 1):
    if re.match(r"^YM\d{2}-", s(ws[f"A{r}"].value)):
        I = ws[f"I{r}"].value
        try:
            float(I)
        except Exception:
            print("I非数值:", r, repr(I), s(ws[f"A{r}"].value), s(ws[f"K{r}"].value))
# B 连续性
runs = []
cur = None
for r in range(5, ws.max_row + 1):
    B = s(ws[f"B{r}"].value)
    if B:
        if cur and cur[0] == B and cur[2] == r - 1:
            cur[2] = r; cur[3] += 1
        else:
            cur = [B, r, r, 1]; runs.append(cur)
print("订单号连续段数:", len(runs), "段长分布:", collections.Counter(x[3] for x in runs).most_common())
print("跨多行的订单号段:", [x for x in runs if x[3] > 1][:5])
wb.close()

print("\n\n===== B 表 =====")
p2 = r"数据\技术工时统计-参考.xlsm"
wb2 = openpyxl.load_workbook(p2, data_only=True, keep_vba=False)
print("sheets:", [(ws.title, ws.max_row, ws.max_column, ws.sheet_state) for ws in wb2.worksheets])
for ws in wb2.worksheets:
    print("=" * 90)
    print(f"[{ws.title}] rows={ws.max_row} cols={ws.max_column}")
    for r in range(1, min(8, ws.max_row) + 1):
        cells = [f"{c}={ws.cell(r,c).value!r}" for c in range(1, min(ws.max_column, 30) + 1)
                 if ws.cell(r, c).value is not None and s(ws.cell(r, c).value) != ""]
        print(f"  R{r}: " + (" | ".join(cells) if cells else "<empty>"))
wb2.close()