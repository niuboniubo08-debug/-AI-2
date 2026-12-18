# -*- coding: utf-8 -*-
"""A 表：关键列样例值、单元格格式、I 非数值/文本行、汇总行清单、末段行"""
import openpyxl, collections, re, datetime

p = r"数据\生产在制总表参考.xlsx"
wb = openpyxl.load_workbook(p, data_only=True)
ws = wb["生产总表"]
def s(v): return "" if v is None else str(v).strip()
detail = [r for r in range(5, ws.max_row + 1) if re.match(r"^YM\d{2}-", s(ws[f"A{r}"].value))]

cols = {"A": "生产编号", "B": "订单编号", "C": "下单日期", "D": "客户编号", "E": "零件图号", "F": "零件名称",
        "G": "质量编号/系列号", "H": "数量", "I": "未完成数量", "J": "实际交付日期", "K": "交付状态",
        "L": "在制品状态", "M": "加工", "N": "已报计划交付日期", "O": "三轴/小三轴工时", "P": "三轴/龙门",
        "Q": "三轴/长桁", "R": "四轴工时", "S": "五轴工时", "T": "车1工时", "U": "车2工时",
        "V": "磨床工时", "W": "钳工工时", "X": "协作", "Y": "备注", "Z": "批次号", "AE": "要求交期",
        "AF": "客户来料单号", "AG": "下单备注"}
print("列 | 表头 | 非空数 | 格式 | 样例3")
for c, name in cols.items():
    vals = [(r, ws[f"{c}{r}"].value) for r in detail if ws[f"{c}{r}"].value not in (None, "")]
    fmts = collections.Counter(ws[f"{c}{r}"].number_format for r in detail)
    samples = [v for _, v in vals[:3]]
    print(f"{c} | {name} | {len(vals)} | {fmts.most_common(2)} | {samples}")

print("\n--- I 列类型分布 ---")
t = collections.Counter(type(ws[f'I{r}'].value).__name__ for r in detail)
print(t)
odd = [(r, repr(ws[f"I{r}"].value), s(ws[f"A{r}"].value), s(ws[f"K{r}"].value)) for r in detail
       if not isinstance(ws[f"I{r}"].value, (int, float)) or isinstance(ws[f"I{r}"].value, bool)]
print("非数值 I 行:", odd)

print("\n--- 各列日期形态样例 ---")
for c in ("C", "J", "N", "AE"):
    ex = [(r, ws[f"{c}{r}"].value) for r in detail if ws[f"{c}{r}"].value not in (None,)][:4]
    print(c, ex)

print("\n--- J 列类型计数 ---")
print(collections.Counter(type(ws[f"J{r}"].value).__name__ for r in detail))
print("N 列类型计数:", collections.Counter(type(ws[f"N{r}"].value).__name__ for r in detail))

print("\n--- 2740..2755 行 ---")
for r in range(2738, 2756):
    vals = [f"{k}={ws[k + str(r)].value!r}" for k in ("A", "B", "D", "E", "H", "I", "J", "K") if ws[k + str(r)].value not in (None, "")]
    print(f"R{r}: " + (" | ".join(vals) if vals else "<empty>"))

print("\n--- A 列传非 YM 形态值 ---")
print(sorted({s(ws[f'A{r}'].value) for r in range(5, ws.max_row + 1) if s(ws[f'A{r}'].value) and not re.match(r"^YM\d{2}-", s(ws[f'A{r}'].value))}))
print("\n--- K 列原文去重 ---", sorted({s(ws[f'K{r}'].value) for r in detail}))
print("--- L 列去重(前20) ---", collections.Counter(s(ws[f'L{r}'].value) for r in detail).most_common(20))
print("--- M 列(加工)去重前10 ---", collections.Counter(s(ws[f'M{r}'].value) for r in detail).most_common(10))