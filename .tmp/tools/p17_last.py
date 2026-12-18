# -*- coding: utf-8 -*-
"""收尾：A 表空白订单号行、图号 strip 明细；Sheet1 状态分布与图号前10"""
import openpyxl, collections, re

def s(v): return "" if v is None else str(v).strip()

pA = r"数据\生产在制总表参考.xlsx"
wb = openpyxl.load_workbook(pA, data_only=True); ws = wb["生产总表"]
detail = [r for r in range(5, ws.max_row + 1) if re.match(r"^YM\d{2}-", s(ws[f"A{r}"].value))]
ws_only = [(r, repr(ws[f"B{r}"].value)) for r in detail if ws[f"B{r}"].value not in (None, "") and not s(ws[f"B{r}"].value)]
print("订单编号仅空白行:", ws_only)
fig_ws = [(r, repr(ws[f"E{r}"].value)) for r in detail if ws[f"E{r}"].value not in (None, "") and not s(ws[f"E{r}"].value)]
print("图号仅空白行:", fig_ws)
print("图号前后空白7行:", [(r, repr(ws[f"E{r}"].value)) for r in detail if ws[f"E{r}"].value is not None and str(ws[f"E{r}"].value) != str(ws[f"E{r}"].value).strip()])
print("图号空行数:", sum(1 for r in detail if s(ws[f"E{r}"].value) == ""))
print("零件名称空行数:", sum(1 for r in detail if s(ws[f"F{r}"].value) == ""))
print("总数校验 H/I:", sum(ws[f"H{r}"].value for r in detail if isinstance(ws[f"H{r}"].value, int)),
      sum(ws[f"I{r}"].value for r in detail))
print("订单编号不同值:", len({s(ws[f"B{r}"].value) for r in detail if s(ws[f"B{r}"].value)}))
wb.close()

print("\n=== Sheet1 ===")
wb2 = openpyxl.load_workbook(r"数据\技术工时统计-参考.xlsm", data_only=True); sh = wb2["Sheet1"]
rows = [r for r in range(4, sh.max_row + 1) if s(sh.cell(r, 1).value)]
print("明细行:", len(rows), "首/末:", rows[0], rows[-1])
print("完成状态(K) 分布:", collections.Counter(s(sh.cell(r, 11).value) or "<空>" for r in rows).most_common())
print("在制品状态(L) 分布:", collections.Counter(s(sh.cell(r, 12).value) or "<空>" for r in rows).most_common(12))
print("未完成(J=10) >0 行数:", sum(1 for r in rows if isinstance(sh.cell(r, 10).value, (int, float)) and sh.cell(r, 10).value > 0))
figs = [s(sh.cell(r, 6).value) for r in rows if s(sh.cell(r, 6).value)]
print("F 列前10(按行序):", figs[:10])
c = collections.Counter(figs)
print("F 列前10(按频次):", c.most_common(10))
print("图号空行:", sum(1 for r in rows if not s(sh.cell(r, 6).value)))
print("订单号(B=3)非空:", sum(1 for r in rows if s(sh.cell(r, 3).value)))
print("机型/项目(B=2)非空:", sum(1 for r in rows if s(sh.cell(r, 2).value)))
print("明细首行样例:", [sh.cell(6, c_).value for c_ in (1, 3, 6, 9, 10, 11, 14)])
wb2.close()