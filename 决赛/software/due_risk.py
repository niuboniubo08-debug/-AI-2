# -*- coding: utf-8 -*-
"""决赛第 02b 步｜交期解析与风险识别（只读，命令行）。

只做一件事：在 02a 已判定的“待跟产”行上，把“要求交期”（样表 AE）与
“已报计划交付日期”（样表 N）各自解析成日期，算两者的自然日差，给出
逐行结果与匿名汇总。

边界：
  * 不改变 02a 的分类规则，待复核 35 条单列，不进入本次日期统计；
  * 历史样表只做两列日期对比，不按今天推算实际逾期，也不用冲突条数推断产能缺口；
  * 企业工作簿仅本机只读打开，不写回、不另存。

运行（项目根目录）：
  .\\.venv\\Scripts\\python.exe .\\决赛\\software\\due_risk.py
  .\\.venv\\Scripts\\python.exe .\\决赛\\software\\due_risk.py --selftest
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

try:
    import openpyxl
    from openpyxl.utils.datetime import from_excel, to_excel
except ImportError:  # pragma: no cover - 环境缺依赖时给出可执行提示
    sys.stderr.write(
        "缺少依赖 openpyxl。安装命令：\n"
        "  .\\.venv\\Scripts\\python.exe -m pip install openpyxl==3.1.5\n"
    )
    raise SystemExit(2)

# 02a 模块与本文件同目录：用 python .\决赛\software\due_risk.py 运行时脚本目录在 sys.path 首位
from instock_classify import InputError, PENDING, REVIEW, load_report

# ---------------------------------------------------------------- 口径常量

# 两种结论：计划日期相对要求日期
LATE, SAME, EARLY = "晚于", "同日", "提前"
ONLY_DUE, ONLY_PLAN, NEITHER = "仅要求可用", "仅计划可用", "均不可用"
COMPARABLE = (LATE, SAME, EARLY)
UNUSABLE = (ONLY_DUE, ONLY_PLAN, NEITHER)

# 解析结果的类别（“不可用”的原因编码，稳定，便于统计）
K_OK = "可用"
K_BLANK = "空白"
K_INVALID = "无效日期"
K_BATCH = "分批说明"
K_REL = "相对时间"
K_FORMULA = "公式无缓存值"
K_RANGE = "序号越界"

# 表头标签别名：样表用“要求交期”“已报计划交付日期”，其余为常见写法
DUE_ALIASES = ("要求交期", "要求交付日期", "客户要求交期", "客户要求日期")
PLAN_ALIASES = ("已报计划交付日期", "计划交付日期", "计划交期", "计划完成日期", "已报计划交期")

# 文本日期的可接受写法：2026-04-10 / 2026/4/10 / 2026.4.10 / 2026年4月10日，可带时分
DATE_TEXT_RE = re.compile(
    r"^(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?"
    r"(?:[\sT]+\d{1,2}:\d{2}(?::\d{2})?)?$"
)
# 五年纯数字的文本按 Excel 序号理解（如 "46123"）
SERIAL_TEXT_RE = re.compile(r"^\d{5}$")
# 分批 / 排产口径说明：不是日期，交给计划员补
BATCH_RE = re.compile(
    r"(分\s*[0-9一二三四五六七八九十两]*\s*批|分批|第[一二三四五六七八九十1-9]批|按批|随批|并批|合批)")
# 相对时间 / 不确定写法：不是日期
REL_RE = re.compile(
    r"(下周|本周|上周|下月|本月|月底|月初|月中|季度|年底|年初|以后|之后|左右|视|"
    r"待定|暂定|另议|另定|见|T\s*\+\s*\d+|约|顺延|待补|待报|天内|"
    r"后\s*\d+\s*(天|周|月)|[0-9]+\s*(天|周)后|[0-9]+\s*(天|周)内)"
)
# 不是日期的业务说明：分批、交完、首件等，按“分批说明”归口，提示计划员补单一日期
BATCH_HINT_RE = re.compile(r"(剩余|交完|交付完|首件|陆续|分次|批注|分阶段)")
# 明显是牌号 / 规范 / 备注文字（含连续字母），不是日期
SPEC_RE = re.compile(r"[A-Za-z]{2,}")
# 序号合理窗口：1990-01-01 ~ 2100-12-31，窗口外按“序号越界”处理，避免把数量当日期
SERIAL_MIN = 32874
SERIAL_MAX = 73415


@dataclass
class Parsed:
    """一列日期的解析结果：能用则 value 为日期，不能用则给出原因。"""

    value: dt.date | None
    kind: str = K_OK
    note: str = ""

    @property
    def ok(self):
        return self.value is not None


@dataclass
class DueRow:
    """一条待跟产行的交期对比结果（不含编号、图号、客户等任何标识）。"""

    row: int
    due: Parsed
    plan: Parsed
    days: int | None = None
    state: str = ""

    def as_dict(self):
        d = OrderedDict([
            ("row", self.row),
            ("state", self.state),
            ("days", self.days),
            ("due", self.due.value.isoformat() if self.due.value else None),
            ("due_kind", self.due.kind),
            ("due_note", self.due.note),
            ("plan", self.plan.value.isoformat() if self.plan.value else None),
            ("plan_kind", self.plan.kind),
            ("plan_note", self.plan.note),
        ])
        return d


@dataclass
class DueResult:
    file: str
    sheet: str
    header_rows: tuple
    due_col: str
    plan_col: str
    rows: list
    review_count: int
    detail_total: int
    finished_count: int

    # ---- 汇总（工作台可直接复用）
    def counts(self):
        c = Counter(r.state for r in self.rows)
        late = [r for r in self.rows if r.state == LATE]
        return OrderedDict([
            ("待跟产（本次统计对象）", len(self.rows)),
            ("待复核（未计入）", self.review_count),
            ("两列可比", len(late) + c.get(SAME, 0) + c.get(EARLY, 0)),
            ("其中计划晚于要求", len(late)),
            ("其中同日", c.get(SAME, 0)),
            ("其中计划提前", c.get(EARLY, 0)),
            ("仅要求可用", c.get(ONLY_DUE, 0)),
            ("仅计划可用", c.get(ONLY_PLAN, 0)),
            ("均不可用", c.get(NEITHER, 0)),
            ("最大晚交天数", max((r.days for r in late), default=None)),
        ])

    def late_buckets(self):
        late = [r.days for r in self.rows if r.state == LATE]
        b = OrderedDict([("1-3 天", 0), ("4-7 天", 0), ("8-30 天", 0), ("超过 30 天", 0)])
        for d in late:
            if d <= 3:
                b["1-3 天"] += 1
            elif d <= 7:
                b["4-7 天"] += 1
            elif d <= 30:
                b["8-30 天"] += 1
            else:
                b["超过 30 天"] += 1
        return b

    def reasons(self):
        """两列不可用的原因分布（分列统计，一列异常不影响另一列的有效值）。"""
        out = OrderedDict()
        for name, attr in (("要求交期", "due"), ("计划日期", "plan")):
            c = Counter(getattr(r, attr).kind for r in self.rows
                        if not getattr(r, attr).ok)
            out[name] = OrderedDict(c.most_common())
        return out

    def summary(self):
        s = OrderedDict([
            ("工作表", self.sheet),
            ("表头行", "%d-%d" % (self.header_rows[0], self.header_rows[-1])),
            ("识别明细总数", self.detail_total),
            ("已结束（未计入）", self.finished_count),
        ])
        s.update(self.counts())
        s["晚交天数分布"] = self.late_buckets()
        s["日期不可用原因"] = self.reasons()
        return s

    def top_late(self, n=10):
        late = [r for r in self.rows if r.state == LATE]
        late.sort(key=lambda r: (-r.days, r.row))
        return late[:n] if n else late

    def unusable(self):
        return [r for r in self.rows if r.state in (ONLY_DUE, ONLY_PLAN, NEITHER)]

    def check(self):
        """三条不变量：逐行只出现一次；四类之和等于待跟产；三类之和等于明细总数。"""
        rows = [r.row for r in self.rows]
        assert len(rows) == len(set(rows)), "待跟产行出现重复统计"
        c = Counter(r.state for r in self.rows)
        parts = sum(c[s] for s in COMPARABLE) + sum(c[s] for s in UNUSABLE)
        assert parts == len(self.rows), "可比 + 不可用 必须等于待跟产：%d != %d" % (parts, len(self.rows))
        whole = len(self.rows) + self.review_count + self.finished_count
        assert whole == self.detail_total, \
            "待跟产 + 待复核 + 已结束 必须等于明细总数：%d != %d" % (whole, self.detail_total)
        return True


# ---------------------------------------------------------------- 日期解析

def parse_date(value, epoch=None):
    """单元格值 → Parsed。两列各自独立调用，一列失败不影响另一列。"""
    if value is None:
        return Parsed(None, K_BLANK, "单元格空白")
    if isinstance(value, dt.datetime):
        d = value.date()
        note = "" if value.time() == dt.time(0, 0) else "含时分，只取日期部分"
        return Parsed(d, K_OK, note)
    if isinstance(value, dt.date):
        return Parsed(value, K_OK, "")
    if isinstance(value, bool):
        return Parsed(None, K_INVALID, "布尔值不是日期")
    if isinstance(value, (int, float)):
        return _from_serial(value, epoch, "数值序号")
    text = str(value).strip().replace("\u3000", " ")
    if not text:
        return Parsed(None, K_BLANK, "文本只有空白")
    if DATE_TEXT_RE.match(text):
        try:
            y, m, d = (int(x) for x in DATE_TEXT_RE.match(text).groups())
            return Parsed(dt.date(y, m, d), K_OK, "年月日文本")
        except ValueError:
            return Parsed(None, K_INVALID, "年月日超出日历范围：%s" % text)
    m = re.match(r"^(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]?$", text)
    if m:
        return Parsed(None, K_INVALID, "只有年月、缺日：%s" % text)
    if SERIAL_TEXT_RE.match(text):
        return _from_serial(int(text), epoch, "文本序号按工作簿日期系统换算")
    if BATCH_RE.search(text) or BATCH_HINT_RE.search(text):
        return Parsed(None, K_BATCH, "分批或分次说明，不是单一日期：%s" % text)
    if REL_RE.search(text):
        return Parsed(None, K_REL, "相对或不确定写法：%s" % text)
    if SPEC_RE.search(text):
        return Parsed(None, K_INVALID, "内容不是日期（疑似牌号/规范/备注）：%s" % text)
    return Parsed(None, K_INVALID, "无法识别的日期文本：%s" % text)


def _from_serial(n, epoch, note):
    if n != int(n):
        return Parsed(None, K_INVALID, "序号不是整数：%s" % n)
    n = int(n)
    if not (SERIAL_MIN <= n <= SERIAL_MAX):
        return Parsed(None, K_RANGE, "序号超出 1990–2100 范围：%d" % n)
    try:
        d = from_excel(n, epoch or dt.datetime(1899, 12, 30))
    except Exception:
        return Parsed(None, K_INVALID, "序号无法换算：%d" % n)
    return Parsed(d.date() if isinstance(d, dt.datetime) else d, K_OK, note)


# ---------------------------------------------------------------- 读取与计算

def _locate_col(ws, header_rows, columns, key, aliases, what):
    if key and key in columns:
        return columns[key]
    for r in header_rows:
        for c in range(1, min(ws.max_column, 60) + 1):
            v = ws.cell(r, c).value
            if isinstance(v, str) and v.strip() in aliases:
                return c
    raise InputError("表头（第 %d-%d 行）找不到“%s”列；已试标签：%s"
                     % (header_rows[0], header_rows[-1], what, "、".join(aliases)))


def _cell_with_formula(ws, wsf, r, c):
    v = ws.cell(r, c).value
    f = wsf.cell(r, c).value
    formula_missing = isinstance(f, str) and f.startswith("=") and v is None
    return v, formula_missing


def analyze_report(path, rep):
    """在已有分类报告 rep 上做交期对比（不再重复调用 load_report）。"""
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
        wbf = openpyxl.load_workbook(path, data_only=False)
    except Exception as exc:
        raise InputError("文件无法读取（%s）：%s" % (type(exc).__name__, exc))
    ws, wsf = wb[rep.sheet], wbf[rep.sheet]
    epoch = wb.epoch

    due_c = _locate_col(ws, rep.header_rows, rep.columns, "due_date", DUE_ALIASES, "要求交期")
    plan_c = _locate_col(ws, rep.header_rows, rep.columns, None, PLAN_ALIASES, "已报计划交付日期")

    rows = []
    for d in rep.details:
        if d.verdict != PENDING:
            continue
        due_v, due_miss = _cell_with_formula(ws, wsf, d.row, due_c)
        plan_v, plan_miss = _cell_with_formula(ws, wsf, d.row, plan_c)
        due = Parsed(None, K_FORMULA, "公式无缓存值") if due_miss else parse_date(due_v, epoch)
        plan = Parsed(None, K_FORMULA, "公式无缓存值") if plan_miss else parse_date(plan_v, epoch)

        rec = DueRow(row=d.row, due=due, plan=plan)
        if due.ok and plan.ok:
            rec.days = (plan.value - due.value).days
            rec.state = LATE if rec.days > 0 else (SAME if rec.days == 0 else EARLY)
        elif due.ok:
            rec.state = ONLY_DUE
        elif plan.ok:
            rec.state = ONLY_PLAN
        else:
            rec.state = NEITHER
        rows.append(rec)

    result = DueResult(
        file=path, sheet=rep.sheet, header_rows=rep.header_rows,
        due_col=openpyxl.utils.get_column_letter(due_c),
        plan_col=openpyxl.utils.get_column_letter(plan_c),
        rows=rows,
        review_count=rep.counts[REVIEW],
        detail_total=len(rep.details),
        finished_count=rep.counts["已结束"],
    )
    result.check()
    return result


def assess(path, sheet=None):
    """读取工作簿 → 02a 分类 → 只在待跟产行上做两列日期对比。"""
    rep = load_report(path, sheet)
    return analyze_report(path, rep)


# ---------------------------------------------------------------- 输出

def print_summary(res: DueResult, top=10):
    print("=" * 68)
    print("交期解析与风险识别 · 匿名汇总")
    print("=" * 68)
    print("数据文件：%s" % os.path.basename(res.file))
    print("定位列：要求交期 %s / 计划日期 %s" % (res.due_col, res.plan_col))
    for k, v in res.summary().items():
        if isinstance(v, dict):
            print("%-18s" % k)
            for rk, rv in v.items():
                if isinstance(rv, dict):
                    rv = "；".join("%s %d" % (a, b) for a, b in rv.items()) or "（无）"
                print("    %-16s %s" % (rk, rv))
        else:
            print("%-18s %s" % (k, v))
    print("-" * 68)
    c = res.counts()
    print("校验：可比 %d ＋ 仅要求 %d ＋ 仅计划 %d ＋ 均不可用 %d ＝ 待跟产 %d  [OK]"
          % (c["两列可比"], c["仅要求可用"], c["仅计划可用"], c["均不可用"],
             c["待跟产（本次统计对象）"]))
    print("说明：历史样表只做两列日期对比，不按今天推算实际逾期，也不用冲突条数推断产能缺口。")

    late = res.top_late(top)
    print()
    print("计划晚于要求前 %d 条（按晚交天数从高到低）" % (top or 0))
    if not late:
        print("（无）")
        return
    print("%7s %12s %12s %6s" % ("行号", "要求交期", "计划日期", "天数"))
    for r in late:
        print("%7d %12s %12s %+6d" % (r.row, r.due.value.isoformat(),
                                      r.plan.value.isoformat(), r.days))


def print_rows(res: DueResult, limit=0):
    print("逐行结果：%d 条%s" % (len(res.rows), "，仅显示前 %d 条" % limit if limit else ""))
    print("%7s %12s %12s %6s %-8s %s" % ("行号", "要求交期", "计划日期", "天数", "结论", "说明"))
    for r in (res.rows[:limit] if limit else res.rows):
        print("%7d %12s %12s %6s %-8s %s" % (
            r.row,
            r.due.value.isoformat() if r.due.ok else "—",
            r.plan.value.isoformat() if r.plan.ok else "—",
            "%+d" % r.days if r.days is not None else "—",
            r.state,
            "；".join(x for x in (r.due.note, r.plan.note) if x) or "",
        ))


def print_unusable(res: DueResult, limit=0):
    rows = res.unusable()
    print("日期待补行：%d 条%s" % (len(rows), "，仅显示前 %d 条" % limit if limit else ""))
    print("%7s %-8s %s" % ("行号", "结论", "原因"))
    for r in (rows[:limit] if limit else rows):
        print("%7d %-8s %s" % (r.row, r.state,
                               "；".join(x for x in (
                                   "要求：" + r.due.note if not r.due.ok else "",
                                   "计划：" + r.plan.note if not r.plan.ok else "") if x)))


def write_json(res: DueResult, target, source):
    target = os.path.abspath(target)
    if os.path.normcase(os.path.realpath(target)) == os.path.normcase(os.path.realpath(source)):
        sys.stderr.write("错误：--json 指向输入工作簿本身（%s），拒绝写入。\n" % target)
        return 2
    if os.path.exists(target):
        sys.stderr.write("错误：输出文件已存在（%s），本工具只新建、不覆盖。\n" % target)
        return 2
    payload = OrderedDict([
        ("file", os.path.basename(res.file)),
        ("sheet", res.sheet),
        ("columns", OrderedDict([("要求交期", res.due_col), ("计划日期", res.plan_col)])),
        ("summary", res.summary()),
        ("rows", [r.as_dict() for r in res.rows]),
    ])
    try:
        with open(target, "x", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1, default=str)
    except FileExistsError:
        sys.stderr.write("错误：输出文件在写入前被占用（%s），未写入。\n" % target)
        return 2
    print("\n逐行结果与汇总已写入：%s" % target)
    return 0


# ---------------------------------------------------------------- 合成样例自检

def _build_sample(path):
    """造一份最小合成工作簿：覆盖提前/同日/晚于/序号/时分/分批/相对时间/缺列。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "生产总表"
    labels = {
        1: "生产编号", 2: "订单编号", 5: "零件图号", 6: "零件名称",
        8: "订单总数", 9: "未完成数量", 10: "实际交付日期", 11: "交付状态",
        14: "已报计划交付日期", 31: "要求交期",
    }
    for c, text in labels.items():
        ws.cell(2, c, text)
        ws.cell(3, c, None)
    d = dt.date(2026, 4, 10)
    cases = [
        # (要求交期, 计划日期)
        (d, dt.date(2026, 4, 5)),
        (d, d),
        (d, dt.datetime(2026, 4, 15, 9, 30)),
        (int(to_excel(d)), "2026/4/12"),
        (None, dt.date(2026, 4, 11)),
        ("分两批交付", "下周"),
        ("2026-13-40", dt.date(2026, 4, 9)),
    ]
    for i, (due, plan) in enumerate(cases, start=1):
        r = 3 + i
        ws.cell(r, 1, "AB26-%03d-1" % i)
        ws.cell(r, 2, "AB26-%03d" % i)
        ws.cell(r, 5, "D-%02d" % i)
        ws.cell(r, 6, "合成件%d" % i)
        ws.cell(r, 8, 10)
        ws.cell(r, 9, 3)
        ws.cell(r, 10, None)
        ws.cell(r, 11, None)
        ws.cell(r, 14, plan)
        ws.cell(r, 31, due)
        if isinstance(due, dt.date):
            ws.cell(r, 31).number_format = "yyyy-mm-dd"
        if isinstance(plan, dt.date):
            ws.cell(r, 14).number_format = "yyyy-mm-dd"
    wb.save(path)


def selftest():
    # 样例写在工作区 .tmp 下（不在企业数据目录，也不进交付目录）
    base_dir = os.path.join(".tmp", "due_risk_selftest")
    os.makedirs(base_dir, exist_ok=True)
    tmp = os.path.join(base_dir, "synthetic_02b.xlsx")
    if os.path.exists(tmp):
        os.remove(tmp)
    _build_sample(tmp)
    res = assess(tmp)
    rows = {r.row: r for r in res.rows}
    base = 4
    expect = [
        (EARLY, -5), (SAME, 0), (LATE, 5), (LATE, 2),
        (ONLY_PLAN, None), (NEITHER, None), (ONLY_PLAN, None),
    ]
    print("合成样例：%d 条待跟产" % len(res.rows))
    print("%7s %-10s %6s %s" % ("行号", "结论", "天数", "说明"))
    for i, (state, days) in enumerate(expect):
        r = rows[base + i]
        ok = (r.state == state) and (r.days == days)
        print("%7d %-10s %6s %s %s" % (
            r.row, r.state, "%+d" % r.days if r.days is not None else "—",
            "OK" if ok else "FAIL(期望 %s %s)" % (state, days),
            "；".join(x for x in (r.due.note, r.plan.note) if x)))
        assert ok, "第 %d 行判定不符：%s/%s" % (r.row, r.state, r.days)
    c = res.counts()
    assert c["其中计划晚于要求"] == 2 and c["其中同日"] == 1 and c["其中计划提前"] == 1
    assert c["仅要求可用"] == 0 and c["仅计划可用"] == 2 and c["均不可用"] == 1
    assert res.top_late(1)[0].row == base + 2, "晚交排序应按天数降序"
    assert len(res.rows) == 7 and len({r.row for r in res.rows}) == 7
    print("结论：提前/同日/晚于/序号/时分/分批说明/相对时间/无效日期 全部按预期归类  [PASS]")
    return res


# ---------------------------------------------------------------- 入口

def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass

    ap = argparse.ArgumentParser(description="交期解析与风险识别（只读，默认匿名汇总）")
    ap.add_argument("--file", default=os.path.join("数据", "生产在制总表参考.xlsx"),
                    help="企业工作簿路径，默认 数据\\生产在制总表参考.xlsx")
    ap.add_argument("--sheet", default=None, help="工作表名，默认取 02a 的“生产总表”")
    ap.add_argument("--top", type=int, default=10, help="冲突清单条数，默认 10")
    ap.add_argument("--rows", action="store_true", help="打印逐行结果（仅行号与两列日期）")
    ap.add_argument("--limit", type=int, default=0, help="配合 --rows 限制条数，0 为全部")
    ap.add_argument("--unusable", action="store_true", help="打印日期待补行及原因")
    ap.add_argument("--json", help="把逐行结果与汇总写入新建 JSON（不含编号/图号）")
    ap.add_argument("--selftest", action="store_true", help="用合成样例自检后退出")
    args = ap.parse_args(argv)

    if args.selftest:
        selftest()
        return 0

    try:
        res = assess(args.file, args.sheet)
    except InputError as exc:
        sys.stderr.write("错误：%s\n" % exc)
        return 2

    if args.rows:
        print_rows(res, args.limit)
    elif args.unusable:
        print_unusable(res, args.limit)
    else:
        print_summary(res, args.top)

    if args.json:
        return write_json(res, args.json, args.file) or 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
