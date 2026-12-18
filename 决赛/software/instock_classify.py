#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""在制明细筛选与核对工具（决赛第 02a 步）。

只读打开企业《生产在制总表》，识别生产明细行，给出
“待跟产 / 已结束 / 待复核”三类判定与原因，并输出匿名汇总。

设计约束
--------
* 只读取分类所需字段，不调用任何外部服务，不写回企业工作簿。
* 终端默认只输出汇总；按类别查看时只给“Excel 行号 / 未完成数量 / 交付状态 / 原因”，
  不打印生产编号、图号、客户与人员信息。
* 三类数量之和恒等于识别出的明细总数（工具内部断言）。
* 不臆造业务定义：状态含义一律来自企业表的实际取值，口径写进 RULES 常量。

用法
----
    .\\.venv\\Scripts\\python.exe .\\决赛\\software\\instock_classify.py
    .\\.venv\\Scripts\\python.exe .\\决赛\\software\\instock_classify.py --show review --limit 20
    .\\.venv\\Scripts\\python.exe .\\决赛\\software\\instock_classify.py --file 数据\\生产在制总表参考.xlsx --sheet 生产总表
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

try:
    import openpyxl
except ImportError:  # pragma: no cover - 环境缺依赖时给出可执行提示
    sys.stderr.write(
        "缺少依赖 openpyxl。安装命令：\n"
        "  .\\.venv\\Scripts\\python.exe -m pip install openpyxl==3.1.5\n"
    )
    raise SystemExit(2)

# ---------------------------------------------------------------- 口径常量

# 明细行生产编号：段-段-序号，例如 YM25-093-4（企业样表实际写法）
DETAIL_ID_RE = re.compile(r"^[A-Za-z]{1,6}\d{2}-\d{3}-\d{1,4}$")
# 订单层生产编号：段-段，例如 YM25-093（只到订单，不带零件序号）
ORDER_ID_RE = re.compile(r"^[A-Za-z]{1,6}\d{2}-\d{3}$")
# 汇总行文字标记
SUMMARY_LABELS = ("合计", "小计", "总计", "汇总")

# 企业样表实际出现的四种交付状态。前三种为终结状态（不再产出）
TERMINAL_STATUSES = ("已交付", "已退料", "已取消")
KNOWN_STATUSES = TERMINAL_STATUSES

PENDING, FINISHED, REVIEW = "待跟产", "已结束", "待复核"

# 待复核原因的稳定编码，便于统计与回归
R_FORMULA_NO_CACHE = "公式无缓存值"
R_TOTAL_MISSING = "订单总数缺失"
R_TOTAL_NOT_NUM = "订单总数非数值"
R_REMAIN_MISSING = "未完成数量缺失"
R_REMAIN_NOT_NUM = "未完成数量非数值"
R_REMAIN_NEG = "未完成数量为负"
R_REMAIN_OVER_TOTAL = "未完成数量超过订单总数"
R_TERMINAL_WITH_REMAIN = "终结状态仍有余量"
R_DELIVERED_NO_DATE = "已交付缺实际交付日期"
R_EMPTY_STATUS_ZERO = "状态空且余量为 0"
R_EMPTY_STATUS_INCOMPLETE = "状态空但字段不全"
R_UNKNOWN_STATUS = "未知交付状态"
R_DUP_ID = "重复生产编号"
R_ORDER_CONFLICT = "订单层编号带明细字段"

RULES = OrderedDict([
    ("明细识别", "按每行“生产编号”列（不是固定 A 列）判定：匹配“段-段-序号”（如 <字母><年份>-<流水>-<序号>）"
                 "即为明细；只匹配“段-段”为订单层记录；该列为空但只有数量列有值判数量汇总行；"
                 "为空且仅剩 0 值/客户编号判残留行。表头按字段标签定位，不按空行或非空格数推断。"),
    ("待跟产", "余量 > 0 且状态相容：交付状态为空时，须生产编号唯一、图号齐全、订单总数有效、"
               "无实际交付日期，才判“状态空，按余量暂判”（待企业确认）。此结论只表示仍有余量，不代表具备开工条件。"),
    ("已结束", "终结状态（已交付/已退料/已取消）且余量为 0；已交付还要求有实际交付日期。"),
    ("待复核", "状态与数量矛盾（终结状态仍有余量、已交付缺日期）、余量为负或超总数、"
               "数量缺失/非数值、公式无缓存值、重复生产编号、订单层编号却带图号或正余量、未知或空状态且证据不足。"),
    ("公式", "订单总数/未完成数量/交付状态/实际交付日期为公式且取不到缓存值时，不当作空值或 0，"
             "该行进待复核并标明是哪个字段；普通空值仍按上述规则处理。"),
])

COL_ALIASES = OrderedDict([
    ("pid", ("生产编号",)),
    ("order_no", ("订单编号",)),
    ("drawing", ("零件图号", "图号")),
    ("part_name", ("零件名称",)),
    ("total_qty", ("订单总数", "数量")),
    ("remain_qty", ("未完成数量", "未完成数")),
    ("status", ("交付状态",)),
    ("actual_date", ("实际交付日期",)),
    ("due_date", ("要求交期",)),
])

HEADER_SCAN_ROWS = 8      # 表头最多占前 8 行
HEADER_SCAN_COLS = 60     # 表头最多扫到第 60 列


class InputError(Exception):
    """输入文件、工作表或必需列不可用。"""


# ---------------------------------------------------------------- 数据结构

@dataclass
class Detail:
    row: int
    pid: str | None
    drawing: str | None
    total_qty: object
    remain_qty: object
    status: str | None
    actual_date: object
    verdict: str = ""
    reason: str = ""
    missing: list = field(default_factory=list)
    dup_group: int = 0

    def as_row(self):
        """本地核对用的最小字段集（不含编号/图号）。"""
        return {
            "row": self.row,
            "remain": self.remain_qty,
            "status": self.status,
            "verdict": self.verdict,
            "reason": self.reason,
        }


@dataclass
class OtherRow:
    row: int
    kind: str          # 订单层 / 汇总行 / 残留行 / 无法识别
    reason: str


@dataclass
class Report:
    file: str
    sheet: str
    header_rows: tuple
    columns: dict
    details: list
    others: list
    notes: list = field(default_factory=list)

    # ---- 汇总
    @property
    def counts(self):
        c = Counter(d.verdict for d in self.details)
        return {PENDING: c.get(PENDING, 0), FINISHED: c.get(FINISHED, 0), REVIEW: c.get(REVIEW, 0)}

    def summary(self):
        c = self.counts
        total = len(self.details)
        assert sum(c.values()) == total, "三类数量之和必须等于明细总数"
        pos = [d for d in self.details if _is_pos(d.remain_qty)]
        return OrderedDict([
            ("工作表", self.sheet),
            ("表头行", "%d-%d" % (self.header_rows[0], self.header_rows[-1])),
            ("识别明细总数", total),
            ("待跟产", c[PENDING]),
            ("已结束", c[FINISHED]),
            ("待复核", c[REVIEW]),
            ("无法识别行数", sum(1 for o in self.others if o.kind == "无法识别")),
            ("非明细行数", sum(1 for o in self.others if o.kind != "无法识别")),
            ("非空数据行合计", total + len(self.others)),
            ("正剩余量明细数", len(pos)),
            ("其中已交付", sum(1 for d in pos if d.status == "已交付")),
            ("其中状态空", sum(1 for d in pos if not d.status)),
            ("负余量条数", sum(1 for d in self.details if _is_num(d.remain_qty) and d.remain_qty < 0)),
            ("重复编号组数", len({d.dup_group for d in self.details if d.dup_group})),
            ("待复核原因分布", _reason_dist(self.details)),
        ])


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_pos(v):
    return _is_num(v) and v > 0


def _reason_dist(details):
    c = Counter(d.reason for d in details if d.verdict == REVIEW)
    return OrderedDict(c.most_common())


def _as_text(v):
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        return s or None
    return str(v)


# ---------------------------------------------------------------- 读取

def _label_key(text):
    """表头单元格文字 → 字段键；不是已知字段标签返回 None。"""
    if not text:
        return None
    for key, aliases in COL_ALIASES.items():
        if text in aliases:
            return key
    return None


def _header_hits(ws, r):
    """一行里命中的字段标签：{字段键: 列号}。"""
    hits = {}
    for c in range(1, min(HEADER_SCAN_COLS, ws.max_column) + 1):
        key = _label_key(_as_text(ws.cell(r, c).value))
        if key and key not in hits:
            hits[key] = c
    return hits


def locate_header(ws, sheet_name):
    """按“字段标签”定位表头块：返回 (header_rows, columns, data_start)。

    只问“这个单元格是不是已知字段标签”，不依赖某列是否为空、也不数非空格数：
    数据行装的是编号/图号/数值/状态文字，不会命中标签，所以整表右移一列也不会
    把数据行算进表头。表头块取首个到最后一个命中行的连续区间。
    """
    row_hits = {}
    for r in range(1, min(HEADER_SCAN_ROWS, ws.max_row) + 1):
        hits = _header_hits(ws, r)
        if hits:
            row_hits[r] = hits
    if not row_hits:
        raise InputError("工作表“%s”前 %d 行找不到任何已知字段标签（生产编号/订单总数/未完成数量/交付状态等），"
                         "无法定位表头。" % (sheet_name, HEADER_SCAN_ROWS))

    rows = sorted(row_hits)
    header_rows = list(range(rows[0], rows[-1] + 1))
    columns = {}
    for r in header_rows:
        for key, c in _header_hits(ws, r).items():
            columns.setdefault(key, c)

    missing = [k for k in ("pid", "total_qty", "remain_qty", "status") if k not in columns]
    if missing:
        raise InputError("表头（第 %d-%d 行）里找不到必需列：%s；已识别列：%s"
                         % (header_rows[0], header_rows[-1], "、".join(missing),
                            "、".join("%s@%s" % (k, openpyxl.utils.get_column_letter(c))
                                     for k, c in sorted(columns.items()))))
    return tuple(header_rows), columns, header_rows[-1] + 1


def load_report(path, sheet=None):
    if not os.path.exists(path):
        raise InputError("文件不存在：%s" % path)
    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
        wbf = openpyxl.load_workbook(path, data_only=False, read_only=False)
    except Exception as exc:
        raise InputError("文件无法读取（%s）：%s" % (type(exc).__name__, exc))

    sheet = sheet or "生产总表"
    if sheet not in wb.sheetnames:
        raise InputError("工作表“%s”不存在；现有工作表：%s" % (sheet, "、".join(wb.sheetnames)))
    ws, wsf = wb[sheet], wbf[sheet]

    header_rows, columns, data_start = locate_header(ws, sheet)

    notes = []
    details, others = [], []
    for r in range(data_start, ws.max_row + 1):
        rec = _classify_row(r, ws, wsf, columns)
        if rec is None:
            continue
        if isinstance(rec, Detail):
            details.append(rec)
        else:
            others.append(rec)

    if not details:
        raise InputError("工作表“%s”没有识别到任何生产明细行（数据起始行 %d）。" % (sheet, data_start))

    # 重复生产编号：同号多行，全部保留并标记同组
    groups = {}
    for d in details:
        if d.pid:
            groups.setdefault(d.pid, []).append(d)
    gid = 0
    for pid, rows in groups.items():
        if len(rows) > 1:
            gid += 1
            for d in rows:
                d.dup_group = gid

    # 重复组统一改判待复核，原因保留原判定说明
    for d in details:
        if d.dup_group:
            base = d.reason or "其余字段相容"
            d.reason = "%s（%s；同号 %d 行）" % (R_DUP_ID, base, len(groups[d.pid]))
            d.verdict = REVIEW

    report = Report(file=path, sheet=sheet, header_rows=header_rows,
                    columns=columns, details=details, others=others, notes=notes)
    report.summary()  # 触发断言：三类之和 == 明细总数
    return report


def _cell(ws, wsf, r, columns, key):
    """按字段键取单元格：返回 (值, 是否公式但无缓存值)。列不存在返回 (None, False)。"""
    if key not in columns:
        return None, False
    c = columns[key]
    v = ws.cell(r, c).value
    f = wsf.cell(r, c).value
    miss = isinstance(f, str) and f.startswith("=") and v is None
    return v, miss


def _raw_cell(ws, wsf, r, c):
    """按列号取单元格：返回 (值, 是否公式无缓存)。"""
    v = ws.cell(r, c).value
    f = wsf.cell(r, c).value
    is_formula = isinstance(f, str) and f.startswith("=")
    return v, (is_formula and v is None)


def _classify_row(r, ws, wsf, columns):
    """把一行分成 Detail / OtherRow；整行为空返回 None。

    行归属只看“生产编号列”（columns["pid"]），不看 A 列，列右移后仍按映射读。
    """
    pid_c = columns["pid"]
    cells = [ws.cell(r, c).value for c in range(1, min(ws.max_column, 60) + 1)]
    if not any(v not in (None, "") for v in cells):
        return None

    pid = _as_text(ws.cell(r, pid_c).value)
    drawing, _f_draw = _cell(ws, wsf, r, columns, "drawing")
    drawing = _as_text(drawing)
    total, f_total = _cell(ws, wsf, r, columns, "total_qty")
    remain, f_remain = _cell(ws, wsf, r, columns, "remain_qty")
    status_v, f_status = _cell(ws, wsf, r, columns, "status")
    date_v, f_date = _cell(ws, wsf, r, columns, "actual_date")
    order_no = _as_text(ws.cell(r, columns["order_no"]).value) if "order_no" in columns else None
    status = _as_text(status_v)

    # 1) 数量汇总行：编号/图号/订单/状态全空，只有两个数量列有值
    if (not pid and not drawing and not order_no and not status
            and _is_num(total) and (remain in (None, "") or _is_num(remain))):
        return OtherRow(r, "汇总行",
                        "无生产编号/图号/订单/状态，仅数量列有值（订单总数 %s、未完成数量 %s），"
                        "判为数量汇总行，不计入明细" % (total, remain))

    # 2) 文字汇总标记（“小计/合计/总计/汇总”填进了编号列）
    if pid and any(lbl in pid for lbl in SUMMARY_LABELS):
        return OtherRow(r, "汇总行", "生产编号列填的是汇总标记“%s”，不是生产编号" % pid[:8])

    # 3) 明细行
    if pid and DETAIL_ID_RE.match(pid):
        d = Detail(
            row=r,
            pid=pid,
            drawing=drawing,
            total_qty=total,
            remain_qty=remain,
            status=status,
            actual_date=date_v,
        )
        d.missing = [name for name, val in (("图号", d.drawing), ("订单总数", total)) if val in (None, "")]
        misses = [name for name, flag in (("订单总数", f_total), ("未完成数量", f_remain),
                                          ("交付状态", f_status), ("实际交付日期", f_date)) if flag]
        _judge(d, formula_missing=misses)
        return d

    # 4) 订单层编号：若同时带明细图号或正余量，说明编号层级与本行内容矛盾，转待复核
    if pid and ORDER_ID_RE.match(pid):
        conflict = []
        if drawing:
            conflict.append("图号")
        if _is_pos(remain):
            conflict.append("正余量 %s" % remain)
        if conflict:
            d = Detail(row=r, pid=pid, drawing=drawing, total_qty=total, remain_qty=remain,
                       status=status, actual_date=date_v)
            d.verdict = REVIEW
            d.reason = "%s（带%s，编号只到订单层）" % (R_ORDER_CONFLICT, "、".join(conflict))
            return d
        return OtherRow(r, "订单层", "生产编号只到订单层（无零件序号），不参与明细统计")

    # 5) 编号列为空
    if not pid:
        filled = [c for c in range(1, min(ws.max_column, 60) + 1) if ws.cell(r, c).value not in (None, "")]
        has_substance = (bool(drawing) or _is_num(total)
                         or (_is_num(remain) and remain != 0) or bool(status))
        cols = "、".join(openpyxl.utils.get_column_letter(c) for c in filled[:6])
        if has_substance:
            return OtherRow(r, "无法识别",
                            "生产编号列为空，但存在图号/数量/状态类内容（%d 个单元格，列：%s），"
                            "保留行号，疑似缺编号明细，需人工确认归属" % (len(filled), cols))
        return OtherRow(r, "残留行",
                        "生产编号列为空，其余只有 0 值或客户编号残留（%d 个单元格，列：%s），不构成明细"
                        % (len(filled), cols))

    return OtherRow(r, "无法识别", "生产编号列的值不符合“段-段-序号”写法：%s" % _mask(pid))


def _mask(text, keep=2):
    """无法识别行只给形态描述，避免把企业编号写进终端。"""
    if not text:
        return ""
    s = str(text)
    return s[:keep] + "…（%d 字符）" % len(s)


def _judge(d, formula_missing):
    """单条明细的判定规则（顺序即优先级）。"""
    if formula_missing:
        d.verdict = REVIEW
        d.reason = "%s：%s" % (R_FORMULA_NO_CACHE, "、".join(formula_missing))
        return
    if d.total_qty in (None, "") :
        d.verdict, d.reason = REVIEW, R_TOTAL_MISSING
        return
    if not _is_num(d.total_qty):
        d.verdict, d.reason = REVIEW, R_TOTAL_NOT_NUM
        return

    if d.remain_qty in (None, ""):
        d.verdict, d.reason = REVIEW, R_REMAIN_MISSING
        return
    if not _is_num(d.remain_qty):
        d.verdict, d.reason = REVIEW, R_REMAIN_NOT_NUM
        return
    if d.remain_qty < 0:
        d.verdict, d.reason = REVIEW, R_REMAIN_NEG
        return
    if d.remain_qty > d.total_qty:
        d.verdict, d.reason = REVIEW, R_REMAIN_OVER_TOTAL
        return

    status = d.status
    if d.remain_qty == 0:
        if status in TERMINAL_STATUSES:
            if status == "已交付" and d.actual_date in (None, ""):
                d.verdict, d.reason = REVIEW, R_DELIVERED_NO_DATE
            else:
                d.verdict, d.reason = FINISHED, "终结状态且余量为 0"
        elif not status:
            d.verdict, d.reason = REVIEW, R_EMPTY_STATUS_ZERO
        else:
            d.verdict, d.reason = REVIEW, "%s：%s" % (R_UNKNOWN_STATUS, _mask(status, 4))
        return

    # 余量 > 0
    if status in TERMINAL_STATUSES:
        d.verdict, d.reason = REVIEW, R_TERMINAL_WITH_REMAIN
    elif not status:
        if d.drawing and _is_num(d.total_qty) and d.actual_date in (None, ""):
            d.verdict, d.reason = PENDING, "状态空，按余量暂判"
        else:
            d.verdict, d.reason = REVIEW, R_EMPTY_STATUS_INCOMPLETE
    else:
        d.verdict, d.reason = REVIEW, "%s：%s" % (R_UNKNOWN_STATUS, _mask(status, 4))


# ---------------------------------------------------------------- 独立复算（不经过分类）

def raw_counts(path, sheet="生产总表"):
    """分类前按原始明细独立统计：正余量 / 其中已交付 / 其中状态空 / 负余量。"""
    wb = openpyxl.load_workbook(path, data_only=True)
    if sheet not in wb.sheetnames:
        raise InputError("工作表“%s”不存在。" % sheet)
    ws = wb[sheet]
    header_rows, columns, data_start = locate_header(ws, sheet)
    pos = delivered = blank = neg = missing = 0
    for r in range(data_start, ws.max_row + 1):
        pid = _as_text(ws.cell(r, columns["pid"]).value)
        if not pid or not DETAIL_ID_RE.match(pid):
            continue
        rem = ws.cell(r, columns["remain_qty"]).value
        st = _as_text(ws.cell(r, columns["status"]).value)
        if _is_pos(rem):
            pos += 1
            if st == "已交付":
                delivered += 1
            if not st:
                blank += 1
        elif _is_num(rem) and rem < 0:
            neg += 1
        elif rem in (None, ""):
            missing += 1
    return OrderedDict([("正余量", pos), ("其中已交付", delivered), ("其中状态空", blank),
                        ("负余量", neg), ("余量缺失", missing)])


# ---------------------------------------------------------------- 输出

def print_summary(rep: Report):
    print("=" * 68)
    print("在制明细筛选 · 匿名汇总")
    print("=" * 68)
    print("数据文件：%s" % os.path.basename(rep.file))
    for k, v in rep.summary().items():
        if isinstance(v, dict):
            print("%-16s" % k)
            for rk, rv in v.items():
                print("    %-28s %d" % (rk, rv))
        else:
            print("%-16s %s" % (k, v))
    print("-" * 68)
    print("校验：待跟产 + 已结束 + 待复核 = %d = 识别明细总数  [OK]"
          % sum(rep.counts.values()))
    print("说明：默认只输出匿名汇总；加 --show 查看某类的行号、余量、状态与原因。")


def print_class(rep: Report, verdict, limit):
    rows = [d for d in rep.details if d.verdict == verdict]
    print("类别：%s（%d 条%s）" % (verdict, len(rows), "，仅显示前 %d 条" % limit if limit else ""))
    print("%7s %10s %-8s %s" % ("行号", "未完成", "交付状态", "判定原因"))
    for d in rows[:limit] if limit else rows:
        print("%7d %10s %-8s %s" % (d.row,
                                    "" if d.remain_qty is None else d.remain_qty,
                                    d.status or "（空）",
                                    d.reason))


def print_other(rep: Report, kind, limit):
    rows = [o for o in rep.others if (kind == "any" or o.kind == kind)]
    print("非明细行：%s（%d 条%s）" % (kind, len(rows), "，仅显示前 %d 条" % limit if limit else ""))
    print("%7s %-8s %s" % ("行号", "类型", "依据"))
    for o in rows[:limit] if limit else rows:
        print("%7d %-8s %s" % (o.row, o.kind, o.reason))


def main(argv=None):
    # 管道/重定向时控制台可能是 GBK：遇到个别字符也不让 print 抛异常
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass

    ap = argparse.ArgumentParser(description="在制明细筛选与核对（只读，默认匿名汇总）")
    ap.add_argument("--file", default=os.path.join("数据", "生产在制总表参考.xlsx"),
                    help="企业工作簿路径，默认 数据\\生产在制总表参考.xlsx")
    ap.add_argument("--sheet", default="生产总表", help="工作表名，默认 生产总表")
    ap.add_argument("--show", choices=["pending", "finished", "review", "other", "unrecognized"],
                    help="本地查看某一类的行号与原因（不含编号/图号）")
    ap.add_argument("--kind", default="any", help="配合 --show other：订单层/汇总行/残留行/无法识别/any")
    ap.add_argument("--limit", type=int, default=0, help="配合 --show 限制输出条数，0 表示全部")
    ap.add_argument("--summary-json", help="把匿名汇总写入指定 JSON 文件（不含任何原始行）")
    ap.add_argument("--raw", action="store_true", help="分类前独立复算原始统计")
    args = ap.parse_args(argv)

    try:
        rep = load_report(args.file, args.sheet)
    except InputError as exc:
        sys.stderr.write("错误：%s\n" % exc)
        return 2

    if args.raw:
        rc = raw_counts(args.file, args.sheet)
        print("独立复算（不经分类）")
        for k, v in rc.items():
            print("  %-10s %d" % (k, v))
        print()

    if args.show == "pending":
        print_class(rep, PENDING, args.limit)
    elif args.show == "finished":
        print_class(rep, FINISHED, args.limit)
    elif args.show == "review":
        print_class(rep, REVIEW, args.limit)
    elif args.show == "unrecognized":
        print_other(rep, "无法识别", args.limit)
    elif args.show == "other":
        print_other(rep, args.kind, args.limit)
    else:
        print_summary(rep)

    if args.summary_json:
        target = os.path.abspath(args.summary_json)
        source = os.path.abspath(rep.file)
        if os.path.normcase(os.path.realpath(target)) == os.path.normcase(os.path.realpath(source)):
            sys.stderr.write("错误：--summary-json 指向输入工作簿本身（%s），拒绝写入。\n" % target)
            return 2
        if os.path.exists(target):
            sys.stderr.write("错误：输出文件已存在（%s），本工具只新建、不覆盖。请换一个不存在的路径。\n"
                             % target)
            return 2
        payload = OrderedDict([
            ("file", os.path.basename(rep.file)),
            ("sheet", rep.sheet),
            ("summary", rep.summary()),
            ("rules", RULES),
        ])
        try:
            with open(target, "x", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=1, default=str)
        except FileExistsError:
            sys.stderr.write("错误：输出文件在写入前被占用（%s），未写入。\n" % target)
            return 2
        print("\n匿名汇总已写入：%s" % args.summary_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
