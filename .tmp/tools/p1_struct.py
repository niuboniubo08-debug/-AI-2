# -*- coding: utf-8 -*-
"""结构探查：逐表打印 sheet 名、行列数、前 N 行原文（列字母标注）"""
import sys, openpyxl
from openpyxl.utils import get_column_letter

path = sys.argv[1]
rows_n = int(sys.argv[2]) if len(sys.argv) > 2 else 8
wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
print("FILE:", path)
print("SHEETS:", wb.sheetnames)
for ws in wb.worksheets:
    print("=" * 100)
    print(f"[SHEET] {ws.title!r}  max_row={ws.max_row} max_col={ws.max_column} state={ws.sheet_state}")
    for r in range(1, min(ws.max_row, rows_n) + 1):
        cells = []
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            if v is not None and str(v).strip() != "":
                cells.append(f"{get_column_letter(c)}={v!r}")
        if cells:
            print(f"  R{r}: " + " | ".join(cells))
        else:
            print(f"  R{r}: <empty>")
wb.close()