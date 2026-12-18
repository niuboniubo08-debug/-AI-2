# -*- coding: utf-8 -*-
"""B 表宽表：完整表头（1-2 行）+ 全数据行 + 合并区"""
import openpyxl
from openpyxl.utils import get_column_letter

p = r"数据\技术工时统计-参考.xlsm"
wb = openpyxl.load_workbook(p, data_only=True)
ws = wb["Sheet1 (3)"]
print("dims", ws.dimensions, ws.max_row, ws.max_column)
print("merged:", sorted(str(m) for m in ws.merged_cells.ranges))
print("--- header R1 ---")
for c in range(1, ws.max_column + 1):
    v = ws.cell(1, c).value
    print(f"  {get_column_letter(c)}1={v!r}")
print("--- header R2 ---")
for c in range(1, ws.max_column + 1):
    v = ws.cell(2, c).value
    if v is not None:
        print(f"  {get_column_letter(c)}2={v!r}")
print("--- data R3..R9 ---")
for r in range(3, ws.max_row + 1):
    cells = [f"{get_column_letter(c)}={ws.cell(r,c).value!r}" for c in range(1, ws.max_column + 1)
             if ws.cell(r, c).value is not None and str(ws.cell(r, c).value).strip() != ""]
    print(f"R{r}: " + (" | ".join(cells) if cells else "<empty>"))
wb.close()