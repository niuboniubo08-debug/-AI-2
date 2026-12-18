# -*- coding: utf-8 -*-
"""复审核对单口径复验（只读，一次性遍历）：不改动任何源文件。"""
import sys, datetime
sys.path.insert(0, r'决赛/software')
import instock_classify as ic
import openpyxl
from collections import Counter

PATH = r'数据/生产在制总表参考.xlsx'
rep = ic.load_report(PATH, '生产总表')
detail_rows = {d.row for d in rep.details}
pending = {d.row for d in rep.details if d.verdict == ic.PENDING}
review = {d.row for d in rep.details if d.verdict == ic.REVIEW}

wb = openpyxl.load_workbook(PATH, data_only=True, read_only=True)
ws = wb['生产总表']
rows = {}
for idx, row in enumerate(ws.iter_rows(min_row=1, max_row=2760, max_col=31, values_only=True), start=1):
    rows[idx] = row   # 0-based tuple; col N → idx-1
wb.close()

def cell(r, c):
    return rows[r][c - 1]

def blank(v):
    return v is None or (isinstance(v, str) and not v.strip())

def isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)

def isdate(v):
    return isinstance(v, (datetime.datetime, datetime.date))

data = list(range(5, 2756))
print('数据区行数', len(data), '明细', len(detail_rows), '待跟产', len(pending), '待复核', len(review))

miss_all = [r for r in data if blank(cell(r, 2))]
print('B 列空：全表', len(miss_all), '明细', len([r for r in miss_all if r in detail_rows]),
      '405 内', len([r for r in miss_all if r in pending]))

ae_blank = [r for r in data if blank(cell(r, 1)) or blank(cell(r, 5))]
print('A 或 E 空：全表', len(ae_blank), '明细', len([r for r in ae_blank if r in detail_rows]))

j_all = [r for r in data if not blank(cell(r, 10))]
print('J 非空：全表', len(j_all), '数值', len([r for r in j_all if isnum(cell(r, 10))]),
      '日期', len([r for r in j_all if isdate(cell(r, 10))]),
      '| 405 内', len([r for r in j_all if r in pending]),
      '| 明细', len([r for r in j_all if r in detail_rows]))

pos = [r for r in data if isnum(cell(r, 9)) and cell(r, 9) > 0]
print('正余量：全表', len(pos), '明细', len([r for r in pos if r in detail_rows]),
      '已交付', len([r for r in pos if str(cell(r, 11)).strip() == '已交付']),
      '状态空', len([r for r in pos if blank(cell(r, 11))]))

print('405 内 L 空', len([r for r in pending if blank(cell(r, 12))]),
      '| 405 内 M 有值', len([r for r in pending if not blank(cell(r, 13))]))

pidc = Counter(cell(r, 1) for r in detail_rows if not blank(cell(r, 1)))
dups = {k: v for k, v in pidc.items() if v > 1}
print('编号重复组', len(dups), '行数', sum(dups.values()), sorted(dups.values(), reverse=True))
pdc = Counter((cell(r, 1), cell(r, 5)) for r in detail_rows if not blank(cell(r, 1)))
d2 = {k: v for k, v in pdc.items() if v > 1}
print('加图号重复组', len(d2), '行数', sum(d2.values()))

def parse_date(v):
    if isnum(v) and 20000 < v < 60000:
        return datetime.date(1899, 12, 30) + datetime.timedelta(days=int(v))
    if isdate(v):
        return v.date() if isinstance(v, datetime.datetime) else v
    if isinstance(v, str):
        t = v.strip().replace('年', '-').replace('月', '-').replace('日', '').replace('/', '-').replace('.', '-')
        try:
            return datetime.datetime.strptime(t.strip(), '%Y-%m-%d').date()
        except ValueError:
            return None
    return None

both = only_ae = only_n = neither = 0
late = same = early = 0
for r in pending:
    n, ae = parse_date(cell(r, 14)), parse_date(cell(r, 31))
    if n and ae:
        both += 1
        if n > ae: late += 1
        elif n == ae: same += 1
        else: early += 1
    elif ae: only_ae += 1
    elif n: only_n += 1
    else: neither += 1
print('可比', both, '晚', late, '同', same, '早', early, '| 仅AE', only_ae, '仅N', only_n,
      '双缺', neither, '| 合计', both + only_ae + only_n + neither)

print('405 内 B 空且待复核', len([r for r in pending if r in review and blank(cell(r, 2))]))
print('E 列首尾带空白', len([r for r in data if isinstance(cell(r, 5), str) and cell(r, 5) != cell(r, 5).strip()]))
