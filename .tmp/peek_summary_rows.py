# -*- coding: utf-8 -*-
"""核查：生产编号列为空但订单总数有数值的行，确认只有第 4 行（数量汇总）。"""
import openpyxl

ws = openpyxl.load_workbook(r"数据\生产在制总表参考.xlsx", data_only=True)["生产总表"]
rows = []
for r in range(5, ws.max_row + 1):
    pid = ws.cell(r, 1).value
    h = ws.cell(r, 8).value
    if (pid in (None, "")) and isinstance(h, (int, float)) and not isinstance(h, bool):
        rows.append((r, h, ws.cell(r, 9).value, ws.cell(r, 5).value, ws.cell(r, 11).value))
print("编号列空且订单总数为数值的行数：", len(rows))
for x in rows[:10]:
    print("  第 %d 行 H=%s I=%s 图号=%r 状态=%r" % x)
