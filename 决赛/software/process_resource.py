# -*- coding: utf-8 -*-
"""决赛第 05 步｜工序与资源适配基础（只读，可复用）。

把技术工时样表里的“加工机台”称呼，与第 04 步整理出的设备类别、人员工种
建立**可追溯的候选关系**，并明确标注证据等级：

  表内直接信息  —— 样表单元格原文（机台称呼、工序内容、工时是否填写）
  名称候选匹配  —— 由本文件显式、可审阅的 MACHINE_MAP 表逐条给出，附匹配依据
  待企业确认    —— 一对多、只有工种/班组、通用缩写等，不能自行认定
  未匹配        —— 明确不属于加工设备（如检验、入库工位），也保留在结果里

边界
  * 候选项只记录“类别 + 台数合计”，不表示设备当前可用、具备精度/尺寸能力或已获工艺批准；
    台数合计不等于可用台数；
  * 公开对象不含图号、产品/客户字段、人员姓名、设备编号；源表行号仅供内部诊断；
  * 人员只按部门/工种聚合，不指派到工序；未建立工序—工种书面映射时明说；
  * 工时字段只统计“是否填写”，单位未确认则不换算、不用于排程或产能结论。

调用示例（下一步排程取数）
--------------------------------------------------------------
    from process_resource import read_routes, resolve_machines, personnel_pool
    routes, rmeta = read_routes("数据/技术工时统计-参考.xlsm")   # 自动找路线工作表
    claims = resolve_machines(routes, equipment=equip)           # 显式映射 → 候选
    pool = personnel_pool(people)                                # 只聚合，不指派
--------------------------------------------------------------
"""

from __future__ import annotations

import json
import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None

# ---------------------------------------------------------------- 证据等级

L_DIRECT = "表内直接信息"
L_CANDIDATE = "名称候选匹配"
L_CONFIRM = "待企业确认"
L_UNMATCHED = "未匹配"

# 表头标签（块内列序不固定：有的块是“首件调试（准备工时）”，有的只写“首件调试”）
H_MACHINE = "加工机台"
H_CONTENT = "加工工序内容"
H_PREP = "首件调试"
H_UNIT = "单件加工时间"
HEAD_SCAN_ROWS = 6

# 显式映射表：源表机台称呼 → 设备类别候选。
# 只允许在此表登记的名称产生候选；未登记的一律“待企业确认”，不做模糊匹配。
MACHINE_MAP = OrderedDict([
    ("龙门", OrderedDict([
        ("status", L_CANDIDATE),
        ("basis", "称呼与设备类别“龙门加工中心”同词根；样表未写明全称"),
        ("categories", ("龙门加工中心",)),
    ])),
    ("长桁机", OrderedDict([
        ("status", L_CANDIDATE),
        ("basis", "“长桁机”为长桁加工中心的车间简称（同词根“长桁”），书面简称未载明"),
        ("categories", ("长桁加工中心",)),
    ])),
    ("CNC", OrderedDict([
        ("status", L_CONFIRM),
        ("basis", "通用缩写，可能对应加工中心/四轴/五轴/重切等多类，一台对多类"),
        ("categories", ("加工中心", "四轴加工中心", "五轴加工中心", "重切加工中心")),
    ])),
    ("钳工", OrderedDict([
        ("status", L_CONFIRM),
        ("basis", "样表填的是工种/班组而非机台：钳工车间含台钻、攻丝机、普铣、锯床、平面磨床、"
                  "无心磨床、精孔珩磨机等多类设备，无书面说明指向具体类别，故不给候选"),
        ("categories", ()),
    ])),
    ("质量", OrderedDict([
        ("status", L_UNMATCHED),
        ("basis", "检验工位，不是加工设备类别"),
        ("categories", ()),
    ])),
    ("库房", OrderedDict([
        ("status", L_UNMATCHED),
        ("basis", "入库工位，不是加工设备类别"),
        ("categories", ()),
    ])),
])

# 单位提示：样表未写单位时明确标注
UNIT_UNCONFIRMED = "单位待确认（样表未标注分钟/小时）"


@dataclass
class RouteOp:
    idx: int                  # 匿名工序序号（1 起）
    machine: str              # 源表机台称呼原文（去首尾空白）
    content: str              # 工序内容原文
    prep: object = None
    unit: object = None
    block_col: str = ""       # 内部诊断用列字母
    missing: list = field(default_factory=list)

    @property
    def has_machine(self):
        return bool(self.machine)

    @property
    def timed(self):
        return _num(self.prep) is not None and _num(self.unit) is not None

    def as_public(self):
        return OrderedDict([
            ("idx", self.idx), ("machine", self.machine), ("op", self.content),
            ("prep", _num(self.prep)), ("unit", _num(self.unit)),
            ("prep_filled", _num(self.prep) is not None),
            ("unit_filled", _num(self.unit) is not None),
            ("missing", list(self.missing)),
        ])


@dataclass
class Route:
    anon_id: str              # R1、R2…
    source_row: int           # 内部诊断用
    ops: list
    blank_machine_blocks: int = 0

    @property
    def valid_ops(self):
        return [o for o in self.ops if o.has_machine]

    def as_public(self):
        return OrderedDict([
            ("route", self.anon_id),
            ("op_count", len(self.valid_ops)),
            ("timed_ops", sum(1 for o in self.valid_ops if o.timed)),
            ("blank_machine_blocks", self.blank_machine_blocks),
            ("ops", [o.as_public() for o in self.valid_ops]),
        ])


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


def _txt(v):
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v).strip()


# ---------------------------------------------------------------- 解析路线

def _header_blocks(row):
    """表头行 → [(机台列, 内容列, 准备列, 单件列)]（0 基）。块结构按标签相对位置识别。"""
    labels = [(i, re.sub(r"\s+", "", _txt(v))) for i, v in enumerate(row)]
    blocks = []
    for i, text in labels:
        if text != H_MACHINE:
            continue
        cols = {"m": i}
        j = i + 1
        while j < len(labels) and j <= i + 4:
            t = labels[j][1]
            if t.startswith(H_CONTENT) and "c" not in cols:
                cols["c"] = j
            elif t.startswith(H_PREP) and "p" not in cols:
                cols["p"] = j
            elif t.startswith(H_UNIT) and "u" not in cols:
                cols["u"] = j
            j += 1
        if "c" in cols and "p" in cols and "u" in cols:
            blocks.append((cols["m"], cols["c"], cols["p"], cols["u"]))
    return blocks


def find_route_sheet(wb):
    """按内容识别路线工作表：表头同时含 加工机台/加工工序内容/首件调试/单件加工时间。"""
    for ws in wb.worksheets:
        for r in range(1, min(HEAD_SCAN_ROWS, ws.max_row) + 1):
            if _header_blocks([ws.cell(r, c).value for c in range(1, ws.max_column + 1)]):
                return ws, r
    return None, None


def parse_routes(rows, header_row, blocks, sheet=""):
    """rows: 二维值（0 基，含表头）；header_row: 表头行下标（0 基）。"""
    routes = []
    for r in range(header_row + 1, len(rows)):
        row = rows[r]
        if not any(_txt(v) for v in row):
            continue
        ops, blank = [], 0
        for idx, (m, c, p, u) in enumerate(blocks, start=1):
            cells = (row[m] if m < len(row) else None,
                     row[c] if c < len(row) else None,
                     row[p] if p < len(row) else None,
                     row[u] if u < len(row) else None)
            if not any(_txt(v) for v in cells):
                continue
            machine, content, prep, unit = (_txt(x) for x in cells)
            if not machine:
                blank += 1
                missing = ["加工机台"]
                if not content:
                    missing.append("工序内容")
                op = RouteOp(idx=len(ops) + blank, machine="", content=content,
                             prep=prep or None, unit=unit or None,
                             block_col=_col_letter(m), missing=missing)
                ops.append(op)
                continue
            missing = []
            if not content:
                missing.append("工序内容")
            if _num(prep) is None:
                missing.append("首件调试（准备工时）")
            if _num(unit) is None:
                missing.append("单件加工时间")
            ops.append(RouteOp(idx=len(ops) + 1, machine=machine, content=content,
                               prep=prep or None, unit=unit or None,
                               block_col=_col_letter(m), missing=missing))
        if not ops:
            continue
        routes.append(Route(anon_id="R%d" % (len(routes) + 1), source_row=r + 1,
                            ops=ops, blank_machine_blocks=blank))
    return routes


def _col_letter(i):
    n, s = i + 1, ""
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def read_routes(path):
    if openpyxl is None:
        raise RuntimeError("缺少依赖 openpyxl：pip install openpyxl==3.1.5")
    wb = openpyxl.load_workbook(path, data_only=True)
    ws, hrow = find_route_sheet(wb)
    if ws is None:
        raise ValueError("工作簿中找不到含“加工机台/加工工序内容/首件调试/单件加工时间”的工作表")
    rows = [[ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
            for r in range(1, ws.max_row + 1)]
    blocks = _header_blocks(rows[hrow - 1])
    routes = parse_routes(rows, hrow - 1, blocks, ws.title)
    meta = OrderedDict([
        ("sheet", ws.title), ("header_row", hrow), ("block_count", len(blocks)),
        ("routes", len(routes)),
        ("ops_total", sum(len(x.ops) for x in routes)),
        ("ops_with_machine", sum(len(x.valid_ops) for x in routes)),
    ])
    return routes, meta


# ---------------------------------------------------------------- 显式映射 → 候选

def equipment_index(equip):
    """设备类别 → {records, qty_total}。只统计第 04 步资源对象，不含编号。"""
    idx = OrderedDict()
    for e in equip:
        key = re.sub(r"\s+", "", e.category or "")
        if not key:
            continue
        cell = idx.setdefault(key, {"records": 0, "qty_total": 0.0})
        cell["records"] += 1
        if isinstance(e.qty, float):
            cell["qty_total"] += e.qty
    return idx


def resolve_machines(routes, equip, mapping=None):
    """机台称呼 → 候选类别。mapping 缺省用 MACHINE_MAP；未登记称呼一律待确认。"""
    mapping = mapping if mapping is not None else MACHINE_MAP
    idx = equipment_index(equip)
    occ = Counter()
    router = {}
    for rt in routes:
        for op in rt.valid_ops:
            occ[op.machine] += 1
            router.setdefault(op.machine, set()).add(rt.anon_id)

    claims = []
    for name, cnt in occ.most_common():
        entry = mapping.get(name)
        if entry is None:
            claims.append(OrderedDict([
                ("machine", name), ("status", L_CONFIRM),
                ("basis", "未登记在显式映射表中，不做模糊匹配"),
                ("op_count", cnt), ("routes", sorted(router[name])),
                ("candidates", []),
            ]))
            continue
        cands = []
        for cat in entry["categories"]:
            cell = idx.get(cat)
            cands.append(OrderedDict([
                ("category", cat),
                ("device_records", None if cell is None else cell["records"]),
                ("qty_total", None if cell is None else int(cell["qty_total"])),
                ("in_equipment_list", cell is not None),
            ]))
        claims.append(OrderedDict([
            ("machine", name), ("status", entry["status"]), ("basis", entry["basis"]),
            ("op_count", cnt), ("routes", sorted(router[name])), ("candidates", cands),
        ]))

    # 未出现在路线里的映射项也要出现，避免“登记了却看不见”
    for name, entry in mapping.items():
        if name in occ:
            continue
        claims.append(OrderedDict([
            ("machine", name), ("status", entry["status"]),
            ("basis", entry["basis"] + "（样表路线中未出现，仅登记）"),
            ("op_count", 0), ("routes", []),
            ("candidates", [OrderedDict([
                ("category", cat),
                ("device_records", None if cat not in idx else idx[cat]["records"]),
                ("qty_total", None if cat not in idx else int(idx[cat]["qty_total"])),
                ("in_equipment_list", cat in idx),
            ]) for cat in entry["categories"]]),
        ]))
    return claims


# ---------------------------------------------------------------- 人员池（只聚合）

def personnel_pool(people):
    """按部门/工种聚合人数与等级分布；不做工序指派。"""
    by_dept = OrderedDict()
    by_trade = OrderedDict()
    for p in people:
        d = re.sub(r"\s+", "", p.dept or "（部门空缺）")
        t = re.sub(r"\s+", "", p.trade or "（工种空缺）")
        by_dept.setdefault(d, Counter())[p.grade or "（等级空缺）"] += 1
        by_trade.setdefault(t, Counter())[p.grade or "（等级空缺）"] += 1

    def pack(d):
        return OrderedDict((k, OrderedDict(v.most_common())) for k, v in d.items())

    return OrderedDict([
        ("记录数", len(people)),
        ("按部门", pack(by_dept)),
        ("按工种", pack(by_trade)),
        ("工序适配", "尚未建立工序—工种书面映射，未把任何人员或等级指派到工序"),
    ])


# ---------------------------------------------------------------- 概况

def summary(routes, rmeta, claims, pool):
    ops = [o for rt in routes for o in rt.valid_ops]
    blocks = sum(len(rt.ops) for rt in routes)
    blank = sum(rt.blank_machine_blocks for rt in routes)
    st = Counter(c["status"] for c in claims)
    unit_words = 0
    return OrderedDict([
        ("工作表", rmeta["sheet"]), ("表头行", rmeta["header_row"]),
        ("路线块列数", rmeta["block_count"]),
        ("路线数", len(routes)),
        ("工序块总数（含空机台块）", blocks),
        ("有效工序数（机台非空）", len(ops)),
        ("空机台块（保留缺失标记）", blank),
        ("机台称呼数", len({o.machine for o in ops})),
        ("机台称呼分布", OrderedDict(Counter(o.machine for o in ops).most_common())),
        ("工时双填工序", sum(1 for o in ops if o.timed)),
        ("工时缺项工序", sum(1 for o in ops if not o.timed)),
        ("工时单位", UNIT_UNCONFIRMED),
        ("候选状态统计", OrderedDict((s, st[s]) for s in (L_CANDIDATE, L_CONFIRM, L_UNMATCHED) if st[s])),
        ("人员池", OrderedDict([
            ("记录数", pool["记录数"]),
            ("部门数", len(pool["按部门"])),
            ("工种数", len(pool["按工种"])),
            ("工序适配", pool["工序适配"]),
        ])),
    ])


def to_json(routes, rmeta, claims, pool, summary_obj):
    return OrderedDict([
        ("meta", OrderedDict([
            ("step", "决赛第 05 步"),
            ("kind", "工序—资源候选关系（匿名）"),
            ("note", "匿名口径：仅保留工序内容、机台称呼、工时填写状态与资源聚合；"
                     "人员只到部门/工种/等级，不含任何人员标识、设备标识、零件标识或业务方标识；"
                     "候选关系不是加工授权；工时单位待确认，未换算"),
        ])),
        ("summary", summary_obj),
        ("machines", claims),
        ("routes", [r.as_public() for r in routes]),
        ("personnel_pool", pool),
    ])


def write_json(path, payload):
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return text


# ---------------------------------------------------------------- 合成回归

def selftest():
    """完全虚构：验证显式映射可复现、未匹配不丢失、候选无编号、人员不指派、缺工时≠0。"""
    rows = [
        ["序号", "图号", "名称", "加工机台", "加工工序内容", "首件调试（准备工时）", "单件加工时间",
         "加工机台", "加工工序内容", "首件调试", "单件加工时间"],
        ["1", "SYN-001", "合成件一", "合成甲机", "开粗", 60, 30,
         "合成未知称呼", "精铣", None, None],
        ["2", "SYN-002", "合成件二", "", "落料", " ", None,
         "合成乙机", "钻孔", 40, 10],
    ]
    blocks = _header_blocks(rows[0])
    routes = parse_routes(rows, 0, blocks, "合成路线")
    assert len(routes) == 2, "应有 2 条路线"
    assert len(routes[0].valid_ops) == 2 and routes[0].blank_machine_blocks == 0
    assert routes[1].blank_machine_blocks == 1, "空机台块应保留标记"
    assert len(routes[1].valid_ops) == 1
    assert [o.idx for o in routes[0].valid_ops] == [1, 2]

    class Eq:            # 合成设备对象：只有类别与数量，没有编号字段
        def __init__(self, category, qty):
            self.category, self.qty = category, qty

    equip = [Eq("合成甲类别", 2.0), Eq("合成甲类别", 1.0), Eq("合成乙类别", 1.0)]
    mapping = OrderedDict([
        ("合成甲机", OrderedDict([("status", L_CANDIDATE), ("basis", "合成同词根"),
                                 ("categories", ("合成甲类别",))])),
        ("合成乙机", OrderedDict([("status", L_CONFIRM), ("basis", "合成一对多"),
                                 ("categories", ("合成甲类别", "合成乙类别"))])),
    ])
    claims = resolve_machines(routes, equip, mapping)
    names = [c["machine"] for c in claims]
    assert "合成甲机" in names and "合成未知称呼" in names, "未匹配称呼不得丢失"
    unknown = [c for c in claims if c["machine"] == "合成未知称呼"][0]
    assert unknown["status"] == L_CONFIRM and unknown["candidates"] == []
    a = [c for c in claims if c["machine"] == "合成甲机"][0]
    assert a["candidates"][0]["category"] == "合成甲类别"
    assert a["candidates"][0]["device_records"] == 2 and a["candidates"][0]["qty_total"] == 3

    class P:
        def __init__(self, dept, trade, grade):
            self.dept, self.trade, self.grade = dept, trade, grade

    pool = personnel_pool([P("合成部门", "合成工种", "高级"), P("合成部门", "合成工种", "中级")])
    assert pool["按部门"]["合成部门"] == {"高级": 1, "中级": 1}
    assert "尚未建立" in pool["工序适配"]

    # 缺工时不得当作 0：缺项工序 prep/unit 为 None，且计入“工时缺项”
    miss = [o for o in routes[0].valid_ops if not o.timed][0]
    assert miss.prep is None and miss.unit is None
    ov = summary(routes, {"sheet": "合成路线", "header_row": 1, "block_count": len(blocks)},
                 claims, pool)
    assert ov["工时缺项工序"] == 1 and ov["工时双填工序"] == 2
    assert ov["空机台块（保留缺失标记）"] == 1

    blob = json.dumps(to_json(routes, {"sheet": "合成路线", "header_row": 1,
                                       "block_count": len(blocks)}, claims, pool, ov),
                      ensure_ascii=False)
    for banned in ("SYN-001", "SYN-002", "合成件一", "合成件二"):
        assert banned not in blob, "公开 JSON 不得含 %s" % banned
    return routes, claims, pool, ov


if __name__ == "__main__":
    rt, cl, pl, ov = selftest()
    print("合成回归通过：路线 %d 条、机台称呼 %d 个" % (len(rt), len(cl)))
    print(json.dumps(ov, ensure_ascii=False, indent=1))
