# -*- coding: utf-8 -*-
"""核对 I 列分布（确定性重算）；B 宽表工序明细；C 车间/合列统计"""
import openpyxl, collections, re
import xlrd

pA = r"数据\生产在制总表参考.xlsx"
wb = openpyxl.load_workbook(pA, data_only=True); ws = wb["生产总表"]
def s(v): return "" if v is None else str(v).strip()
detail = [r for r in range(5, ws.max_row + 1) if re.match(r"^YM\d{2}-", s(ws[f"A{r}"].value))]
c = collections.Counter()
for r in detail:
    K = s(ws[f"K{r}"].value) or "<空>"; I = ws[f"I{r}"].value
    c[(K, I > 0)] += 1
print("K x (I>0):", dict(c))
print("I>0 总数:", sum(1 for r in detail if ws[f'I{r}'].value > 0))
print("已交付且I>0 明细:", [(r, s(ws[f'A{r}'].value), ws[f'I{r}'].value) for r in detail if s(ws[f"K{r}"].value) == "已交付" and ws[f"I{r}"].value > 0])
print("H 合计:", sum(ws[f"H{r}"].value for r in detail if isinstance(ws[f"H{r}"].value, (int, float))),
      "I 合计:", sum(ws[f"I{r}"].value for r in detail))
print("K=空 且 I>0:", sum(1 for r in detail if not s(ws[f"K{r}"].value) and ws[f"I{r}"].value > 0))
print("K=空 且 I=0:", sum(1 for r in detail if not s(ws[f"K{r}"].value) and ws[f"I{r}"].value == 0))
print("J 非空:", sum(1 for r in detail if ws[f"J{r}"].value not in (None, "")))
print("K=已交付 且 J空:", [(r, s(ws[f'A{r}'].value)) for r in detail if s(ws[f"K{r}"].value) == "已交付" and ws[f"J{r}"].value in (None, "")])
print("K=空 且 J非空:", sum(1 for r in detail if not s(ws[f"K{r}"].value) and ws[f"J{r}"].value not in (None, "")))
print("K=已退料 且 J非空:", sum(1 for r in detail if s(ws[f"K{r}"].value) == "已退料" and ws[f"J{r}"].value not in (None, "")))
print("未完成>0 且 K=已退料/已取消:", sum(1 for r in detail if s(ws[f"K{r}"].value) in ("已退料", "已取消") and ws[f"I{r}"].value > 0))
print("N 非空:", sum(1 for r in detail if ws[f'N{r}'].value not in (None, "")))
print("AE 非空:", sum(1 for r in detail if ws[f'AE{r}'].value not in (None, "")))
wb.close()

print("\n===== B 宽表工序明细 =====")
pB = r"数据\技术工时统计-参考.xlsm"
wb2 = openpyxl.load_workbook(pB, data_only=True); w = wb2["Sheet1 (3)"]
# 工序块：H..CE，每 4 列，块首列号 -> 工序号(表头 R1)
blocks = []
for c0 in range(8, 104, 4):
    num = w.cell(1, c0).value
    mach = w.cell(2, c0).value
    blocks.append((c0, num, mach))
print("块:", [(xl if False else None) or c0 for c0, _, _ in blocks])
from openpyxl.utils import get_column_letter as L
for r in range(5, w.max_row + 1):
    fig = w.cell(r, 3).value; name = w.cell(r, 4).value
    print(f"\n图号 {fig!r} 名称 {name!r} 材料 {w.cell(r,5).value!r} 规格 {w.cell(r,6).value!r} 财务审核工时 {w.cell(r,7).value!r}")
    n = 0
    for c0, num, _ in blocks:
        mach = w.cell(r, c0).value; cont = w.cell(r, c0 + 1).value
        prep = w.cell(r, c0 + 2).value; unit = w.cell(r, c0 + 3).value
        if mach in (None, "") and cont in (None, ""):
            continue
        n += 1
        print(f"   工序块{L(c0)}号={num!r} 机台={mach!r} 内容={cont!r} 准备={prep!r} 单件={unit!r}")
    print("   工序数:", n)
wb2.close()

print("\n===== C 设备 =====")
bk = xlrd.open_workbook(r"数据\主要设备清单-YM2612.xls")
sh = bk.sheet_by_index(0)
tot = 0; dept = collections.Counter(); dept_rows = collections.Counter()
for r in range(2, sh.nrows):
    q = sh.cell_value(r, 4); d = str(sh.cell_value(r, 8)).strip()
    q = float(q) if q != "" else 0
    tot += q; dept[d] += q; dept_rows[d] += 1
print("记录数:", sh.nrows - 2, "数量合计:", tot)
print("车间台数:", dept.most_common())
print("车间行数:", dept_rows.most_common())
print("数量>1 行:", [(r+1, sh.cell_value(r,1), sh.cell_value(r,2), sh.cell_value(r,4)) for r in range(2, sh.nrows) if float(sh.cell_value(r,4)) > 1])
print("设备名称去重:", sorted({str(sh.cell_value(r,1)).strip() for r in range(2, sh.nrows)}))
print("G 列(行程范围)空值行:", [r+1 for r in range(2, sh.nrows) if str(sh.cell_value(r,6)).strip()==""])
print("G 列样例:", [sh.cell_value(r,6) for r in (2,3,10,19,20,26)])
