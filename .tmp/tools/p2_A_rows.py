# -*- coding: utf-8 -*-
"""A 表深挖：全表逐行概览（仅关键列）+ 合并单元格 + 空行分布"""
import openpyxl
from openpyxl.utils import get_column_letter

path = r"数据\生产在制总表参考.xlsx"
wb = openpyxl.load_workbook(path, data_only=True)
ws = wb["生产总表"]
print("merged:", len(ws.merged_cells.ranges))
print(sorted(str(m) for m in ws.merged_cells.ranges)[:60])

cols = ["A", "B", "D", "E", "F", "H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "R", "S", "T", "U", "V", "W", "X", "Y"]
for r in range(1, 121):
    vals = []
    for c in cols:
        v = ws[f"{c}{r}"].value
        if v is not None and str(v).strip() != "":
            vals.append(f"{c}={v!r}")
    print(f"R{r}: " + (" | ".join(vals) if vals else "<empty>"))
wb.close()