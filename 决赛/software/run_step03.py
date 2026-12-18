# -*- coding: utf-8 -*-
"""决赛第 03 步入口：剩余工时计算核心的演示与企业数据就绪概况。

运行（项目根目录）：
  .\\.venv\\Scripts\\python.exe .\\决赛\\software\\run_step03.py --demo
  .\\.venv\\Scripts\\python.exe .\\决赛\\software\\run_step03.py --readiness
  .\\.venv\\Scripts\\python.exe .\\决赛\\software\\run_step03.py --demo --json .tmp\\step03.json

--demo 只跑 simulated 案例（单位分钟），不读企业工作簿；--readiness 只输出匿名概况，
不导出任何企业编号/图号/客户/员工信息。两者都不含界面、排程与产能结论。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import OrderedDict

import openpyxl

from instock_classify import PENDING, REVIEW, InputError, load_report
from remaining_work import (FORMULA, UNIT, compute, demo, demo_orders, print_report,
                            write_json)

DATA = os.path.join("数据")
INSTOCK = os.path.join(DATA, "生产在制总表参考.xlsx")
TECH = os.path.join(DATA, "技术工时统计-参考.xlsm")
DEFAULT_JSON = os.path.join("决赛", "software", "step03_results.json")


# ---------------------------------------------------------------- 企业数据就绪（只读、匿名）

def _hours_columns(ws, header_rows):
    """在制表里“工时”类列：返回 [(列字母, 表头文字)]，同列多行表头合并显示。"""
    seen = OrderedDict()
    for r in header_rows:
        for c in range(1, min(ws.max_column, 60) + 1):
            v = ws.cell(r, c).value
            if isinstance(v, str) and "工时" in v:
                letter = openpyxl.utils.get_column_letter(c)
                labels = seen.setdefault(letter, [])
                text = v.strip().replace("\n", "/")
                if text not in labels:
                    labels.append(text)
    return [(letter, "/".join(labels)) for letter, labels in seen.items()]


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def readiness():
    """企业源表就绪：数量、覆盖、单位待确认、路线匹配复核（全部为计数）。"""
    rep = load_report(INSTOCK)
    wb = openpyxl.load_workbook(INSTOCK, data_only=True)
    ws = wb[rep.sheet]
    hcols = _hours_columns(ws, rep.header_rows)

    pend = [d for d in rep.details if d.verdict == PENDING]
    pend_rows = [d.row for d in pend]
    filled = 0
    per_col = OrderedDict((lab, 0) for _, lab in hcols)
    for r in pend_rows:
        row_any = False
        for letter, lab in hcols:
            v = ws["%s%d" % (letter, r)].value
            if _num(v) and v > 0:
                per_col[lab] += 1
                row_any = True
        if row_any:
            filled += 1

    pend_draw = {(d.drawing or "").strip() for d in pend if d.drawing}
    all_draw = {(d.drawing or "").strip() for d in rep.details if d.drawing}

    tech_wb = openpyxl.load_workbook(TECH, data_only=True)
    s = tech_wb["Sheet1 (3)"]
    blocks = [c for c in range(8, s.max_column + 1, 4) if s.cell(2, c).value == "加工机台"]
    rows = [r for r in range(5, s.max_row + 1)
            if any(s.cell(r, c).value not in (None, "") for c in range(3, 7))]
    draw = {str(s.cell(r, 3).value).strip() for r in rows if s.cell(r, 3).value}
    op_rows = 0
    with_prep = with_unit = 0
    for r in rows:
        for c in blocks:
            if s.cell(r, c).value in (None, ""):
                continue
            op_rows += 1
            if _num(s.cell(r, c + 2).value):
                with_prep += 1
            if _num(s.cell(r, c + 3).value):
                with_unit += 1
    unit_words = 0
    for row in s.iter_rows(values_only=True):
        for v in row:
            if isinstance(v, str) and ("分钟" in v or "小时" in v):
                unit_words += 1

    out = OrderedDict()
    out["在制表"] = OrderedDict([
        ("工作表", rep.sheet),
        ("表头行", "%d-%d" % (rep.header_rows[0], rep.header_rows[-1])),
        ("待跟产", len(pend)),
        ("待复核", rep.counts[REVIEW]),
        ("已结束", rep.counts["已结束"]),
        ("待跟产有图号", len(pend_draw)),
        ("工时类列数", len(hcols)),
        ("待跟产有任一工时数值", filled),
        ("分工时列填写", per_col),
    ])
    out["技术工时样例"] = OrderedDict([
        ("样例图号数", len(draw)),
        ("路线块数", len(blocks)),
        ("工序行数", op_rows),
        ("有准备工时", with_prep),
        ("有单件工时", with_unit),
        ("工时单元格缺值", op_rows * 2 - with_prep - with_unit),
        ("表中出现“分钟/小时”标注", unit_words),
    ])
    out["路线匹配"] = OrderedDict([
        ("待跟产图号 ∩ 样例图号", len(pend_draw & draw)),
        ("全部明细图号 ∩ 样例图号", len(all_draw & draw)),
    ])
    out["结论"] = [
        "样例工时不得套到企业待跟产单（匹配数为 0，且样例单位未标注）。",
        "企业表工时列虽有列名，待跟产行可用工时覆盖不足，缺失处不得按 0 计。",
        "工时单位（分钟或小时）需企业确认后再进入产能分析。",
    ]
    return out


def print_readiness(out):
    print("=" * 70)
    print("企业源表就绪概况（匿名，仅计数）")
    print("=" * 70)
    for section, body in out.items():
        if isinstance(body, list):
            print("%s：" % section)
            for line in body:
                print("  - %s" % line)
            continue
        print("%s" % section)
        for k, v in body.items():
            if isinstance(v, dict):
                print("  %-22s %s" % (k, "；".join("%s %d" % (a, b) for a, b in v.items()) or "（无）"))
            else:
                print("  %-22s %s" % (k, v))
        print()


# ---------------------------------------------------------------- 入口

def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass

    ap = argparse.ArgumentParser(description="剩余工时计算核心：演示与企业数据就绪（只读）")
    ap.add_argument("--demo", action="store_true", help="跑模拟案例（默认动作）")
    ap.add_argument("--readiness", action="store_true", help="输出企业源表匿名就绪概况")
    ap.add_argument("--json", nargs="?", const=DEFAULT_JSON, default=None,
                    help="把模拟结果写入 JSON，默认 决赛/software/step03_results.json")
    ap.add_argument("--no-json", action="store_true", help="只打印，不写 JSON")
    args = ap.parse_args(argv)

    do_demo = args.demo or not args.readiness
    do_ready = args.readiness

    if do_demo:
        res = demo()
        print_report(res)
        if not args.no_json:
            target = args.json or DEFAULT_JSON
            d = os.path.dirname(target)
            if d:
                os.makedirs(d, exist_ok=True)
            write_json(res, target)
            print("\nJSON 已写入：%s" % target)
        print("\n接入示例（下一步产能分析直接调用）")
        print("  from remaining_work import OpInput, OrderInput, compute")
        print("  res = compute([OrderInput('甲', [OpInput(1,'车',40,30,8)])])")
        print("  res.orders[0].total_minutes   # 完整工单才有值；缺项时用 known_minutes")
        print("JSON 字段：meta（步骤/单位/公式/时间）｜summary（工单数、可估算与不可估算数、")
        print("           已知工时合计、缺失字段分布）｜orders[]（state、known_minutes、")
        print("           total_minutes、missing_fields、ops[]：seq/op/remain_qty/setup_min/")
        print("           unit_min/minutes/hours/state/missing）")
        print("注意：total_minutes 为 null 表示该工单仍有工序缺工时，不能当作 0。")

    if do_ready:
        try:
            out = readiness()
        except InputError as exc:
            sys.stderr.write("错误：%s\n" % exc)
            return 2
        print_readiness(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
