# -*- coding: utf-8 -*-
import openpyxl

wb = openpyxl.load_workbook(r"数据\技术工时统计-参考.xlsm", data_only=True)
s = wb["Sheet1 (3)"]
print("dims", s.max_row, s.max_column)
for r in range(1, s.max_row + 1):
    print("row", r)
    for c in range(1, s.max_column + 1):
        v = s.cell(r, c).value
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        L = openpyxl.utils.get_column_letter(c)
        print("   %s%d %r" % (L, c, v))
