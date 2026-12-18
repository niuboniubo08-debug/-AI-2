# -*- coding: utf-8 -*-
"""E 表：xlrd 打开 OLE2(实为 .xls) → sheet 列表/范围/前几行"""
import xlrd

p = r"数据\计划表参考2.xlsx"
bk = xlrd.open_workbook(p, formatting_info=False)
print("sheets:", bk.sheet_names())
for sh in bk.sheets():
    print(f"[{sh.name}] nrows={sh.nrows} ncols={sh.ncols}")
print("=" * 100)
for sh in bk.sheets():
    print(f"--- {sh.name} (nrows={sh.nrows}, ncols={sh.ncols}) ---")
    for r in range(min(sh.nrows, 8)):
        vals = [(xlrd.colname(c), sh.cell_value(r, c)) for c in range(min(sh.ncols, 40))
                if str(sh.cell_value(r, c)).strip() != ""]
        print(f"  R{r+1}: " + (" | ".join(f"{k}={v!r}" for k, v in vals) if vals else "<empty>"))