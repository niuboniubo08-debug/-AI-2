# -*- coding: utf-8 -*-
"""D 表全量 + 分布；E 表结构"""
import openpyxl, collections

def s(v): return "" if v is None else str(v).strip()

pD = r"数据\现有人员技能等级划分.xlsx"
wb = openpyxl.load_workbook(pD, data_only=True)
ws = wb["Sheet1"]
print("[D] max_row", ws.max_row, "max_col", ws.max_column, "merged", [str(m) for m in ws.merged_cells.ranges])
rows = []
for r in range(3, ws.max_row + 1):
    A, B, C, D, E, F = [ws.cell(r, c).value for c in range(1, 7)]
    if A is None and D is None:
        continue
    rows.append((r, A, s(B), s(C), s(D), E, s(F)))
print("人数:", len(rows))
for x in rows:
    print("  R%d 序号=%r 部门=%r 工种=%r 姓名=%r 年限=%r 等级=%r" % x)
print("等级分布:", collections.Counter(x[6] for x in rows).most_common())
print("部门分布(按行,含空白已向下填):")
dept = None; dd = collections.Counter()
for x in rows:
    if x[2]: dept = x[2]
    dd[dept] += 1
print("  ", dd.most_common())
print("工种分布:", collections.Counter(x[3] for x in rows).most_common())
print("部门x等级:", collections.Counter((x[2] or "<延续>", x[6]) for x in rows).most_common())
print("从业年限范围:", min(x[5] for x in rows if isinstance(x[5], (int, float))), max(x[5] for x in rows if isinstance(x[5], (int, float))))
print("是否有工号列/设备列:", {c: ws.cell(2, c).value for c in range(1, 12)})
wb.close()