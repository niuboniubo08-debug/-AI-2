# -*- coding: utf-8 -*-
import openpyxl
from openpyxl.utils import get_column_letter as L

path = r"数据\生产在制总表参考.xlsx"
wb = openpyxl.load_workbook(path, data_only=True)
wbf = openpyxl.load_workbook(path, data_only=False)
ws, wsf = wb["生产总表"], wbf["生产总表"]
for r in (4, 10):
    cells = []
    for c in range(1, 36):
        v = ws.cell(r, c).value
        f = wsf.cell(r, c).value
        if v in (None, "") and f in (None, ""):
            continue
        cells.append("%s=%r%s" % (L(c), v, ("  公式:%s" % f) if isinstance(f, str) and f.startswith("=") else ""))
    print("第 %d 行：%s" % (r, "；".join(cells)))
