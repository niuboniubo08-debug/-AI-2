# -*- coding: utf-8 -*-
import openpyxl

wb = openpyxl.load_workbook(r"数据\技术工时统计-参考.xlsm", data_only=True)
s = wb["Sheet1 (3)"]
blocks = [c for c in range(8, s.max_column + 1, 4)]
for r in range(5, s.max_row + 1):
    print("== row", r)
    for c in blocks:
        mach = s.cell(r, c).value
        op = s.cell(r, c + 1).value
        prep = s.cell(r, c + 2).value
        unit = s.cell(r, c + 3).value
        if all(v in (None, "") for v in (mach, op, prep, unit)):
            continue
        print("   blk@%s | %r | %r | prep=%r | unit=%r"
              % (openpyxl.utils.get_column_letter(c), mach, op, prep, unit))
