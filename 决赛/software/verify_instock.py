#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""在制明细筛选工具的合成样例与回归断言（决赛第 02a 步 · 复审版）。

做法
----
用 openpyxl 现场生成一份结构与《生产在制总表》相同的合成工作簿（含合并的双层表头、
订单层记录、小计行、残留行、公式单元格），然后用与企业样表**完全相同**的入口
（instock_classify.load_report / raw_counts）读取、分类并逐例断言。
每个变形用例都从原始合成样表**单独**生成一份副本，互不影响。

覆盖场景
--------
基础样例（12 条明细 + 3 条非明细 + 1 空行）
  1 空状态正余量 → 待跟产      2 空状态零余量 → 待复核      3 正常已结束 → 已结束
  4 已交付仍有余量 → 待复核    5 已交付缺日期 → 待复核      6 负余量 → 待复核
  7 缺失未完成数量 → 待复核    8 未知状态 → 待复核          9 重复编号（两行都待复核）
 10 订单总数缺失 → 待复核     11 小计行/订单层/残留行/空行 → 非明细或跳过
变形用例（各自独立副本）
 12 整表右移一列：逐行判定、原因与原始统计与基础样例完全一致
 13 首条记录编号清空（保留图号与数量）→ 保留行号、列为无法识别
 14 首条记录编号改为未知格式 → 无法识别并给形态说明
 15 首条记录编号改为订单层格式（带图号与正余量）→ 待复核「订单层编号带明细字段」
 16 交付状态写成公式且无缓存 → 待复核并标明字段「交付状态」
 17 实际交付日期写成公式且无缓存 → 待复核并标明字段「实际交付日期」
 18 --summary-json 目标已存在 / 指向输入工作簿 → 退出码 2，文件哈希不变
 19 子进程在 GBK 与 UTF-8 管道下运行默认汇总、--raw、筛选入口 → 退出码 0、文字可读

另断言：三类之和 == 明细总数；同一输入重复运行逐行判定与汇总一致；
输入错误（文件不存在 / 工作表缺失 / 必需列缺失）以退出码 2 结束。

运行：.\\.venv\\Scripts\\python.exe .\\决赛\\software\\verify_instock.py
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import subprocess
import sys

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import instock_classify as ic  # noqa: E402

ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
SAMPLE_DIR = os.path.join(HERE, "samples")
VARIANT_DIR = os.path.join(SAMPLE_DIR, "variants")
SAMPLE = os.path.join(SAMPLE_DIR, "instock_synthetic.xlsx")
PY = sys.executable
CLI = os.path.join(HERE, "instock_classify.py")

# 原因文本里的“列：E、F”这类列字母，比较跨列布局时统一抹掉
_COL_LETTER = re.compile(r"(?<=[：、])([A-Z]{1,2})(?=[、）])")

# 合成数据的行号 → 期望（verdict, 原因关键字）
CASES = {
    3:  (ic.PENDING,  "状态空，按余量暂判"),       # 空状态正余量
    4:  (ic.REVIEW,   ic.R_EMPTY_STATUS_ZERO),    # 空状态零余量
    5:  (ic.FINISHED, "终结状态且余量为 0"),        # 正常已结束
    6:  (ic.REVIEW,   ic.R_TERMINAL_WITH_REMAIN),  # 已交付仍有余量
    7:  (ic.REVIEW,   ic.R_DELIVERED_NO_DATE),    # 已交付缺日期
    8:  (ic.REVIEW,   ic.R_REMAIN_NEG),           # 负余量
    9:  (ic.REVIEW,   ic.R_REMAIN_MISSING),       # 缺失未完成数量
    10: (ic.REVIEW,   ic.R_UNKNOWN_STATUS),       # 未知状态
    11: (ic.REVIEW,   ic.R_DUP_ID),               # 重复编号（缺图号那行）
    12: (ic.REVIEW,   ic.R_DUP_ID),               # 重复编号（图号齐全那行）
    13: (ic.REVIEW,   ic.R_FORMULA_NO_CACHE),     # 公式缓存缺失
    15: (ic.REVIEW,   ic.R_TOTAL_MISSING),        # 订单总数缺失 + 状态空 + 正余量
}
OTHER_CASES = {
    14: "汇总行",     # 编号列填“小计”，带数值
    16: "订单层",     # 订单层生产编号
    18: "残留行",     # 编号列为空，仅余量残留 0
}
SKIP_ROWS = [17]      # 整行空 → 直接跳过，不计入任何统计


def build_sample(path=SAMPLE, offset=0):
    """生成与企业样表同结构的合成工作簿；offset>0 时整表右移若干列。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "生产总表"
    bold = Font(bold=True)

    def col(i):
        return i + offset

    # 双层表头：第 1 行组标签（数量两列合并），第 2 行叶标签
    heads1 = {1: "生产编号", 2: "订单编号", 3: "零件图号", 4: "数量",
              6: "交付状态", 7: "实际交付日期"}
    for i, v in heads1.items():
        ws.cell(1, col(i), v).font = bold
    ws.merge_cells(start_row=1, start_column=col(4), end_row=1, end_column=col(5))
    ws.cell(2, col(4), "订单总数").font = bold
    ws.cell(2, col(5), "未完成数量").font = bold

    D = dt.datetime(2025, 3, 10)
    #    行 生产编号        订单号  图号      总数 未完成 状态     实际日期
    rows = [
        (3,  "SY25-001-1", "SO-A", "PT-001", 10, 3, None,      None),   # 待跟产
        (4,  "SY25-002-1", "SO-A", "PT-002", 10, 0, None,      None),   # 待复核
        (5,  "SY25-003-1", "SO-A", "PT-003", 10, 0, "已交付",   D),      # 已结束
        (6,  "SY25-004-1", "SO-A", "PT-004", 10, 4, "已交付",   D),      # 待复核
        (7,  "SY25-005-1", "SO-A", "PT-005", 10, 0, "已交付",   None),   # 待复核
        (8,  "SY25-006-1", "SO-A", "PT-006", 10, -2, "已交付",  D),      # 待复核
        (9,  "SY25-007-1", "SO-A", "PT-007", 10, None, None,    None),   # 待复核
        (10, "SY25-008-1", "SO-A", "PT-008", 10, 2, "暂停",     None),   # 待复核
        (11, "SY25-009-1", "SO-A", None,      5, 2, None,       None),   # 重复+缺图号
        (12, "SY25-009-1", "SO-A", "PT-009",  5, 0, "已交付",   D),      # 重复
        (13, "SY25-010-1", "SO-A", "PT-010", 10, None, None,    None),   # 公式无缓存
        (14, "小计",        None,  None,    100, 0, None,       None),   # 汇总行
        (15, "SY25-011-1", "SO-A", "PT-011", None, 3, None,     None),   # 订单总数缺失
        (16, "SY25-011",   "SO-A", None,    None, 0, None,      None),   # 订单层
        (17, None, None, None, None, None, None, None),                  # 空行
        (18, None,          None,  None,    None, 0, None,      None),   # 残留行
    ]
    for r, pid, ono, dwg, total, remain, status, adate in rows:
        ws.cell(r, col(1), pid)
        ws.cell(r, col(2), ono)
        ws.cell(r, col(3), dwg)
        ws.cell(r, col(4), total)
        ws.cell(r, col(5), remain)
        ws.cell(r, col(6), status)
        ws.cell(r, col(7), adate)
    # 公式单元格：写公式、不落缓存值，模拟“公式存在但缓存缺失”
    ws.cell(13, col(5), "=%s13-10" % get_column_letter(col(4)))

    ws.column_dimensions[get_column_letter(col(1))].width = 16
    wb.save(path)
    return path


# ---------------------------------------------------------------- 变形副本

def _variant(name, mutate=None, offset=0):
    """从原始合成样表单独生成一份变形副本并返回路径。"""
    os.makedirs(VARIANT_DIR, exist_ok=True)
    path = os.path.join(VARIANT_DIR, name + ".xlsx")
    build_sample(path, offset=offset)
    if mutate is not None:
        wb = openpyxl.load_workbook(path)
        ws = wb["生产总表"]
        mutate(ws)
        wb.save(path)
    return path


def _rows_of(rep):
    """逐行签名：行号 / 类别 / 原因（不含编号与图号）。

    原因里会带“列：E”这类列字母——整表右移后字母必然变化，比较前统一抹掉，
    否则会把“列位置变了”误判成“判定变了”。
    """
    def norm(reason):
        return _COL_LETTER.sub("·", reason or "")

    sig = [(d.row, d.verdict, norm(d.reason)) for d in rep.details]
    sig += [(o.row, o.kind, norm(o.reason)) for o in rep.others]
    return sorted(sig)


def check_base(rep, label="基础样例"):
    fails = []
    by_row = {d.row: d for d in rep.details}
    for r, (verdict, reason) in CASES.items():
        d = by_row.get(r)
        if d is None:
            fails.append("%s：第 %d 行应识别为明细，实际未识别" % (label, r))
            continue
        if d.verdict != verdict:
            fails.append("%s：第 %d 行判定应为 %s，实际 %s（%s）"
                         % (label, r, verdict, d.verdict, d.reason))
        if reason not in d.reason:
            fails.append("%s：第 %d 行原因应含“%s”，实际“%s”" % (label, r, reason, d.reason))

    others = {o.row: o for o in rep.others}
    for r, kind in OTHER_CASES.items():
        o = others.get(r)
        if o is None:
            fails.append("%s：第 %d 行应识别为非明细（%s），实际未记录" % (label, r, kind))
        elif o.kind != kind:
            fails.append("%s：第 %d 行类型应为 %s，实际 %s" % (label, r, kind, o.kind))
    for r in SKIP_ROWS:
        if r in by_row or r in others:
            fails.append("%s：第 %d 行是空行，应被跳过" % (label, r))

    n, c = len(rep.details), rep.counts
    if sum(c.values()) != n:
        fails.append("%s：三类之和 %d ≠ 明细总数 %d" % (label, sum(c.values()), n))
    for name, want in ((ic.PENDING, 1), (ic.FINISHED, 1), (ic.REVIEW, 10)):
        if c[name] != want:
            fails.append("%s：%s 应为 %d 条，实际 %d" % (label, name, want, c[name]))
    if n != 12:
        fails.append("%s：明细总数应为 12 条，实际 %d" % (label, n))
    if rep.header_rows != (1, 2):
        fails.append("%s：表头行应为第 1-2 行，实际 %s" % (label, rep.header_rows))
    return fails


def check_raw(path, label, want=None):
    got = dict(ic.raw_counts(path))
    want = want or {"正余量": 5, "其中已交付": 1, "其中状态空": 3, "负余量": 1, "余量缺失": 2}
    return [] if got == want else ["%s：原始复算 %s，期望 %s" % (label, got, want)]


def check_shift():
    """整表右移一列：表头仍按标签定位，逐行判定与原始统计不变。"""
    fails = []
    base = ic.load_report(SAMPLE)
    path = _variant("shift_right", offset=1)
    rep = ic.load_report(path)
    if rep.columns.get("pid") != 2:
        fails.append("右移一列：生产编号应映射到 B 列，实际 %s" % rep.columns.get("pid"))
    if rep.header_rows != (1, 2):
        fails.append("右移一列：表头应仍为第 1-2 行，实际 %s" % (rep.header_rows,))
    if _rows_of(rep) != _rows_of(base):
        diff = [x for x in _rows_of(rep) if x not in _rows_of(base)]
        fails.append("右移一列：逐行判定与基础样例不一致，差异（前 3 条）%s" % diff[:3])
    if len(rep.details) != 12:
        fails.append("右移一列：明细应为 12 条，实际 %d" % len(rep.details))
    fails += check_raw(path, "右移一列")
    return fails


def _expect_row(path, row, kind_or_verdict, keyword, label):
    """单行变形用例：断言第 row 行的类别/判定与原因关键字。"""
    rep = ic.load_report(path)
    for d in rep.details:
        if d.row == row:
            if d.verdict != kind_or_verdict:
                return ["%s：第 %d 行判定应为 %s，实际 %s（%s）"
                        % (label, row, kind_or_verdict, d.verdict, d.reason)]
            if keyword not in d.reason:
                return ["%s：第 %d 行原因应含“%s”，实际“%s”" % (label, row, keyword, d.reason)]
            return []
    for o in rep.others:
        if o.row == row:
            if kind_or_verdict not in (o.kind,):
                return ["%s：第 %d 行类型应为 %s，实际 %s（%s）"
                        % (label, row, kind_or_verdict, o.kind, o.reason)]
            if keyword not in o.reason:
                return ["%s：第 %d 行原因应含“%s”，实际“%s”" % (label, row, keyword, o.reason)]
            return []
    return ["%s：第 %d 行未被记录（既不在明细也不在非明细），行归属丢失" % (label, row)]


def check_first_record_mutations():
    """首条记录（合成第 3 行）：编号清空 / 未知格式 / 改成订单层，都必须保留行号并给出原因。"""
    fails = []
    paths = {
        "编号清空": _variant("first_pid_blank", lambda ws: setattr(ws.cell(3, 1), "value", None)),
        "未知格式": _variant("first_pid_odd", lambda ws: ws.cell(3, 1, "批次X")),
        "改为订单层": _variant("first_pid_order", lambda ws: ws.cell(3, 1, "SY25-001")),
    }
    fails += _expect_row(paths["编号清空"], 3, "无法识别", "生产编号列为空", "首条编号清空")
    fails += _expect_row(paths["未知格式"], 3, "无法识别", "不符合", "首条编号未知格式")
    fails += _expect_row(paths["改为订单层"], 3, ic.REVIEW, ic.R_ORDER_CONFLICT, "首条编号改订单层")

    rep = ic.load_report(paths["改为订单层"])
    if len(rep.details) != 12:
        fails.append("首条改订单层：明细应为 12 条（该行转待复核仍计明细），实际 %d" % len(rep.details))
    return fails


def check_formula_variants():
    """交付状态 / 实际交付日期 写成公式且无缓存：必须进待复核并标明具体字段。"""
    fails = []
    p1 = _variant("status_formula", lambda ws: ws.cell(3, 6, '="已取消"'))
    p2 = _variant("date_formula", lambda ws: ws.cell(3, 7, "=TODAY()"))
    fails += _expect_row(p1, 3, ic.REVIEW, "公式无缓存值：交付状态", "状态公式无缓存")
    fails += _expect_row(p2, 3, ic.REVIEW, "公式无缓存值：实际交付日期", "日期公式无缓存")

    # 普通空值仍走原规则：第 4 行（空状态、余量 0）不得被误判成公式问题
    rep = ic.load_report(p1)
    blank = [d for d in rep.details if d.row == 4][0]
    if ic.R_FORMULA_NO_CACHE in blank.reason:
        fails.append("普通空值被误判为公式无缓存：第 4 行原因“%s”" % blank.reason)
    return fails


def check_repeatability():
    fails = []
    a, b = ic.load_report(SAMPLE), ic.load_report(SAMPLE)
    if _rows_of(a) != _rows_of(b):
        fails.append("重复运行逐行判定不一致（行号/类别/原因）")
    if a.summary() != b.summary():
        fails.append("重复运行汇总不一致：%s vs %s" % (a.summary(), b.summary()))
    return fails


def check_cli_errors():
    """错误输入必须以退出码 2 结束并给出中文原因。"""
    fails = []
    bad = os.path.join(SAMPLE_DIR, "bad_headers.xlsx")
    wb = openpyxl.load_workbook(SAMPLE)
    wb["生产总表"].cell(2, 5, "备注列")   # 把“未完成数量”标签改掉
    wb.save(bad)

    cases = [
        ("文件不存在", ["--file", os.path.join(VARIANT_DIR, "no_such.xlsx")]),
        ("工作表缺失", ["--file", SAMPLE, "--sheet", "不存在的表"]),
        ("必需列缺失", ["--file", bad]),
    ]
    for name, args in cases:
        proc = subprocess.run([PY, CLI] + args, capture_output=True)
        err = _decode(proc.stderr)
        if proc.returncode == 0:
            fails.append("%s：应以非零状态退出，实际 0" % name)
        if "错误" not in err:
            fails.append("%s：终端未给出错误说明（stderr=%r）" % (name, err[:80]))
    return fails


def _decode(raw, preferred=None):
    """子进程输出可能是 GBK 也可能是 UTF-8：按序尝试，最后兜底替换。"""
    if isinstance(raw, str):
        return raw
    raw = raw or b""
    for enc in ([preferred] if preferred else []) + ["utf-8", "gbk"]:
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "replace")


def check_output_path():
    """--summary-json 只新建文件；目标已存在或指向输入工作簿时拒绝并退出 2。"""
    fails = []
    os.makedirs(VARIANT_DIR, exist_ok=True)
    src_hash = _sha256(SAMPLE)

    exist = os.path.join(VARIANT_DIR, "existing_summary.json")
    with open(exist, "w", encoding="utf-8") as fh:
        fh.write('{"keep":"原样"}')
    exist_hash = _sha256(exist)

    p1 = subprocess.run([PY, CLI, "--file", SAMPLE, "--summary-json", exist], capture_output=True)
    if p1.returncode != 2:
        fails.append("输出冲突：目标已存在应退出 2，实际 %d" % p1.returncode)
    if "已存在" not in _decode(p1.stderr):
        fails.append("输出冲突：未说明目标已存在（stderr=%r）" % _decode(p1.stderr)[:80])
    if _sha256(exist) != exist_hash:
        fails.append("输出冲突：既有文件被改写，哈希发生变化")

    p2 = subprocess.run([PY, CLI, "--file", SAMPLE, "--summary-json", SAMPLE], capture_output=True)
    if p2.returncode != 2:
        fails.append("输出指向输入：应退出 2，实际 %d" % p2.returncode)
    if "拒绝写入" not in _decode(p2.stderr):
        fails.append("输出指向输入：未明确拒绝（stderr=%r）" % _decode(p2.stderr)[:80])
    if _sha256(SAMPLE) != src_hash:
        fails.append("输出指向输入：输入工作簿哈希发生变化")

    # 正常路径仍可用：新建一个不存在的 JSON
    ok = os.path.join(VARIANT_DIR, "summary_fresh.json")
    if os.path.exists(ok):
        with open(ok, "w", encoding="utf-8") as fh:
            fh.write("{}")   # 覆盖成占位，下一步应被拒绝
        p3 = subprocess.run([PY, CLI, "--file", SAMPLE, "--summary-json", ok], capture_output=True)
        if p3.returncode != 2:
            fails.append("输出冲突：占位文件应被拒绝覆盖，实际退出 %d" % p3.returncode)
    return fails


def check_encodings():
    """GBK 与 UTF-8 管道下运行默认汇总 / --raw / 筛选入口，均须退出 0 且文字可读。"""
    fails = []
    runs = [
        ("默认汇总", []),
        ("原始复算", ["--raw"]),
        ("筛选入口", ["--show", "review", "--limit", "3"]),
        ("无法识别入口", ["--show", "unrecognized"]),
    ]
    for enc in ("gbk", "utf-8"):
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = enc
        for name, args in runs:
            proc = subprocess.run([PY, CLI, "--file", SAMPLE] + args, capture_output=True, env=env)
            text = _decode(proc.stdout, enc)
            if proc.returncode != 0:
                fails.append("%s/%s：退出码 %d，stderr=%s"
                             % (enc, name, proc.returncode, _decode(proc.stderr, enc)[:80]))
                continue
            if "在制明细筛选" not in text and "独立复算" not in text and "类别：" not in text \
                    and "非明细行：" not in text:
                fails.append("%s/%s：输出无法按预期解读（前 40 字：%r）" % (enc, name, text[:40]))
            if "\ufffd" in text:
                fails.append("%s/%s：输出出现替换字符，说明编码不匹配" % (enc, name))
    return fails


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    print("1) 生成合成样例：%s" % build_sample())
    rep = ic.load_report(SAMPLE)
    fails = check_base(rep)
    fails += check_raw(SAMPLE, "基础样例")
    fails += check_shift()
    fails += check_first_record_mutations()
    fails += check_formula_variants()
    fails += check_repeatability()
    fails += check_cli_errors()
    fails += check_output_path()
    fails += check_encodings()

    print("2) 合成样例分类结果（行号 / 判定 / 原因）")
    for d in rep.details:
        print("   %3d  %-4s  %s" % (d.row, d.verdict, d.reason))
    print("3) 非明细：%s" % "；".join("%d=%s" % (o.row, o.kind)
                                     for o in sorted(rep.others, key=lambda x: x.row)))
    print("4) 汇总：%s" % rep.summary())
    print("5) 独立复算：%s" % dict(ic.raw_counts(SAMPLE)))
    print("6) 变形副本：%s" % VARIANT_DIR)

    if fails:
        print("\n[失败] %d 项" % len(fails))
        for f in fails:
            print("  - " + f)
        return 1
    print("\n[通过] 逐例断言、右移一列一致性、首条记录三种变形、两种公式无缓存、"
          "三类合计、重复运行一致性、输出冲突拒绝、GBK/UTF-8 管道与错误退出码全部符合预期。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
