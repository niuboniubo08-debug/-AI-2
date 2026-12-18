# -*- coding: utf-8 -*-
"""决赛第 04 步｜设备与人员资源数据整理（只读，可复用）。

把企业给的两份资料读成资源对象：
  * 设备：设备类别(设备名称)、数量、型号、行程范围、备注、所属车间、来源行号；
          设备编号只留在内存对象上，导出/打印一律不带；
  * 人员：所属部门、工种、技能等级、来源行号；姓名只留在内存，导出/打印一律不带。

口径与边界
  * 表头按“序号/设备名称…”“部门/工种/姓名…”标签定位，标题行、表头行、空行单独处理；
  * 文本去首尾空白，内部换行保留原意（部门分组时用折叠空白后的键）；
  * 缺失字段保留为空并记入 missing，不补造设备能力、人员授权或在岗状态；
  * 技能等级只按企业说明原样保存，不据此推断谁能操作哪台设备，也不推断五轴授权、
    班次或可用时段。

调用示例（下一步人机适配）
--------------------------------------------------------------
    from resource_data import read_equipment, read_personnel

    equip, emeta = read_equipment("数据/主要设备清单-YM2612.xls")
    people, pmeta = read_personnel("数据/现有人员技能等级划分.xlsx")

    for e in equip[:3]:
        e.category, e.model, e.qty, e.tw, e.note, e.workshop, e.row
    people[0].dept, people[0].trade, people[0].grade, people[0].row
    people[0].name   # 仅内存可见，不要打印或写文件
--------------------------------------------------------------
"""

from __future__ import annotations

import json
import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

try:
    import xlrd
except ImportError:  # pragma: no cover
    xlrd = None

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None

# 设备表头与人员表头（按标签定位，不用固定行列）
EQUIP_HEAD = OrderedDict([
    ("seq", ("序号",)),
    ("category", ("设备名称", "设备类别")),
    ("code", ("设备编号",)),
    ("brand", ("品牌",)),
    ("qty", ("数量",)),
    ("model", ("设备型号", "型号")),
    ("tw", ("行程范围",)),
    ("note", ("备注",)),
    ("workshop", ("隶属车间", "所属车间", "车间")),
])
PERSON_HEAD = OrderedDict([
    ("seq", ("序号",)),
    ("dept", ("部门",)),
    ("trade", ("工种",)),
    ("name", ("姓名",)),
    ("years", ("从业年限",)),
    ("grade", ("技能水平定级", "技能等级")),
])

# 编号里出现这些分隔说明一个单元格写了多台设备：保留原文，不推测拆分
MULTI_SEP_RE = re.compile(r"[、,，/／]")
GRADE_KEYS = ("高级", "中级", "初级")

# 公共导出里禁止出现的字段（只保留在内存对象）
MEMORY_ONLY = ("code", "name")

NOT_PROVIDED = (
    "设备与工序的适配授权（哪台设备被批准加工哪类工序/精度）",
    "五轴或四轴设备的操作授权与持证人员清单",
    "班次、排班与每日可用工时",
    "设备可用时段、保养/停机计划与日历",
    "人员当日在岗状态与请假信息",
)


@dataclass
class Equipment:
    row: int
    category: str = ""
    qty: object = None
    model: str = ""
    tw: str = ""
    note: str = ""
    workshop: str = ""
    code: str = ""          # 仅内存
    brand: str = ""         # 仅内存
    seq: object = None
    multi_code: bool = False
    missing: list = field(default_factory=list)

    def as_public(self):
        """可写 JSON / 打印的字段（不含设备编号）。"""
        return OrderedDict([
            ("row", self.row), ("category", self.category), ("qty", self.qty),
            ("model", self.model), ("tw", self.tw), ("note", self.note),
            ("workshop", self.workshop), ("multi_code", self.multi_code),
            ("missing", list(self.missing)),
        ])


@dataclass
class Person:
    row: int
    dept: str = ""
    trade: str = ""
    grade: str = ""
    years: object = None
    name: str = ""          # 仅内存
    seq: object = None
    dept_from_merge: bool = False
    missing: list = field(default_factory=list)

    def as_public(self):
        """可写 JSON / 打印的字段（不含姓名）。"""
        return OrderedDict([
            ("row", self.row), ("dept", self.dept), ("trade", self.trade),
            ("grade", self.grade), ("years", self.years),
            ("dept_from_merge", self.dept_from_merge), ("missing", list(self.missing)),
        ])


# ---------------------------------------------------------------- 通用工具

def _txt(v):
    """单元格值 → 去首尾空白的文本；None/空白 → ""。"""
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    if isinstance(v, str):
        return v.strip()
    return str(v).strip()


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _str_key(text):
    """分组键：折叠内部空白与换行（只用于统计，不覆盖原字段）。"""
    return re.sub(r"\s+", "", text)


def _header_index(rows, spec, scan=8):
    """在前 scan 行里找表头：命中率最高的那一行。返回 (行下标, {键: 列下标})。"""
    best = (-1, 0, {})
    for i, row in enumerate(rows[:scan]):
        cells = [_str_key(_txt(c)) for c in row]
        cols, hit = {}, 0
        for key, aliases in spec.items():
            for c, text in enumerate(cells):
                if text and text in [_str_key(a) for a in aliases]:
                    if key not in cols:
                        cols[key] = c
                        hit += 1
                    break
        if hit > best[0]:
            best = (hit, i, cols)
    if best[0] < 2:
        raise ValueError("前 %d 行找不到表头标签（需要至少 2 个字段命中）" % scan)
    return best[1], best[2]


def _merged_owner(merged_ranges, row_idx, col_idx):
    """合并单元格：返回 (左上角行列) 或 None。行列均为 0 基。"""
    for r1, c1, r2, c2 in merged_ranges:
        if r1 <= row_idx <= r2 and c1 <= col_idx <= c2:
            return (r1, c1)
    return None


# ---------------------------------------------------------------- 读取：设备

def parse_equipment(rows, sheet=""):
    """rows: 二维值列表（含标题/表头）。返回 (设备列表, 元信息)。"""
    hi, cols = _header_index(rows, EQUIP_HEAD)
    items = []
    for i in range(hi + 1, len(rows)):
        row = rows[i]
        if not any(_txt(c) for c in row):
            continue                                    # 空行
        rec = Equipment(row=i + 1)
        rec.seq = _num(row[cols["seq"]]) if "seq" in cols else None
        rec.category = _txt(row[cols["category"]]) if "category" in cols else ""
        rec.code = _txt(row[cols["code"]]) if "code" in cols else ""
        rec.brand = _txt(row[cols["brand"]]) if "brand" in cols else ""
        rec.model = _txt(row[cols["model"]]) if "model" in cols else ""
        rec.tw = _txt(row[cols["tw"]]) if "tw" in cols else ""
        rec.note = _txt(row[cols["note"]]) if "note" in cols else ""
        rec.workshop = _txt(row[cols["workshop"]]) if "workshop" in cols else ""
        rec.qty = _num(row[cols["qty"]]) if "qty" in cols else None
        if not rec.category:
            continue                                    # 没有设备名称的行不是设备记录
        rec.multi_code = bool(MULTI_SEP_RE.search(rec.code))
        # “设备编号”只以字段名的形式出现在缺失清单里（不导出编号值）
        for fname, val in (("设备名称", rec.category), ("设备编号", rec.code),
                           ("数量", rec.qty), ("设备型号", rec.model),
                           ("行程范围", rec.tw), ("备注", rec.note),
                           ("所属车间", rec.workshop)):
            if val in (None, ""):
                rec.missing.append(fname)
        items.append(rec)
    meta = OrderedDict([
        ("sheet", sheet), ("header_row", hi + 1),
        ("first_data_row", items[0].row if items else None),
        ("records", len(items)),
    ])
    return items, meta


def read_equipment(path):
    if xlrd is None:
        raise RuntimeError("缺少依赖 xlrd，无法读取 .xls：pip install xlrd==2.0.2")
    book = xlrd.open_workbook(path)
    sheet = book.sheet_by_index(0)
    rows = [[sheet.cell_value(r, c) for c in range(sheet.ncols)]
            for r in range(sheet.nrows)]
    return parse_equipment(rows, sheet.name)


# ---------------------------------------------------------------- 读取：人员

def parse_personnel(rows, merged=(), sheet=""):
    """rows: 二维值列表；merged: [(r1,c1,r2,c2)] 0 基合并区。返回 (人员列表, 元信息)。"""
    hi, cols = _header_index(rows, PERSON_HEAD)
    items = []
    rules = OrderedDict()
    for i in range(hi + 1, len(rows)):
        row = rows[i]
        if not any(_txt(c) for c in row):
            continue
        # 等级说明区（表头右侧的书面规则）：A 列为等级词、相邻列是说明
        for c in range(len(row) - 1):
            lab, text = _txt(row[c]), _txt(row[c + 1])
            if lab.rstrip("：:") in GRADE_KEYS and text and lab not in [""]:
                rules.setdefault(lab.rstrip("：:"), text)

        rec = Person(row=i + 1)
        rec.seq = _num(row[cols["seq"]]) if "seq" in cols else None
        rec.trade = _txt(row[cols["trade"]]) if "trade" in cols else ""
        rec.name = _txt(row[cols["name"]]) if "name" in cols else ""
        rec.grade = _txt(row[cols["grade"]]) if "grade" in cols else ""
        rec.years = _num(row[cols["years"]]) if "years" in cols else None
        dept = _txt(row[cols["dept"]]) if "dept" in cols else ""
        if not dept and "dept" in cols:
            owner = _merged_owner(merged, i, cols["dept"])
            if owner:
                dept = _txt(rows[owner[0]][owner[1]])
                rec.dept_from_merge = bool(dept)
        rec.dept = dept
        if not rec.trade and not rec.name:
            continue                                    # 只有等级说明的行不算人员
        for fname, val in (("部门", rec.dept), ("工种", rec.trade),
                           ("技能等级", rec.grade), ("从业年限", rec.years)):
            if val in (None, ""):
                rec.missing.append(fname)
        items.append(rec)
    meta = OrderedDict([
        ("sheet", sheet), ("header_row", hi + 1),
        ("first_data_row", items[0].row if items else None),
        ("records", len(items)),
        ("grade_rules", rules),
    ])
    return items, meta


def read_personnel(path):
    if openpyxl is None:
        raise RuntimeError("缺少依赖 openpyxl：pip install openpyxl==3.1.5")
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb.worksheets[0]
    rows = [[ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
            for r in range(1, ws.max_row + 1)]
    merged = [(m.min_row - 1, m.min_col - 1, m.max_row - 1, m.max_col - 1)
              for m in ws.merged_cells.ranges]
    return parse_personnel(rows, merged, ws.title)


# ---------------------------------------------------------------- 匿名概况

def overview(equip, emeta, people, pmeta):
    qty_sum = sum(e.qty for e in equip if isinstance(e.qty, float))
    qty_missing = sum(1 for e in equip if e.qty is None)
    cat = Counter(_str_key(e.category) for e in equip)
    emis = Counter(m for e in equip for m in e.missing)
    pmis = Counter(m for p in people for m in p.missing)
    grade = Counter(p.grade for p in people if p.grade)
    trade = Counter(_str_key(p.trade) for p in people if p.trade)
    dept = Counter(_str_key(p.dept) for p in people if p.dept)

    out = OrderedDict()
    out["设备"] = OrderedDict([
        ("工作表", emeta["sheet"]),
        ("表头行", emeta["header_row"]),
        ("记录数", len(equip)),
        ("数量合计", int(qty_sum) if qty_sum == int(qty_sum) else qty_sum),
        ("数量为空记录", qty_missing),
        ("类别数", len(cat)),
        ("类别分布", OrderedDict(cat.most_common())),
        ("多编号未拆分的记录", sum(1 for e in equip if e.multi_code)),
        ("缺失字段统计", OrderedDict(emis.most_common())),
        ("来源行区间", "%s-%s" % (equip[0].row, equip[-1].row) if equip else "—"),
        ("校验", "数量合计 = %s；缺失数量记录 = %d（不按 0 计）" % (
            int(qty_sum) if qty_sum == int(qty_sum) else qty_sum, qty_missing)),
    ])
    out["人员"] = OrderedDict([
        ("工作表", pmeta["sheet"]),
        ("表头行", pmeta["header_row"]),
        ("记录数", len(people)),
        ("技能等级分布", OrderedDict((g, grade[g]) for g in GRADE_KEYS if grade[g])),
        ("工种分布", OrderedDict(trade.most_common())),
        ("部门分组数", len(dept)),
        ("部门取自合并单元格", sum(1 for p in people if p.dept_from_merge)),
        ("缺失字段统计", OrderedDict(pmis.most_common())),
        ("来源行区间", "%s-%s" % (people[0].row, people[-1].row) if people else "—"),
        ("校验", "等级合计 = %d = 记录数 %d" % (sum(grade.values()), len(people))
         if sum(grade.values()) == len(people) else "等级合计 %d != 记录数 %d"
         % (sum(grade.values()), len(people))),
    ])
    out["技能等级说明（原样记录，不作授权用）"] = OrderedDict(pmeta["grade_rules"])
    out["当前未提供的信息"] = list(NOT_PROVIDED)
    return out


def write_public_json(path, equip, people, ov):
    payload = OrderedDict([
        ("meta", OrderedDict([
            ("step", "决赛第 04 步"),
            ("kind", "资源对象导出（匿名）"),
            ("note", "不含人员姓名与设备编号；仅资源整理，不含授权、排班与产能结论"),
        ])),
        ("overview", ov),
        ("equipment", [e.as_public() for e in equip]),
        ("people", [p.as_public() for p in people]),
    ])
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return text


# ---------------------------------------------------------------- 合成回归

def selftest():
    """合成资料：表头、空行、空字段、多编号单元格、人员等级字段。无企业数据。"""
    erows = [
        ["主要加工设备清单（合成样例，虚构）"],
        ["序号", "设备名称", "设备编号", "品牌", "数量", "设备型号", "行程范围", "备注", "隶属车间"],
        ["1", "加工中心", "EQ-A、B", "品牌X", "2", "M-1", "500*400", "合成备注", "精工车间"],
        ["2", "锯床", "EQ-C", "品牌Y", "1", "GB-1", "", "", "钳工"],
        ["", "", "", "", "", "", "", "", ""],
        ["3", "车铣复合", "", "", "", "MT-1", "中心孔通46", "", "车铣车间"],
    ]
    equip, emeta = parse_equipment(erows, "合成设备")
    assert len(equip) == 3, "空行应被跳过，应为 3 条设备记录"
    assert equip[0].multi_code and equip[0].code == "EQ-A、B", "多编号应保留原文"
    assert equip[0].qty == 2.0
    assert "行程范围" in equip[1].missing and "备注" in equip[1].missing, "空字段应报告"
    assert {"设备编号", "数量", "备注"} <= set(equip[2].missing), "缺编号/数量应报告"
    assert sum(e.qty or 0 for e in equip) == 3.0

    prows = [
        ["从业年限与技术水平划分（合成样例，虚构）"],
        ["序号", "部门", "工种", "姓名", "从业年限", "技能水平定级"],
        ["1", "精工车间", "铣工", "甲乙", "10", "高级"],
        ["2", "", "铣工", "丙丁", "", "中级"],
        ["", "", "", "", "高级：", "合成说明：熟练操作本部门全部设备"],
        ["", "", "", "", "中级：", "合成说明：能操作本部门大部分设备"],
        ["", "", "", "", "初级：", "合成说明：需在带教下操作"],
        ["3", "质量部", "质检员", "戊己", "", "初级"],
    ]
    merged = [(2, 1, 3, 1)]   # B3:B4 合并（0 基）
    people, pmeta = parse_personnel(prows, merged, "合成人员")
    assert len(people) == 3, "只有等级说明的行不应计入人员"
    assert people[1].dept == "精工车间" and people[1].dept_from_merge, "合并单元格部门应继承并标注"
    assert "从业年限" in people[1].missing
    assert pmeta["grade_rules"]["高级"].startswith("合成说明"), "等级说明应原样记录"
    g = Counter(p.grade for p in people)
    assert (g["高级"], g["中级"], g["初级"]) == (1, 1, 1)

    ov = overview(equip, emeta, people, pmeta)
    assert ov["设备"]["记录数"] == 3 and ov["人员"]["记录数"] == 3
    blob = json.dumps([e.as_public() for e in equip] + [p.as_public() for p in people],
                      ensure_ascii=False)
    for banned in ("EQ-A", "甲乙", "丙丁", "戊己", "「设备编号」"):
        assert banned not in blob, "公开导出不得包含 %s" % banned
    return equip, people, ov


if __name__ == "__main__":
    e, p, o = selftest()
    print("合成回归通过：设备 %d 条、人员 %d 条" % (len(e), len(p)))
    for k, v in o.items():
        if isinstance(v, dict):
            print(k, ":", "；".join("%s=%s" % (a, b) for a, b in v.items() if not isinstance(b, dict)))
        elif isinstance(v, list):
            print(k, ":", "、".join(v))
