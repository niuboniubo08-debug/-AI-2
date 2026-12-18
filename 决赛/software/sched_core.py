# -*- coding: utf-8 -*-
"""急单排程内核（决赛第 1 步）

纯计算模块：接收一份「车间快照」（订单/路线/设备/人员/班次/事件时刻/原计划），
用 OR-Tools CP-SAT 求一份逐工序分配，返回求解状态与工序行。

本文件不 import 初赛 experiment.py，也不含任何样例常量：
工单号、人数、时长、设备、班次窗口、事件时刻全部来自 snapshot 参数。
样例适配与 A/B 对照在 run_step1.py 里通过调用初赛函数完成。

建模要点（对照 Google flexible_job_shop_sat 示例与 PyJobShop 的加工方式概念）：
- 每道工序一个起始变量 start，时长 dur 来自快照，end = start + dur。
- 每道工序对「合格设备」和「合格人员」各建一组可选区间（optional interval），
  组内 presence 之和 = 1：即一种加工方式 = 一台设备 + 一名人员。
- 设备与人员两侧的区间共用同一 start/dur，因此同时占用、同时释放（不可拆分）。
- 设备与人员各自 AddNoOverlap；同工单按工序顺序加前后序约束。
- 班次：每道工序必须整段落在某一个班次窗口 [k*span, k*span+day) 内，
  用「择一窗口」布尔量 + 条件约束表达，等价于不可跨班、不可中断。
- 资源日历（可选 availability）：工序还须整段落在所选设备的某个可用区间**和**
  所选人员的某个可用区间内。实现为「设备区间 × 人员区间」组合布尔量，
  组合为真时把 start/end 压进两条区间的交集；组合全为空即不可行。
  缺省（无 availability 字段）时沿用上面的全局班次行为，与第 01 步完全一致。
- 冻结：事件时刻前已开工的工序固定设备、人员、起止；其余工序 start >= event_at。
- 目标：一阶段最小化总加权延期；二阶段锁定首要目标，再依次压
  原工序变动数与全部完工时刻。求解状态原样返回，最优性表述据此生成。

快照可选字段
------------
    "availability": {
        "machines": {"M1": [[0, 120], [1440, 1800]]},
        "workers":  {"W1": [[0, 240], [1440, 1680]]}
    }

半开区间 [开始分钟, 结束分钟)，坐标同全局时间轴（首日 08:00 = 0）。
给出该字段时，设备与人员都必须显式列出可用区间；未列出的资源视为无可用时段，
不会回退到「全天可用」。区间须为整数、落在 [0, days*span) 内、两两不重叠、
且结束晚于开始，否则快照校验直接报错。
"""

from __future__ import annotations

from ortools.sat.python import cp_model

STATUS_ZH = {
    "OPTIMAL": "最优",
    "FEASIBLE": "可行（时限内未证明最优）",
    "INFEASIBLE": "不可行",
    "MODEL_INVALID": "模型非法",
    "UNKNOWN": "未知",
}


# ------------------------------------------------------------------ 快照工具

def ops_of(snapshot: dict, job: str) -> list:
    """快照里某工单的工序表 [(seq, kind, minutes)]。"""
    return [(int(o["seq"]), o["kind"], int(o["min"]))
            for o in snapshot["orders"][job]["ops"]]


def hhmm(snapshot: dict, m: int) -> str:
    """日历分钟 -> 可读时刻（与初赛同一坐标：首日 08:00 = 0）。"""
    span = snapshot["shift"]["span"]
    day, rem = divmod(int(m), span)
    h, mi = divmod(8 * 60 + rem, 60)
    if day == 0:
        return f"{h:02d}:{mi:02d}"
    if day == 1:
        return f"次日 {h:02d}:{mi:02d}"
    return f"第{day + 1}日 {h:02d}:{mi:02d}"


def shift_window(snapshot: dict, day_index: int):
    span = snapshot["shift"]["span"]
    return day_index * span, day_index * span + snapshot["shift"]["day"]


def eligible(snapshot: dict, kind: str):
    machines = sorted(snapshot["machines"].get(kind, []))
    workers = sorted(p for p, kinds in snapshot["workers"].items() if kind in kinds)
    return machines, workers


# ------------------------------------------------------------------ 资源日历

AVAIL = "availability"
SIDE_ZH = {"machines": "设备", "workers": "人员"}


def has_availability(snapshot: dict) -> bool:
    return snapshot.get(AVAIL) is not None


def windows(snapshot: dict, side: str, name: str):
    """某资源的可用区间列表；未提供 availability 时返回 None；未列出返回 []。"""
    raw = snapshot.get(AVAIL)
    if raw is None:
        return None
    bucket = (raw or {}).get(side) or {}
    try:
        return [(int(a), int(b)) for a, b in (bucket.get(name) or [])]
    except (TypeError, ValueError):
        return []


def resource_names(snapshot: dict, side: str):
    if side == "machines":
        return {m for names in snapshot["machines"].values() for m in names}
    return set(snapshot["workers"])


def _avail_problems(snapshot: dict, horizon: int) -> list:
    """资源日历的输入错误：结构、未知资源、空区间、边界、重叠、非整数。"""
    problems = []
    raw = snapshot.get(AVAIL)
    if raw is None:
        return problems
    if not isinstance(raw, dict):
        return [f"{AVAIL} 必须是对象（含 machines / workers）"]
    extra = [k for k in raw if k not in ("machines", "workers")]
    if extra:
        problems.append(f"{AVAIL} 含未知子字段 {extra}，只接受 machines / workers")
    for side in ("machines", "workers"):
        bucket = raw.get(side, {})
        if bucket is None:
            continue
        if not isinstance(bucket, dict):
            problems.append(f"{AVAIL}.{side} 必须是 {{资源名: [[开始, 结束], ...]}}")
            continue
        legal = resource_names(snapshot, side)
        for name, wins in bucket.items():
            where = f"{AVAIL}.{side}.{name}"
            if name not in legal:
                problems.append(f"{where} 不是快照中的{SIDE_ZH[side]}，无法绑定可用时段")
            if not isinstance(wins, (list, tuple)) or len(wins) == 0:
                problems.append(f"{where} 为空区间：给出 {AVAIL} 后每项资源至少要有一个可用区间")
                continue
            last_end = None
            for i, item in enumerate(wins):
                if not isinstance(item, (list, tuple)) or len(item) != 2:
                    problems.append(f"{where}[{i}] 不是 [开始, 结束] 二元组")
                    continue
                a, b = item
                if isinstance(a, bool) or isinstance(b, bool) or \
                        not isinstance(a, int) or not isinstance(b, int):
                    problems.append(f"{where}[{i}] 边界必须为整数分钟：{a!r}, {b!r}")
                    continue
                if b <= a:
                    problems.append(f"{where}[{i}] 结束 {b} 不晚于开始 {a}")
                    continue
                if a < 0 or b > horizon:
                    problems.append(f"{where}[{i}] [{a}, {b}) 超出排程窗口 [0, {horizon})")
                if last_end is not None and a < last_end:
                    problems.append(f"{where}[{i}] [{a}, {b}) 与前一区间重叠（前段止于 {last_end}）")
                last_end = max(last_end or 0, b)
    return problems


def check_snapshot(snapshot: dict) -> list:
    """快照自检：结构、路线时长与班次容量、资源能力。"""
    problems = []
    for key in ("orders", "machines", "workers", "shift", "event_at"):
        if key not in snapshot:
            problems.append(f"快照缺少字段 {key}")
    if problems:
        return problems
    day = int(snapshot["shift"]["day"])
    if int(snapshot["shift"]["days"]) < 1:
        problems.append("班次窗口数必须 >= 1")
    for job, od in snapshot["orders"].items():
        for field in ("arrive", "ready", "due", "weight", "ops"):
            if field not in od:
                problems.append(f"{job} 缺少字段 {field}")
        if not od.get("ops"):
            problems.append(f"{job} 没有工序")
            continue
        seqs = [int(o["seq"]) for o in od["ops"]]
        if len(set(seqs)) != len(seqs):
            problems.append(f"{job} 工序号重复 {seqs}")
        for o in od["ops"]:
            dur = int(o["min"])
            if dur <= 0:
                problems.append(f"{job}#{o['seq']} 时长 {dur} <= 0")
            elif dur > day:
                problems.append(f"{job}#{o['seq']} 时长 {dur} > 单班容量 {day}，"
                                f"不可中断工序无法排入")
            ms, ws = eligible(snapshot, o["kind"])
            if not ms:
                problems.append(f"{job}#{o['seq']} 工序类型 {o['kind']} 无可用设备")
            if not ws:
                problems.append(f"{job}#{o['seq']} 工序类型 {o['kind']} 无合格人员")
    problems.extend(_avail_problems(snapshot, int(snapshot["shift"]["days"]) * int(snapshot["shift"]["span"])))
    return problems


# ------------------------------------------------------------------ 建模

def _build(snapshot, frozen_rows=None, change_basis=None, stage=1, fixed_weighted=None):
    """构建 CP-SAT 模型。

    stage=1：最小化总加权延期。
    stage=2：把加权延期锁到 fixed_weighted，再最小化
             (原工序变动数 × (horizon+1) + 全部完工时刻)。
    change_basis：原计划行（用于判定「原工序变动」），缺省取 frozen_rows。
    """
    day = int(snapshot["shift"]["day"])
    span = int(snapshot["shift"]["span"])
    days = int(snapshot["shift"]["days"])
    horizon = days * span
    event_at = int(snapshot["event_at"])

    frozen = {(f["job"], int(f["seq"])): f for f in (frozen_rows or [])}
    basis = {(r["job"], int(r["seq"])): r
             for r in (change_basis if change_basis is not None else (frozen_rows or []))}

    model = cp_model.CpModel()
    ops: dict = {}
    machine_iv: dict = {}
    worker_iv: dict = {}
    job_ends: dict = {}

    for job, od in snapshot["orders"].items():
        release = max(int(od["arrive"]), int(od["ready"]), event_at)
        ends = []
        for seq, kind, dur in ops_of(snapshot, job):
            tag = f"{job}_{seq}"
            f = frozen.get((job, seq))
            if f is not None:
                lo = hi = int(f["start"])
            else:
                lo = min(max(release, 0), horizon - dur)
                hi = horizon - dur
                if lo > hi:
                    model.AddBoolOr([])          # 窗口装不下：模型直接判不可行
                    lo = hi = 0
            start = model.NewIntVar(lo, hi, f"start_{tag}")
            end = model.NewIntVar(lo + dur, hi + dur, f"end_{tag}")

            # 班次：整段落在某一个窗口内（窗口数 × 择一）
            win_flags = []
            for d in range(days):
                lo_d, hi_d = shift_window(snapshot, d)
                if hi_d - lo_d < dur:
                    continue
                ok = model.NewBoolVar(f"win{d}_{tag}")
                model.Add(start >= lo_d).OnlyEnforceIf(ok)
                model.Add(end <= hi_d).OnlyEnforceIf(ok)
                win_flags.append(ok)
            model.AddExactlyOne(win_flags)

            ms, ws = eligible(snapshot, kind)
            mach = {}
            for m in ms:
                b = model.NewBoolVar(f"m_{tag}_{m}")
                mach[m] = b
                machine_iv.setdefault(m, []).append(
                    model.NewOptionalIntervalVar(start, dur, end, b, f"miv_{tag}_{m}"))
            work = {}
            for p in ws:
                b = model.NewBoolVar(f"w_{tag}_{p}")
                work[p] = b
                worker_iv.setdefault(p, []).append(
                    model.NewOptionalIntervalVar(start, dur, end, b, f"wiv_{tag}_{p}"))

            if f is not None:
                model.Add(start == int(f["start"]))
                model.Add(end == int(f["end"]))
                for m, b in mach.items():
                    model.Add(b == 1 if m == f["machine"] else b == 0)
                for p, b in work.items():
                    model.Add(b == 1 if p == f["worker"] else b == 0)
            else:
                model.AddExactlyOne(list(mach.values()))
                model.AddExactlyOne(list(work.values()))
                model.Add(start >= release)

            # 资源日历：工序须整段落在「所选设备的一个可用区间」∩「所选人员的一个可用区间」内
            if has_availability(snapshot):
                pairs = ([(f["machine"], f["worker"])] if f is not None
                         else [(m, p) for m in ms for p in ws])
                sels = []
                for m, p in pairs:
                    for a1, b1 in (windows(snapshot, "machines", m) or []):
                        for a2, b2 in (windows(snapshot, "workers", p) or []):
                            lo_c, hi_c = max(a1, a2), min(b1, b2)
                            if hi_c - lo_c < dur:      # 交集装不下整段，跳过该组合
                                continue
                            cv = model.NewBoolVar(f"cal_{tag}_{m}_{p}_{lo_c}")
                            model.Add(start >= lo_c).OnlyEnforceIf(cv)
                            model.Add(end <= hi_c).OnlyEnforceIf(cv)
                            if m in mach:
                                model.Add(mach[m] == 1).OnlyEnforceIf(cv)
                            if p in work:
                                model.Add(work[p] == 1).OnlyEnforceIf(cv)
                            sels.append(cv)
                model.AddBoolOr(sels)      # 无组合 => 空子句 => 不可行（不伪造结果）

            ops[(job, seq)] = {"start": start, "end": end, "dur": dur,
                               "kind": kind, "mach": mach, "work": work,
                               "frozen": f is not None}
            ends.append(end)
        # 前后序按工序表顺序（上面的循环已按 ops 顺序收集 ends）
        seq_list = [int(o["seq"]) for o in od["ops"]]
        for i in range(len(seq_list) - 1):
            model.Add(ops[(job, seq_list[i])]["end"] <= ops[(job, seq_list[i + 1])]["start"])
        job_ends[job] = ends

    for ivs in machine_iv.values():
        model.AddNoOverlap(ivs)
    for ivs in worker_iv.values():
        model.AddNoOverlap(ivs)

    # 延期
    weighted = 0
    for job, od in snapshot["orders"].items():
        t = model.NewIntVar(0, horizon, f"tardy_{job}")
        model.Add(t >= job_ends[job][-1] - int(od["due"]))
        weighted = weighted + int(od["weight"]) * t

    all_ends = [e for ends in job_ends.values() for e in ends]
    makespan = model.NewIntVar(0, horizon, "makespan")
    model.AddMaxEquality(makespan, all_ends or [model.NewConstant(0)])

    meta = {"weighted": weighted, "makespan": makespan, "n_changed": None, "changed": []}

    if stage == 1:
        model.Minimize(weighted)
    else:
        model.Add(weighted == int(fixed_weighted))
        changed_terms = []
        for (job, seq), v in ops.items():
            if v["frozen"]:
                continue
            b = basis.get((job, seq))
            if b is None:
                continue
            diff = []
            if b.get("machine") in v["mach"]:
                nb = model.NewBoolVar(f"mc_{job}_{seq}")
                model.Add(v["mach"][b["machine"]] == 0).OnlyEnforceIf(nb)
                model.Add(v["mach"][b["machine"]] == 1).OnlyEnforceIf(nb.Not())
                diff.append(nb)
            else:
                diff.append(model.NewConstant(1))
            if b.get("worker") in v["work"]:
                nb = model.NewBoolVar(f"wc_{job}_{seq}")
                model.Add(v["work"][b["worker"]] == 0).OnlyEnforceIf(nb)
                model.Add(v["work"][b["worker"]] == 1).OnlyEnforceIf(nb.Not())
                diff.append(nb)
            else:
                diff.append(model.NewConstant(1))
            for field in ("start", "end"):
                nb = model.NewBoolVar(f"{field}c_{job}_{seq}")
                model.Add(v[field] != int(b[field])).OnlyEnforceIf(nb)
                model.Add(v[field] == int(b[field])).OnlyEnforceIf(nb.Not())
                diff.append(nb)
            ch = model.NewBoolVar(f"chg_{job}_{seq}")
            model.AddMaxEquality(ch, diff)
            changed_terms.append(ch)
        n_changed = sum(changed_terms) if changed_terms else model.NewConstant(0)
        meta["n_changed"] = n_changed
        meta["changed"] = changed_terms
        big = horizon + 1
        model.Minimize(big * n_changed + makespan)

    return model, ops, meta


def _extract(snapshot, solver, ops, frozen_keys) -> list:
    rows = []
    for (job, seq), v in ops.items():
        start = solver.Value(v["start"])
        dur = v["dur"]
        m = next((mm for mm, b in v["mach"].items() if solver.BooleanValue(b)), "")
        p = next((pp for pp, b in v["work"].items() if solver.BooleanValue(b)), "")
        rows.append({
            "job": job, "seq": seq, "kind": v["kind"], "min": dur,
            "machine": m, "worker": p,
            "start": start, "start_hhmm": hhmm(snapshot, start),
            "end": start + dur, "end_hhmm": hhmm(snapshot, start + dur),
            "frozen": (job, seq) in frozen_keys,
            "held": False, "hold_reason": "",
        })
    rows.sort(key=lambda r: (r["start"], r["job"], r["seq"]))
    return rows


# ------------------------------------------------------------------ 求解入口

def solve(snapshot: dict, frozen_rows=None, change_basis=None,
          time_limit: float = 30.0, stage2_time_limit: float = 10.0,
          seed: int = 0, workers: int = 1) -> dict:
    """接收快照 -> {status, rows, objective, ...}。求解函数不依赖任何样例常量。

    frozen_rows：事件时刻前已开工的原计划行（设备/人员/起止固定）。
    change_basis：原计划全部行（用于二阶段统计「原工序变动数」），缺省同 frozen_rows。
    """
    snap_problems = check_snapshot(snapshot)
    if snap_problems:
        return {"status": "MODEL_INVALID", "status_zh": STATUS_ZH["MODEL_INVALID"],
                "problems": snap_problems, "rows": [], "stages": [],
                "optimal_proven": False, "objective": None, "weighted_tardiness": None}

    frozen_keys = {(f["job"], int(f["seq"])) for f in (frozen_rows or [])}
    stages = []

    model, ops, meta = _build(snapshot, frozen_rows, change_basis, stage=1)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit)
    solver.parameters.num_search_workers = int(workers)
    solver.parameters.random_seed = int(seed)
    status = solver.Solve(model)
    name = solver.StatusName(status)
    stage1 = {"stage": 1, "objective": "总加权延期（最小化）",
              "status": name, "status_zh": STATUS_ZH.get(name, name),
              "wall_s": round(solver.WallTime(), 3),
              "best_bound": None, "weighted_tardiness": None}
    stages.append(stage1)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        stage1["note"] = "无可行解：班次/资源/冻结/前后序在该窗口内不可同时满足"
        return {"status": name, "status_zh": STATUS_ZH.get(name, name),
                "objective": None, "weighted_tardiness": None,
                "rows": [], "stages": stages, "optimal_proven": False}

    w1 = int(round(solver.ObjectiveValue()))
    stage1["weighted_tardiness"] = w1
    stage1["best_bound"] = round(solver.BestObjectiveBound(), 3)

    rows = _extract(snapshot, solver, ops, frozen_keys)
    best = {"rows": rows, "changed": None,
            "makespan": max(r["end"] for r in rows)}

    model2, ops2, meta2 = _build(snapshot, frozen_rows, change_basis,
                                 stage=2, fixed_weighted=w1)
    solver2 = cp_model.CpSolver()
    solver2.parameters.max_time_in_seconds = float(stage2_time_limit)
    solver2.parameters.num_search_workers = int(workers)
    solver2.parameters.random_seed = int(seed)
    st2 = solver2.Solve(model2)
    name2 = solver2.StatusName(st2)
    stage2 = {"stage": 2,
              "objective": f"原工序变动数 → 全部完工时刻（加权延期锁定 {w1}）",
              "status": name2, "status_zh": STATUS_ZH.get(name2, name2),
              "wall_s": round(solver2.WallTime(), 3),
              "n_changed": None, "makespan": None}
    stages.append(stage2)
    if st2 in (cp_model.OPTIMAL, cp_model.FEASIBLE) and meta2["n_changed"] is not None:
        rows2 = _extract(snapshot, solver2, ops2, frozen_keys)
        stage2["n_changed"] = int(solver2.Value(meta2["n_changed"]))
        stage2["makespan"] = int(solver2.Value(meta2["makespan"]))
        best = {"rows": rows2, "changed": stage2["n_changed"],
                "makespan": stage2["makespan"]}

    optimal = (name == "OPTIMAL" and name2 == "OPTIMAL")
    total_s = stage1["wall_s"] + stage2["wall_s"]
    if optimal:
        statement = (f"CP-SAT 在 {total_s:.2f} 秒内证明最优：总加权延期 {w1} 为全局最优；"
                     f"在该首要目标下，原工序变动 {best['changed']}、"
                     f"全部完工 {hhmm(snapshot, best['makespan'])} 为次优目标最优。")
    elif name == "OPTIMAL":
        statement = (f"第一阶段证明总加权延期 {w1} 为全局最优；第二阶段{stage2['status_zh']}，"
                     f"给出变动 {best['changed']}、全部完工 "
                     f"{hhmm(snapshot, best['makespan'])} 的解，该层次未证明最优。")
    else:
        statement = (f"时限 {time_limit:.0f} 秒内找到可行解（{stage1['status_zh']}），"
                     f"总加权延期 {w1} 为指导值、未证明最优；"
                     f"当前解 原工序变动 {best['changed']}、"
                     f"全部完工 {hhmm(snapshot, best['makespan'])}。")

    return {
        "status": name, "status_zh": STATUS_ZH.get(name, name),
        "optimal_proven": optimal,
        "objective": w1, "weighted_tardiness": w1,
        "n_changed": best["changed"], "makespan": best["makespan"],
        "makespan_hhmm": hhmm(snapshot, best["makespan"]),
        "rows": best["rows"], "stages": stages,
        "optimality_statement": statement,
    }


# ------------------------------------------------------------------ 指标与变动

def metrics(snapshot: dict, rows, weights=None) -> dict:
    """与初赛 metrics 同口径：按工单末道完工计算延期，加权求和。"""
    weights = weights or {j: int(o["weight"]) for j, o in snapshot["orders"].items()}
    per_job, ends, late, total = {}, {}, {}, 0.0
    for job, od in snapshot["orders"].items():
        mine = [r for r in rows if r["job"] == job]
        end = max((r["end"] for r in mine), default=None)
        if end is None:
            per_job[job] = {"end": None, "end_hhmm": "不适用",
                            "tardiness": None, "on_time": None}
            continue
        td = max(0, end - int(od["due"]))
        ends[job], late[job] = end, td
        total += td * weights[job]
        per_job[job] = {"end": end, "end_hhmm": hhmm(snapshot, end),
                        "due": int(od["due"]), "due_hhmm": hhmm(snapshot, int(od["due"])),
                        "tardiness": td, "weight": weights[job], "on_time": td == 0}
    placed = [j for j in snapshot["orders"] if per_job[j]["end"] is not None]
    first = {j: min(r["start"] for r in rows if r["job"] == j) for j in placed}
    wait = {j: first[j] - max(int(snapshot["orders"][j]["arrive"]),
                              int(snapshot["orders"][j]["ready"])) for j in placed}
    proc = {j: sum(r["min"] for r in rows if r["job"] == j) for j in placed}
    ontime_n = sum(1 for j in placed if late[j] == 0)
    return {
        "per_job": per_job,
        "ends": ends, "tardiness": late,
        "weighted_tardiness": total,
        "on_time": f"{ontime_n}/{len(placed)}",
        "on_time_num": ontime_n, "on_time_den": len(placed),
        "first_start": first, "wait": wait, "processing": proc,
        "makespan": max(ends.values()) if ends else None,
        "makespan_hhmm": hhmm(snapshot, max(ends.values())) if ends else "不适用",
    }


def changes(snapshot: dict, base_rows, rows) -> list:
    """以基线为参照，统计设备/人员/开始/结束任一变化的原有工序（同初赛口径）。"""
    base = {(r["job"], int(r["seq"])): r for r in base_rows}
    now = {(r["job"], int(r["seq"])): r for r in rows}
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
    base = {(r["job"], int(r["seq"])) for r in base_rows}
    return sum(1 for r in rows if (r["job"], int(r["seq"])) not in base)


# ------------------------------------------------------------------ 独立校验

def validate(snapshot: dict, rows, frozen_rows=None, label: str = "") -> list:
    """快照驱动的独立校验（不读样例常量）：路线、资源、班次、互斥、前后序、冻结。"""
    problems = []
    day = int(snapshot["shift"]["day"])
    span = int(snapshot["shift"]["span"])
    days = int(snapshot["shift"]["days"])
    event_at = int(snapshot["event_at"])
    frozen = {(f["job"], int(f["seq"])): f for f in (frozen_rows or [])}

    seen = {}
    for r in rows:
        key = (r["job"], int(r["seq"]))
        if key in seen:
            problems.append(f"{label} 工序号重复：{key[0]}#{key[1]}")
        seen[key] = r
        if r["job"] not in snapshot["orders"]:
            problems.append(f"{label} 未知工单 {r['job']}")

    for job, od in snapshot["orders"].items():
        exp = {seq: (kind, dur) for seq, kind, dur in ops_of(snapshot, job)}
        got = {int(r["seq"]): r for r in rows if r["job"] == job}
        for seq, (kind, dur) in exp.items():
            if seq not in got:
                problems.append(f"{label} {job} 缺工序 #{seq}（{kind} {dur} 分钟）")
        for seq in sorted(got):
            r = got[seq]
            if seq not in exp:
                problems.append(f"{label} {job} 多余工序号 #{seq}")
                continue
            kind, dur = exp[seq]
            if r["kind"] != kind:
                problems.append(f"{label} {job}#{seq} 工序类型 {r['kind']} ≠ 路线 {kind}")
            if int(r["min"]) != dur:
                problems.append(f"{label} {job}#{seq} 规定 {r['min']} ≠ 路线 {dur} 分钟")
            if r["end"] - r["start"] != dur:
                problems.append(f"{label} {job}#{seq} 实际占用 {r['end'] - r['start']} "
                                f"≠ 路线 {dur} 分钟")
            if r["machine"] not in snapshot["machines"].get(kind, []):
                problems.append(f"{label} {r['machine']} 不能做 {kind}")
            if kind not in snapshot["workers"].get(r["worker"], []):
                problems.append(f"{label} {r['worker']} 不具备 {kind} 技能")
            if r["start"] < max(int(od["arrive"]), int(od["ready"])):
                problems.append(f"{label} {job}#{seq} 早于到达/齐套开工")
            if not any(lo <= r["start"] and r["end"] <= lo + day
                       for lo in (span * d for d in range(days))):
                problems.append(f"{label} {job}#{seq} 越出班次："
                                f"[{hhmm(snapshot, r['start'])},{hhmm(snapshot, r['end'])}]")
            if has_availability(snapshot):
                tag = "冻结工序" if r.get("frozen") else "工序"
                for side, res in (("machines", r["machine"]), ("workers", r["worker"])):
                    wins = windows(snapshot, side, res)
                    if not wins:
                        problems.append(f"{label} {tag} {job}#{seq} 的{SIDE_ZH[side]} {res} "
                                        f"未列出可用时段（给出 {AVAIL} 后视为无可用）")
                    elif not any(a <= r["start"] and r["end"] <= b for a, b in wins):
                        problems.append(
                            f"{label} {tag} {job}#{seq} 落在{SIDE_ZH[side]} {res} 不可用时段："
                            f"占用 [{hhmm(snapshot, r['start'])},{hhmm(snapshot, r['end'])}]，"
                            f"可用 " + "、".join(f"[{hhmm(snapshot, a)},{hhmm(snapshot, b)}]"
                                                for a, b in wins))
        mine = sorted(got.values(), key=lambda r: int(r["seq"]))
        for a, b in zip(mine, mine[1:]):
            if b["start"] < a["end"]:
                problems.append(f"{label} {job} 前后序：#%d 未完 #%d 已开"
                                % (int(a["seq"]), int(b["seq"])))

    for res in {r["machine"] for r in rows} | {r["worker"] for r in rows}:
        mine = sorted([r for r in rows if res in (r["machine"], r["worker"])],
                      key=lambda r: r["start"])
        for a, b in zip(mine, mine[1:]):
            if b["start"] < a["end"]:
                problems.append(f"{label} 资源 {res} 重叠：{a['job']}#{a['seq']} 与 "
                                f"{b['job']}#{b['seq']}")

    now = {(r["job"], int(r["seq"])): r for r in rows}
    for key, f in frozen.items():
        n = now.get(key)
        if n is None:
            problems.append(f"{label} 冻结工序 {key[0]}#{key[1]} 丢失")
            continue
        for field in ("machine", "worker", "start", "end"):
            if n[field] != f[field]:
                problems.append(f"{label} 冻结工序 {key[0]}#{key[1]} 的 {field} 被改动")
        if not n.get("frozen"):
            problems.append(f"{label} 冻结工序 {key[0]}#{key[1]} 缺少 frozen 标记")
    for r in rows:
        key = (r["job"], int(r["seq"]))
        if key in frozen:
            if not r.get("frozen"):
                problems.append(f"{label} {key[0]}#{key[1]} 应标记 frozen")
            continue
        if r.get("frozen"):
            problems.append(f"{label} {key[0]}#{key[1]} 非冻结工序误标 frozen")
        if r["start"] < event_at:
            problems.append(f"{label} 新排/重排 {key[0]}#{key[1]} 早于事件时刻"
                            f"（{hhmm(snapshot, event_at)}）")
    return problems