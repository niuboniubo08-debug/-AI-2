# -*- coding: utf-8 -*-
"""第 02 步　急单插入实验（可重复运行，仅用 Python 3 标准库）

运行：python experiment.py
输出：results.json（机器可读，逐工序 + 候选明细 + 权重扫描 + 对照实验 + 边界用例 + 负例注入 + 校验）

日历分钟坐标（全流程唯一口径）：
    首日 08:00 = 0        首日 16:00 = 480
    次日 08:00 = 1440     次日 16:00 = 1920
    第 k 日班次窗口 = [k*1440, k*1440+480)
落位、校验、时刻显示、延期计算全部使用这一坐标，不再把"次日 08:00"写成 480。
输入来源：《01-急单插入实验设计.md》修订版第 2 节，全部为合成数据。
"""

from __future__ import annotations

import json
import sys
from copy import deepcopy
from itertools import permutations
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ---------------------------------------------------------------- 1. 输入

DAY = 480          # 单班可用分钟
SPAN = 1440        # 一天的自然分钟数，班次起点为此值的整数倍
MAX_DAYS = 4       # 顺延搜索的班次窗口数（首日 + 3 个次日）

# 设备：类型 -> 设备号
MACHINES = {"车": ["L1", "L2"], "铣": ["M1"], "检": ["Q1"]}
# 人员：人员号 -> 可承担的工序类型
WORKERS = {"P1": ["车"], "P2": ["车", "铣"], "P3": ["检"]}

# 订单：到达、齐套、交期、权重、工艺路线
ORDERS = {
    "J1": {"arrive": 0, "ready": 0, "due": 300, "w": 1,
           "ops": [("车", 40), ("铣", 120), ("检", 20)]},
    "J2": {"arrive": 0, "ready": 0, "due": 220, "w": 2,
           "ops": [("铣", 60), ("车", 50)]},
    "U": {"arrive": 120, "ready": 120, "due": 180, "w": 4,
          "ops": [("铣", 30), ("车", 25)]},
}

FREEZE_AT = 120          # 事件时刻 10:00
CONTROL_AT = 160         # 人员对照试验起点 10:40
CONTROL_DELAY = 175      # 对照 2 的 P2 可用时刻 10:55

FROZEN_DEF = ("frozen 表示「事件时刻 10:00 到来时该工序已开工或已完工」"
              "（判据 start < 120）；未开工的未来工序即使保留原时段也不属于冻结，"
              "策略 A 中那三道以 held 标记「策略约束：保留原时段」")


def hhmm(m: int) -> str:
    """日历分钟 -> 可读时刻；第 0 日写 HH:MM，第 1 日写"次日 HH:MM"，更远写"第n日 HH:MM"。"""
    day, rem = divmod(int(m), SPAN)
    h, mi = divmod(8 * 60 + rem, 60)
    if day == 0:
        return f"{h:02d}:{mi:02d}"
    if day == 1:
        return f"次日 {h:02d}:{mi:02d}"
    return f"第{day + 1}日 {h:02d}:{mi:02d}"


def shift_window(day: int):
    """第 day 个班次的窗口 [lo, hi)。"""
    return day * SPAN, day * SPAN + DAY


def ops_of(job: str):
    """返回 [(序号, 工序类型, 分钟)]，序号从 10 开始步长 10。"""
    return [(10 * (i + 1), kind, dur) for i, (kind, dur) in enumerate(ORDERS[job]["ops"])]


# ---------------------------------------------------------------- 2. 连续共同空档搜索

def add_busy(busy: dict, row: dict) -> None:
    busy.setdefault(row["machine"], []).append((row["start"], row["end"]))
    busy.setdefault(row["worker"], []).append((row["start"], row["end"]))


def free_gaps(intervals, lo: int, hi: int):
    """区间集合在 [lo,hi) 内的空闲段，按时间升序。"""
    gaps = []
    cur = lo
    for s, e in sorted(intervals):
        if e <= cur:
            continue
        if s > cur:
            gaps.append((cur, min(s, hi)))
        cur = max(cur, e)
        if cur >= hi:
            break
    if cur < hi:
        gaps.append((cur, hi))
    return [(a, b) for a, b in gaps if b > a]


def intersect(g1, g2):
    """两段空闲序列求交（取连续共同空档）。"""
    out, i, j = [], 0, 0
    while i < len(g1) and j < len(g2):
        a = max(g1[i][0], g2[j][0])
        b = min(g1[i][1], g2[j][1])
        if b > a:
            out.append((a, b))
        if g1[i][1] < g2[j][1]:
            i += 1
        else:
            j += 1
    return out


def _search(lo: int, hi: int, dur: int, kind: str, busy: dict,
            only_worker: str | None = None):
    """在 [lo,hi) 内找设备与合格人员的最早连续共同空档。

    关键：必须对设备空档与人员空档求交后取满足长度的最早起点，
    不能取两者首次空闲时刻的较大值（否则会把 60 分钟活塞进 40 分钟缝里）。
    """
    if dur > DAY:
        return None
    best = None
    for m in sorted(MACHINES[kind]):
        dg = free_gaps(busy.get(m, []), lo, hi)
        if not dg:
            continue
        for p in sorted(WORKERS):
            if kind not in WORKERS[p]:
                continue
            if only_worker and p != only_worker:
                continue
            pg = free_gaps(busy.get(p, []), lo, hi)
            if not pg:
                continue
            start = None
            for a, b in intersect(dg, pg):
                if b - a >= dur:
                    start = a
                    break
            if start is None:
                continue
            cand = (start, m, p)
            if best is None or cand[0] < best[0] or (
                    cand[0] == best[0] and (cand[1], cand[2]) < (best[1], best[2])):
                best = cand
    return best


def place_free(dur: int, kind: str, earliest: int, busy: dict,
               only_worker: str | None = None):
    """按真实班次窗口顺延落位（工序不可跨班、不可中断）。

    第 k 个窗口 = [k*1440, k*1440+480)；首日 08:00 为 0，次日 08:00 为 1440。
    """
    if dur > DAY:
        return None
    for day in range(MAX_DAYS):
        lo, hi = shift_window(day)
        lo = max(lo, earliest)
        if lo >= hi:
            continue
        got = _search(lo, hi, dur, kind, busy, only_worker)
        if got:
            return got
    return None


def place(job: str, dur: int, kind: str, earliest: int, busy: dict,
          only_worker: str | None = None):
    """订单工序落位：在 place_free 之上叠加到达与齐套约束。"""
    meta = ORDERS[job]
    return place_free(dur, kind, max(earliest, meta["arrive"], meta["ready"]),
                      busy, only_worker)


def unplaceable_reason(dur: int, got) -> str:
    if dur > DAY:
        return (f"持续时间 {dur} 分钟 > 单班容量 {DAY} 分钟：不可中断工序无法排入"
                f"任何单班窗口，判不可排")
    if got is None:
        return f"在 {MAX_DAYS} 个班次窗口内找不到设备与人员的连续共同空档，判不可排"
    return ""


# ---------------------------------------------------------------- 3. 排程构造

def solve(order_seq, base_rows, freeze_at: int):
    """按给定订单组次序逐工序落位；base_rows 为不可动（冻结或策略保留）的工序。"""
    busy: dict = {}
    rows = []
    for r in base_rows:
        row = dict(r)
        rows.append(row)
        add_busy(busy, row)
    for job in order_seq:
        prev_end = max((r["end"] for r in rows if r["job"] == job), default=0)
        for seq, kind, dur in ops_of(job):
            if any(r["job"] == job and r["seq"] == seq for r in rows):
                continue                      # 已被 base_rows 固定（冻结/策略保留）
            earliest = max(freeze_at, prev_end)
            got = place(job, dur, kind, earliest, busy)
            if got is None:
                return None
            start, m, p = got
            row = {"job": job, "seq": seq, "kind": kind, "min": dur,
                   "machine": m, "worker": p, "start": start, "end": start + dur,
                   "frozen": False, "held": False, "hold_reason": ""}
            rows.append(row)
            add_busy(busy, row)
            prev_end = start + dur
    rows.sort(key=lambda r: (r["start"], r["job"], r["seq"]))
    return rows


# ---------------------------------------------------------------- 4. 指标

def metrics(rows, weights: dict | None = None):
    weights = weights or {k: v["w"] for k, v in ORDERS.items()}
    per_job, ends, late, total_w = {}, {}, {}, 0.0
    for job in ORDERS:
        mine = [r for r in rows if r["job"] == job]
        end = max((r["end"] for r in mine), default=None)
        if end is None:
            per_job[job] = {"end": None, "end_hhmm": "不适用",
                            "tardiness": None, "on_time": None}
            continue
        td = max(0, end - ORDERS[job]["due"])
        ends[job] = end
        late[job] = td
        total_w += td * weights[job]
        per_job[job] = {"end": end, "end_hhmm": hhmm(end), "due": ORDERS[job]["due"],
                        "due_hhmm": hhmm(ORDERS[job]["due"]), "tardiness": td,
                        "weight": weights[job], "on_time": td == 0}
    placed = [j for j in ORDERS if per_job[j]["end"] is not None]
    first = {}
    for job in placed:
        mine = [r for r in rows if r["job"] == job]
        first[job] = min(r["start"] for r in mine)
    wait = {j: first[j] - max(ORDERS[j]["arrive"], ORDERS[j]["ready"]) for j in placed}
    proc = {j: sum(r["min"] for r in rows if r["job"] == j) for j in placed}
    ontime_n = sum(1 for j in placed if late[j] == 0)
    return {
        "per_job": per_job,
        "ends": ends, "tardiness": late,
        "weighted_tardiness": total_w,
        "on_time": f"{ontime_n}/{len(placed)}",
        "on_time_num": ontime_n, "on_time_den": len(placed),
        "first_start": first, "wait": wait, "processing": proc,
        "makespan": max(ends.values()) if ends else None,
        "makespan_hhmm": hhmm(max(ends.values())) if ends else "不适用",
    }


def changes(base_rows, rows) -> list:
    """以基线为参照，统计设备/人员/开始/结束任一变化的原有工序。返回明细。"""
    base = {(r["job"], r["seq"]): r for r in base_rows}
    now = {(r["job"], r["seq"]): r for r in rows}
    moved = []
    for key, b in base.items():
        n = now.get(key)
        if n is None:
            moved.append({"job": key[0], "seq": key[1], "kind": "removed"})
            continue
        diff = [f for f in ("machine", "worker", "start", "end") if n[f] != b[f]]
        if diff:
            moved.append({"job": key[0], "seq": key[1], "fields": diff,
                          "from": {f: b[f] for f in ("machine", "worker", "start", "end")},
                          "to": {f: n[f] for f in ("machine", "worker", "start", "end")},
                          "shift_min": n["start"] - b["start"]})
    return moved


def added_count(base_rows, rows) -> int:
    base = {(r["job"], r["seq"]) for r in base_rows}
    return sum(1 for r in rows if (r["job"], r["seq"]) not in base)


def utilization(rows) -> dict:
    """设备占用率 = 占用分钟 / 单班 480 分钟。"""
    load = {m: sum(r["end"] - r["start"] for r in rows if r["machine"] == m)
            for ms in MACHINES.values() for m in ms}
    return {m: {"load_min": v, "util": round(v / DAY, 4)} for m, v in load.items()}


# ---------------------------------------------------------------- 5. 校验（可单测的分项）

def check_exclusive(rows, label: str) -> list:
    """设备与人员互斥：同一资源的两道工序区间不得重叠（允许首尾相接）。"""
    problems = []
    for res in {r["machine"] for r in rows} | {r["worker"] for r in rows}:
        mine = sorted([r for r in rows if res in (r["machine"], r["worker"])],
                      key=lambda r: r["start"])
        for a, b in zip(mine, mine[1:]):
            if b["start"] < a["end"]:
                problems.append(f"{label} 资源 {res} 重叠：{a['job']}#{a['seq']} "
                                f"与 {b['job']}#{b['seq']}")
    return problems


def check_shift(rows, label: str) -> list:
    """班次边界：工序必须整段落在某个班次窗口 [k*1440, k*1440+480) 内。"""
    problems = []
    for r in rows:
        lo, hi = shift_window(r["start"] // SPAN)
        if r["start"] < lo or r["end"] > hi:
            problems.append(f"{label} {r['job']}#{r['seq']} 越出班次："
                            f"[{hhmm(r['start'])},{hhmm(r['end'])}] 不在班次窗口 "
                            f"[{hhmm(lo)},{hhmm(hi)}] 内")
        elif r["end"] - r["start"] > DAY:
            problems.append(f"{label} {r['job']}#{r['seq']} 持续 {r['end'] - r['start']} "
                            f"超过单班容量 {DAY}")
    return problems


def check_resources(rows, label: str) -> list:
    """技能、设备能力、到达与齐套、持续时间与班次容量。"""
    problems = []
    for r in rows:
        if r["end"] - r["start"] != r["min"]:
            problems.append(f"{label} {r['job']}#{r['seq']} 持续 {r['end'] - r['start']} "
                            f"≠ {r['min']}")
        if r["kind"] not in WORKERS.get(r["worker"], []):
            problems.append(f"{label} {r['worker']} 不具备 {r['kind']} 技能")
        if r["machine"] not in MACHINES.get(r["kind"], []):
            problems.append(f"{label} {r['machine']} 不能做 {r['kind']}")
        if r["start"] < max(ORDERS[r["job"]]["arrive"], ORDERS[r["job"]]["ready"]):
            problems.append(f"{label} {r['job']}#{r['seq']} 早于到达/齐套开工")
    return problems


def check_route(rows, jobs, label: str) -> list:
    """逐道对照工艺路线：工单号+工序号的唯一性、缺项、多余项，类型、规定分钟、实际占用。"""
    problems = []
    seen = {}
    for r in rows:
        key = (r["job"], r["seq"])
        if key in seen:
            problems.append(f"{label} 工序号重复：{key[0]}#{key[1]}")
        seen[key] = r
    for job in jobs:
        exp = {seq: (kind, dur) for seq, kind, dur in ops_of(job)}
        got = {r["seq"]: r for r in rows if r["job"] == job}
        for seq, (kind, dur) in exp.items():
            if seq not in got:
                problems.append(f"{label} {job} 缺工序 #{seq}（{kind} {dur} 分钟）")
        for seq in sorted(got):
            r = got[seq]
            if seq not in exp:
                problems.append(f"{label} {job} 多余工序号 #{seq}（工艺路线无此道）")
                continue
            kind, dur = exp[seq]
            if r["kind"] != kind:
                problems.append(f"{label} {job}#{seq} 工序类型 {r['kind']} ≠ 路线 {kind}")
            if r["min"] != dur:
                problems.append(f"{label} {job}#{seq} 规定 {r['min']} ≠ 路线 {dur} 分钟")
            if r["end"] - r["start"] != dur:
                problems.append(f"{label} {job}#{seq} 实际占用 {r['end'] - r['start']} "
                                f"≠ 路线 {dur} 分钟")
        mine = sorted(got.values(), key=lambda r: r["seq"])
        for a, b in zip(mine, mine[1:]):
            if b["start"] < a["end"]:
                problems.append(f"{label} {job} 前后序：#%d 未完 #%d 已开" % (a["seq"], b["seq"]))
    return problems


def check_frozen(rows, frozen_rows, freeze_at, label: str) -> list:
    """冻结工序四字段不可动；未冻结工序不得早于事件时刻开工。"""
    problems = []
    if frozen_rows:
        now = {(r["job"], r["seq"]): r for r in rows}
        for f in frozen_rows:
            n = now.get((f["job"], f["seq"]))
            if n is None:
                problems.append(f"{label} 冻结工序 {f['job']}#{f['seq']} 丢失")
                continue
            for field in ("machine", "worker", "start", "end"):
                if n[field] != f[field]:
                    problems.append(f"{label} 冻结工序 {f['job']}#{f['seq']} 的 {field} 被改动")
            if not n.get("frozen"):
                problems.append(f"{label} 冻结工序 {f['job']}#{f['seq']} 缺少 frozen 标记")
    if freeze_at is not None:
        keys = {(f["job"], f["seq"]) for f in (frozen_rows or [])}
        for r in rows:
            if (r["job"], r["seq"]) in keys:
                continue
            if r["start"] < freeze_at:
                problems.append(f"{label} 新排/重排 {r['job']}#{r['seq']} 早于事件时刻")
    return problems


def validate(rows, frozen_rows=None, freeze_at: int | None = None,
             jobs=None, label: str = ""):
    """组合校验：互斥、班次、资源与技能、逐道路线、冻结与事件边界。"""
    jobs = tuple(jobs) if jobs is not None else tuple(
        sorted({r["job"] for r in rows}))
    problems = []
    problems += check_exclusive(rows, label)
    problems += check_shift(rows, label)
    problems += check_resources(rows, label)
    problems += check_route(rows, jobs, label)
    problems += check_frozen(rows, frozen_rows, freeze_at, label)
    return problems


# ---------------------------------------------------------------- 6. 边界用例与负例注入

def boundary_cases() -> list:
    """班次边界的三个复现例 + 一个人工越界记录。预期与实测并列返回。"""
    out = []

    got = place_free(10, "铣", 470, {})
    out.append({
        "case": "最早 15:50、持续 10 分钟",
        "expect": "当日 15:50—16:00 完成，落在首日班次窗口内",
        "got": None if got is None else {
            "start": got[0], "start_hhmm": hhmm(got[0]),
            "end": got[0] + 10, "end_hhmm": hhmm(got[0] + 10)},
        "shift_problems": [] if got is None else check_shift(
            [{"job": "边界", "seq": 10, "start": got[0], "end": got[0] + 10}], "边界1"),
    })

    got2 = place_free(30, "铣", 470, {})
    out.append({
        "case": "最早 15:50、持续 30 分钟",
        "expect": "首日塞不下，顺延至次日 08:00—08:30（1440—1470）",
        "got": None if got2 is None else {
            "start": got2[0], "start_hhmm": hhmm(got2[0]),
            "end": got2[0] + 30, "end_hhmm": hhmm(got2[0] + 30)},
        "shift_problems": [] if got2 is None else check_shift(
            [{"job": "边界", "seq": 10, "start": got2[0], "end": got2[0] + 30}], "边界2"),
    })

    got3 = place_free(481, "铣", 0, {})
    out.append({
        "case": "持续 481 分钟",
        "expect": "判不可排，并给出原因",
        "got": None,
        "reason": unplaceable_reason(481, got3),
    })

    bad = [{"job": "边界", "seq": 10, "start": 480, "end": 510}]
    out.append({
        "case": "人工构造首日 16:00—16:30 记录",
        "expect": "被班次校验检出（越出首日班次窗口）",
        "got": {"start": 480, "start_hhmm": hhmm(480),
                "end": 510, "end_hhmm": hhmm(510)},
        "shift_problems": check_shift(bad, "边界4"),
    })
    return out


def boundary_checks(cases) -> list:
    """把边界用例的预期与实测逐条比对，返回失败项。"""
    bad = []
    c1, c2, c3, c4 = cases
    # 用例 1：当日 16:00 完成
    if not c1["got"] or c1["got"]["start"] != 470 or c1["got"]["end"] != 480:
        bad.append(f"边界1 实测 {c1['got']} ≠ 预期 15:50—16:00")
    elif c1["shift_problems"]:
        bad.append(f"边界1 越界：{c1['shift_problems']}")
    # 用例 2：次日 08:00—08:30 且通过班次校验
    if not c2["got"] or c2["got"]["start"] != 1440 or c2["got"]["end"] != 1470:
        bad.append(f"边界2 实测 {c2['got']} ≠ 预期 1440—1470（次日 08:00—08:30）")
    elif c2["shift_problems"]:
        bad.append(f"边界2 未通过班次校验：{c2['shift_problems']}")
    # 用例 3：481 分钟不可排
    if c3["got"] is not None or "不可排" not in c3.get("reason", ""):
        bad.append(f"边界3 应判不可排，实测 {c3['got']} / {c3.get('reason')}")
    # 用例 4：人工越界必须被检出
    if not c4["shift_problems"]:
        bad.append("边界4 人工构造的 16:00—16:30 未被班次校验检出")
    return bad


def negative_cases(baseline) -> list:
    """在有效排程副本上注入三类错误，确认逐道路线校验能准确定位。

    每个用例记录预期命中与未命中，命中失败会让整体验收失败。
    """
    out = []

    def run(name, mutate, expects, silent=()):
        rows = deepcopy([dict(r) for r in baseline])
        mutate(rows)
        probs = validate(rows, None, None, jobs=("J1", "J2"), label=name)
        miss = [e for e in expects if not any(e in p for p in probs)]
        noise = [s for s in silent if any(s in p for p in probs)]
        out.append({"case": name, "expects": list(expects),
                    "problems": probs, "missing": miss, "unexpected": noise,
                    "ok": not miss and not noise})

    def wrong_seq(rows):
        for r in rows:
            if r["job"] == "J1" and r["seq"] == 10:
                r["seq"] = 11

    def dup_seq(rows):
        for r in rows:
            if r["job"] == "J1" and r["seq"] == 30:
                r["seq"] = 20

    def swap_min(rows):
        for r in rows:
            if r["job"] == "J1" and r["seq"] == 10:
                r["min"] = 120
            elif r["job"] == "J1" and r["seq"] == 20:
                r["min"] = 40

    run("负例1 工序号 10→11", wrong_seq,
        ("J1 缺工序 #10", "J1 多余工序号 #11"))
    run("负例2 工序号 30→20（重复）", dup_seq,
        ("工序号重复", "J1 缺工序 #30"))
    run("负例3 J1#10/#20 规定工时互换（总 160 不变）", swap_min,
        ("J1#10 规定 120 ≠ 路线 40", "J1#20 规定 40 ≠ 路线 120"),
        silent=("整批工时不符", "工序缺漏"))
    return out


# ---------------------------------------------------------------- 7. 三份排程

def build_baseline():
    rows = solve(["J1", "J2"], [], freeze_at=0)
    assert rows, "基准排程不可行"
    return rows


def mark_event_state(baseline, freeze_at: int):
    """按事件时刻标注冻结：start < 10:00 视为已开工/已完工。"""
    return [dict(r, frozen=(r["start"] < freeze_at),
                 held=False, hold_reason="") for r in baseline]


def build_strategy_a(baseline):
    """A：五条原有工序全部保持原位，只给 U 找空档。

    J1#10、J1#20 与 B 一样标记 frozen；其余三道未开工，属策略约束（held）。
    """
    base = []
    for r in mark_event_state(baseline, FREEZE_AT):
        if not r["frozen"]:
            r["held"] = True
            r["hold_reason"] = "策略约束：未开工但保留原时段（非冻结）"
        base.append(r)
    return solve(["U"], base, freeze_at=FREEZE_AT)


def build_strategy_b(baseline):
    """B：冻结事件时刻已开工/已完工的两道，枚举剩余三组六次序，并把 A 的可行解纳入比较。"""
    frozen = [dict(r, frozen=True) for r in baseline if r["start"] < FREEZE_AT]
    cands = []
    for seq in permutations(["J1", "J2", "U"]):
        rows = solve(list(seq), frozen, freeze_at=FREEZE_AT)
        if rows is None:
            cands.append({"order": "–".join(seq), "source": "枚举", "feasible": False})
            continue
        m = metrics(rows)
        cands.append({
            "order": "–".join(seq), "source": "枚举", "feasible": True,
            "weighted_tardiness": m["weighted_tardiness"],
            "changes": len(changes(baseline, rows)),
            "makespan": m["makespan"], "makespan_hhmm": m["makespan_hhmm"],
            "u_end_hhmm": m["per_job"]["U"]["end_hhmm"],
            "rows": rows,
        })
    # A 式解（保留原计划的可行对照）也必须进入比较池
    a_like = solve(["U"], [r for r in mark_event_state(baseline, FREEZE_AT)], freeze_at=FREEZE_AT)
    if a_like is not None:
        m = metrics(a_like)
        cands.append({
            "order": "保留原计划", "source": "A 式解（对照）", "feasible": True,
            "weighted_tardiness": m["weighted_tardiness"],
            "changes": len(changes(baseline, a_like)),
            "makespan": m["makespan"], "makespan_hhmm": m["makespan_hhmm"],
            "u_end_hhmm": m["per_job"]["U"]["end_hhmm"],
            "rows": a_like,
        })
    feasible = [c for c in cands if c["feasible"]]
    # 比较键：加权延期 → 变动数 → 全部完工 → 订单次序
    feasible.sort(key=lambda c: (c["weighted_tardiness"], c["changes"],
                                 c["makespan"], c["order"]))
    return feasible[0], cands


# ---------------------------------------------------------------- 8. 独立对照实验（3.5 节）

def worker_control():
    """单工序、无竞争、无替代铣工，仅改 P2 可用窗口。"""
    out = []
    for label, p2_from in (("对照 1 · P2 于 10:40 可用", CONTROL_AT),
                           ("对照 2 · P2 于 10:55 可用", CONTROL_DELAY)):
        busy = {"M1": [(40, CONTROL_AT)], "P2": [(40, p2_from)]}
        got = _search(CONTROL_AT, DAY, 30, "铣", busy)
        assert got, label + " 不可行"
        start, m, p = got
        out.append({"label": label, "machine": m, "worker": p,
                    "start": start, "start_hhmm": hhmm(start),
                    "end": start + 30, "end_hhmm": hhmm(start + 30),
                    "idle_min": start - CONTROL_AT})
    diff = out[1]["start"] - out[0]["start"]
    return {"groups": out, "start_diff_min": diff,
            "shared_function": "_search()：与主流程同一函数（设备空档与人员空档求交后取"
                               "满足长度的最早起点）；不经过 place_free() 的班次顺延循环，"
                               "也不参与订单次序与指标计算",
            "note": "单列，不计入主案例加权延期；不用于推断增人/增设备的投资收益。"}


# ---------------------------------------------------------------- 9. 权重扫描

def weight_sweep(baseline, cands):
    """在候选池（含 A 式解）上按不同 (U, J2) 权重重算，记录是否移动 J2。"""
    out = []
    for wu, wj2 in ((1, 4), (1, 2), (4, 2)):
        weights = {"J1": 1, "J2": wj2, "U": wu}
        scored = []
        for c in cands:
            if not c["feasible"]:
                continue
            m = metrics(c["rows"], weights)
            scored.append({"order": c["order"], "source": c["source"],
                           "weighted": m["weighted_tardiness"],
                           "changes": c["changes"], "makespan": c["makespan"]})
        scored.sort(key=lambda s: (s["weighted"], s["changes"], s["makespan"], s["order"]))
        best = scored[0]
        j2_moved = any(d.get("job") == "J2" for d in changes(
            baseline, next(c["rows"] for c in cands if c["order"] == best["order"]
                           and c["source"] == best["source"])))
        out.append({"w_U": wu, "w_J2": wj2, "ratio": wu / wj2,
                    "chosen_order": best["order"], "chosen_source": best["source"],
                    "weighted": best["weighted"], "changes": best["changes"],
                    "moved_J2": j2_moved,
                    "all": scored})
    return out


# ---------------------------------------------------------------- 10. 主流程

def run():
    baseline = build_baseline()
    base_metrics = metrics(baseline)

    a_rows = build_strategy_a(baseline)
    assert a_rows, "策略 A 不可行"
    a_m = metrics(a_rows)
    a_changes = changes(baseline, a_rows)

    best_b, b_cands = build_strategy_b(baseline)
    assert best_b, "策略 B 不可行"
    b_rows = best_b["rows"]
    b_m = metrics(b_rows)
    b_changes = changes(baseline, b_rows)
    assert b_m["weighted_tardiness"] <= a_m["weighted_tardiness"] + 1e-9, \
        "不变量被破坏：B 的加权延期高于 A"

    control = worker_control()
    sweep = weight_sweep(baseline, b_cands)
    bounds = boundary_cases()
    negs = negative_cases(baseline)

    frozen_rows = [dict(r, frozen=True) for r in baseline if r["start"] < FREEZE_AT]

    def rows_out(rows):
        return [{"job": r["job"], "seq": r["seq"], "kind": r["kind"], "min": r["min"],
                 "machine": r["machine"], "worker": r["worker"],
                 "start": r["start"], "start_hhmm": hhmm(r["start"]),
                 "end": r["end"], "end_hhmm": hhmm(r["end"]),
                 "frozen": bool(r.get("frozen", False)),
                 "held": bool(r.get("held", False)),
                 "hold_reason": r.get("hold_reason", "")} for r in rows]

    def clean(m):
        out = dict(m)
        out["ends_hhmm"] = {k: hhmm(v) for k, v in m["ends"].items()}
        out["wait"] = dict(m["wait"])
        out["processing"] = dict(m["processing"])
        return out

    result = {
        "meta": {
            "step": "第 02 步 急单插入实验（修订版：真实次班坐标 / 逐道路线校验 / frozen 定义）",
            "calendar": "首日 08:00 = 0，首日 16:00 = 480，次日 08:00 = 1440，"
                        "次日 16:00 = 1920；第 k 日班次窗口 = [k*1440, k*1440+480)",
            "shift": "单班 08:00—16:00，共 480 分钟，不可中断、不可跨班",
            "frozen_definition": FROZEN_DEF,
            "freeze_at": FREEZE_AT, "freeze_at_hhmm": hhmm(FREEZE_AT),
            "input_source": "《01-急单插入实验设计.md》修订版第 2 节（合成数据）",
            "weights": {k: v["w"] for k, v in ORDERS.items()},
        },
        "inputs": {
            "orders": {k: {"arrive": v["arrive"], "ready": v["ready"], "due": v["due"],
                           "due_hhmm": hhmm(v["due"]), "weight": v["w"],
                           "ops": [{"seq": s, "kind": kd, "min": d}
                                   for s, kd, d in ops_of(k)]}
                       for k, v in ORDERS.items()},
            "machines": MACHINES, "workers": WORKERS,
        },
        "baseline": {"rows": rows_out(baseline), "metrics": clean(base_metrics),
                     "changes": [], "added": 0,
                     "note": "事件前计划，frozen 一律 False（事件尚未发生）"},
        "strategy_a": {"rows": rows_out(a_rows), "metrics": clean(a_m),
                       "changes": a_changes, "added": added_count(baseline, a_rows),
                       "frozen": sorted(f"{r['job']}#{r['seq']}" for r in a_rows if r["frozen"]),
                       "held": sorted(f"{r['job']}#{r['seq']}" for r in a_rows if r.get("held")),
                       "detail": "五条原有工序原位保留，仅给 U 两道找空档；"
                                 "J1#10/J1#20 冻结，其余三道为策略保留（held）"},
        "strategy_b": {"rows": rows_out(b_rows), "metrics": clean(b_m),
                       "changes": b_changes, "added": added_count(baseline, b_rows),
                       "chosen": {"order": best_b["order"], "source": best_b["source"],
                                  "weighted_tardiness": best_b["weighted_tardiness"],
                                  "changes": best_b["changes"],
                                  "makespan_hhmm": best_b["makespan_hhmm"]},
                       "candidates": [{k: v for k, v in c.items() if k != "rows"}
                                      for c in b_cands],
                       "frozen": rows_out(frozen_rows)},
        "worker_control": control,
        "weight_sweep": sweep,
        "boundary_cases": bounds,
        "negative_cases": negs,
        "checks": {},
        "hand_calc": {
            "baseline": {"wait": "不适用", "tardiness": "不适用", "u_end": "不适用",
                         "j2_tardiness": 50, "weighted": 100, "on_time": "1/2",
                         "changes": "不适用", "added": 0, "makespan": "12:30"},
            "strategy_a": {"wait": 100, "tardiness": 95, "u_end": "12:35",
                           "j2_tardiness": 50, "weighted": 480, "on_time": "1/3",
                           "changes": 0, "added": 2, "makespan": "12:35"},
            "strategy_b": {"wait": 40, "tardiness": 35, "u_end": "11:35",
                           "j2_tardiness": 80, "weighted": 300, "on_time": "1/3",
                           "changes": 2, "added": 2, "makespan": "13:00"},
        },
    }

    checks = {
        "baseline": validate(baseline, None, None, jobs=("J1", "J2"), label="基准"),
        "strategy_a": validate(a_rows, [r for r in a_rows if r["frozen"]], FREEZE_AT,
                               label="策略A"),
        "strategy_b": validate(b_rows, frozen_rows, FREEZE_AT, label="策略B"),
    }
    # A 必须完全不动原有工序（held 只是标记，不改字段）
    checks["strategy_a_immutable"] = [] if not a_changes else \
        [f"策略A 原有工序发生变动：{a_changes}"]
    # B 的候选池须含 A 式解
    checks["strategy_b_pool_has_A"] = [] if any(
        c["source"].startswith("A 式解") for c in b_cands) else ["候选池缺少 A 式解"]
    checks["invariant_B_le_A"] = [] if b_m["weighted_tardiness"] <= a_m["weighted_tardiness"] else \
        ["B 的加权延期高于 A"]
    # frozen 标记一致性：A 与 B 同为 J1#10、J1#20，且 B 的冻结清单与对应行逐字段一致
    want = sorted(f"{r['job']}#{r['seq']}" for r in baseline if r["start"] < FREEZE_AT)
    a_set = sorted(f"{r['job']}#{r['seq']}" for r in a_rows if r["frozen"])
    b_set = sorted(f"{r['job']}#{r['seq']}" for r in b_rows if r["frozen"])
    frz = []
    if a_set != want:
        frz.append(f"策略A frozen 集合 {a_set} ≠ {want}")
    if b_set != want:
        frz.append(f"策略B frozen 集合 {b_set} ≠ {want}")
    now_b = {(r["job"], r["seq"]): r for r in b_rows}
    for f in frozen_rows:
        n = now_b.get((f["job"], f["seq"]), {})
        for field in ("machine", "worker", "start", "end"):
            if n.get(field) != f[field]:
                frz.append(f"策略B 冻结清单与行不一致：{f['job']}#{f['seq']} 的 {field}")
    a_held = sorted(f"{r['job']}#{r['seq']}" for r in a_rows if r.get("held"))
    if a_held != sorted(f"{r['job']}#{r['seq']}" for r in baseline
                        if r["start"] >= FREEZE_AT):
        frz.append(f"策略A held 集合 {a_held} 与未开工工序不符")
    checks["frozen_marking"] = frz
    checks["boundary_cases"] = boundary_checks(bounds)
    checks["negative_injections"] = [f"{c['case']} 未命中 {c['missing']} / 误报 {c['unexpected']}"
                                     for c in negs if not c["ok"]]
    # 手算对照
    hand = result["hand_calc"]
    diffs = []
    for name, m, ch, ad in (("strategy_a", a_m, len(a_changes), added_count(baseline, a_rows)),
                            ("strategy_b", b_m, len(b_changes), added_count(baseline, b_rows))):
        h = hand[name]
        if m["wait"]["U"] != h["wait"]:
            diffs.append(f"{name} U 等待 实测 {m['wait']['U']} ≠ 手算 {h['wait']}")
        if m["tardiness"]["U"] != h["tardiness"]:
            diffs.append(f"{name} U 延期 实测 {m['tardiness']['U']} ≠ 手算 {h['tardiness']}")
        if m["per_job"]["U"]["end_hhmm"] != h["u_end"]:
            diffs.append(f"{name} U 完工 实测 {m['per_job']['U']['end_hhmm']} ≠ 手算 {h['u_end']}")
        if m["tardiness"]["J2"] != h["j2_tardiness"]:
            diffs.append(f"{name} J2 延期 实测 {m['tardiness']['J2']} ≠ 手算 {h['j2_tardiness']}")
        if abs(m["weighted_tardiness"] - h["weighted"]) > 1e-9:
            diffs.append(f"{name} 加权延期 实测 {m['weighted_tardiness']} ≠ 手算 {h['weighted']}")
        if m["on_time"] != h["on_time"]:
            diffs.append(f"{name} 准时单数 实测 {m['on_time']} ≠ 手算 {h['on_time']}")
        if ch != h["changes"]:
            diffs.append(f"{name} 变动数 实测 {ch} ≠ 手算 {h['changes']}")
        if ad != h["added"]:
            diffs.append(f"{name} 新增数 实测 {ad} ≠ 手算 {h['added']}")
        if m["makespan_hhmm"] != h["makespan"]:
            diffs.append(f"{name} 全部完工 实测 {m['makespan_hhmm']} ≠ 手算 {h['makespan']}")
    if base_metrics["tardiness"]["J2"] != 50:
        diffs.append(f"基准 J2 延期 实测 {base_metrics['tardiness']['J2']} ≠ 手算 50")
    if base_metrics["weighted_tardiness"] != 100:
        diffs.append(f"基准加权延期 实测 {base_metrics['weighted_tardiness']} ≠ 手算 100")
    if base_metrics["makespan_hhmm"] != "12:30":
        diffs.append(f"基准全部完工 实测 {base_metrics['makespan_hhmm']} ≠ 手算 12:30")
    if control["start_diff_min"] != 15:
        diffs.append(f"人员对照差值 实测 {control['start_diff_min']} ≠ 手算 15")
    checks["hand_calc"] = diffs
    result["checks"] = checks
    result["checks_ok"] = all(not v for v in checks.values())

    result["utilization"] = {
        "baseline": utilization(baseline),
        "strategy_a": utilization(a_rows),
        "strategy_b": utilization(b_rows),
    }
    result["machine_load"] = {k: {m: v["load_min"] for m, v in util.items()}
                              for k, util in result["utilization"].items()}
    result["deltas"] = {
        "u_advance_vs_A_min": a_m["ends"]["U"] - b_m["ends"]["U"],
        "makespan_vs_A_min": b_m["makespan"] - a_m["makespan"],
        "makespan_vs_baseline_min": b_m["makespan"] - base_metrics["makespan"],
        "j2_extra_tardiness_vs_baseline_min":
            b_m["tardiness"]["J2"] - base_metrics["tardiness"]["J2"],
        "weighted_gain_vs_A": a_m["weighted_tardiness"] - b_m["weighted_tardiness"],
    }
    return result


def main() -> int:
    r1 = run()
    r2 = run()
    stable = json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    r1["repeatable"] = stable
    out = HERE / "results.json"
    out.write_text(json.dumps(r1, ensure_ascii=False, indent=1), encoding="utf-8")

    ok = r1["checks_ok"] and stable
    print("=" * 72)
    print("第 02 步 急单插入实验（修订版）")
    print("=" * 72)
    for name, key in (("基准", "baseline"), ("策略A", "strategy_a"), ("策略B", "strategy_b")):
        m = r1[key]["metrics"]
        print(f"{name}: 全部完工 {m['makespan_hhmm']}  加权延期 {m['weighted_tardiness']:.0f} "
              f" 准时 {m['on_time']}  变动 {len(r1[key]['changes'])}  新增 {r1[key]['added']}")
        for job in ("J1", "J2", "U"):
            pj = m["per_job"][job]
            print(f"    {job}: {pj['end_hhmm']:>10}  延期 {pj['tardiness']}  "
                  f"等待 {m['wait'].get(job, '—')}")
    print("-" * 72)
    print("B 选中：", r1["strategy_b"]["chosen"])
    print("B 冻结：", [f"{r['job']}#{r['seq']}" for r in r1["strategy_b"]["frozen"]])
    print("A frozen：", r1["strategy_a"]["frozen"], " A held：", r1["strategy_a"]["held"])
    print("-" * 72)
    print("班次边界用例：")
    for c in r1["boundary_cases"]:
        g = c["got"]
        desc = "不可排" if g is None else f"{g['start_hhmm']}—{g['end_hhmm']}"
        print(f"    {c['case']:<28} 预期 {c['expect']}")
        print(f"    {'':<28} 实测 {desc}"
              + (f"  原因 {c['reason']}" if c.get("reason") else "")
              + (f"  班次校验 {'通过' if not c.get('shift_problems') else c['shift_problems']}"
                 if "shift_problems" in c else ""))
    print("-" * 72)
    print("负例注入：")
    for c in r1["negative_cases"]:
        print(f"    {c['case']:<40} {'命中' if c['ok'] else '未命中'}"
              f"  问题 {len(c['problems'])} 条")
        for p in c["problems"]:
            print(f"        - {p}")
    print("-" * 72)
    print("人员对照：", [(g["label"], g["start_hhmm"]) for g in r1["worker_control"]["groups"]],
          "差值", r1["worker_control"]["start_diff_min"], "分钟")
    print("权重扫描：")
    for s in r1["weight_sweep"]:
        print(f"    w_U/w_J2 = {s['w_U']}/{s['w_J2']} = {s['ratio']:.2f} → "
              f"选 {s['chosen_order']}（{s['chosen_source']}）加权 {s['weighted']:.0f} "
              f"移动J2={s['moved_J2']}")
    print("-" * 72)
    print("设备占用（分钟/480）：", {k: {m: v["load_min"] for m, v in u.items()}
                                   for k, u in r1["utilization"].items()})
    print("差值：", r1["deltas"])
    print("-" * 72)
    bad = {k: v for k, v in r1["checks"].items() if v}
    print("校验：", "全部通过" if not bad else bad)
    print("两次运行一致：", stable)
    print("输出：", out)
    print("=" * 72)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())