# -*- coding: utf-8 -*-
"""C 表 (xls) 结构：sheet 列表、表头、全部数据行"""
import xlrd

p = r"数据\主要设备清单-YM2612.xls"
bk = xlrd.open_workbook(p, formatting_info=False)
print("sheets:", bk.sheet_names())
for sh in bk.sheets():
    print("=" * 100)
    print(f"[{sh.name}] nrows={sh.nrows} ncols={sh.ncols}")
    for r in range(min(sh.nrows, 40)):
        vals = [(xlrd.colname(c), sh.cell_value(r, c)) for c in range(sh.ncols)
                if str(sh.cell_value(r, c)).strip() != ""]
        print(f"  R{r+1}: " + (" | ".join(f"{k}={v!r}" for k, v in vals) if vals else "<empty>"))