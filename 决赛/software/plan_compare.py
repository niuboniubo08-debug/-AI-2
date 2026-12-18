# -*- coding: utf-8 -*-
r"""方案求解与对比的可复用函数（决赛第 08a 步）

职责：把「同一快照 + 冻结行」的求解、独立校验、交期对比、变动明细与负荷对照
收敛成几个函数，案例常量放在 run_step08a.py，本文件不含任何工单号/时长常量。

对外接口
    solve_plan(snapshot, frozen_rows, change_basis) -> sc.solve 结果
    plan_state(snapshot, result, frozen_rows)       -> {usable, status, problems}
    plan_metrics(snapshot, rows)                    -> 逐单交期与汇总
    load_usage(snapshot, rows, machines)            -> 首班设备占用
    compare(base, cand)                             -> 三组对比结构

只有「状态 OPTIMAL/FEASIBLE 且 validate(含冻结行) 无问题」的方案才允许出指标；
否则 usable=False 并给出具体原因，差值为 None，不补 0。
"""

from __future__ import annotations

import copy

import resource_load as rl
import sched_core as sc

DEFAULT_SOLVER = {"workers": 1, "seed": 0, "time_limit": 30.0, "stage2_time_limit": 10.0}
OK_STATES = ("OPTIMAL", "FEASIBLE")


def solve_plan(snapshot: dict, frozen_rows=None, change_basis=None, **kw) -> dict:
    """统一求解入口：默认 workers=1、seed=0，便于三组方案复现。"""
    params = dict(DEFAULT_SOLVER)
    params.update(kw)
    return sc.solve(snapshot, frozen_rows=frozen_rows, change_basis=change_basis, **params)


def plan_state(snapshot: dict, result: dict, frozen_rows=None, label: str = "") -> dict:
    """方案是否可用：求解状态 + 独立校验（含冻结行）。"""
    rows = result.get("rows") or []
    problems = sc.validate(snapshot, rows, frozen_rows=frozen_rows, label=label) if rows else []
    usable = result.get("status") in OK_STATES and bool(rows) and not problems
    if not usable:
        if result.get("status") not in OK_STATES:
            reason = f"求解状态 {result.get('status')}（{result.get('status_zh')}）"
        elif not rows:
            reason = "无工序行"
        else:
            reason = "独立校验未通过：" + "；".join(problems)
    else:
        reason = ""
    return {"usable": usable, "status": result.get("status"),
            "status_zh": result.get("status_zh"),
            "optimal_proven": result.get("optimal_proven", False),
            "problems": problems, "reason": reason, "row_count": len(rows)}


def plan_metrics(snapshot: dict, rows) -> dict:
    """逐单交期 + 汇总（口径同 sched_core.metrics：末道工序完工）。"""
    m = sc.metrics(snapshot, rows)
    per_job = {}
    for job, info in m["per_job"].items():
        per_job[job] = {
            "due": info["due"], "due_hhmm": info["due_hhmm"],
            "end": info["end"], "end_hhmm": info["end_hhmm"],
            "tardiness": info["tardiness"], "on_time": info["on_time"],
        }
    return {"per_job": per_job,
            "on_time": m["on_time"], "on_time_num": m["on_time_num"],
            "on_time_den": m["on_time_den"],
            "weighted_tardiness": m["weighted_tardiness"],
            "makespan": m["makespan"], "makespan_hhmm": m["makespan_hhmm"]}


def load_usage(snapshot: dict, rows, machines=("M3", "M4"), shift: int = 0,
               frozen_rows=None, workers=()) -> dict:
    """首班指定设备的占用/可用/负荷率；未列日历的设备标 calendar_listed=False。

    workers：同口径输出人员侧（便于人员调配前后对照）。
    """
    rep = rl.load_report(snapshot, rows, frozen_rows=frozen_rows,
                         include={"machines": list(machines), "workers": list(workers)})
    out = {"ok": rep["ok"], "reason": rep.get("reason", ""), "machines": {},
           "workers": {}}
    if not rep["ok"]:
        return out
    av = snapshot.get("availability") or {}
    for s in rep["shifts"]:
        if s["index"] != shift:
            continue
        out["shift_label"] = s["label"]
        for b in s["machines"]:
            if b["resource"] in machines:
                out["machines"][b["resource"]] = {
                    "calendar_listed": b["resource"] in (av.get("machines") or {}),
                    "open": bool((av.get("machines") or {}).get(b["resource"])),
                    "capacity_min": b["capacity_min"], "used_min": b["used_min"],
                    "free_min": b["free_min"], "load_pct": b["load_pct"],
                    "load_rate": b["load_rate"],
                    "ops": [(o["job"], o["seq"]) for o in b["ops"]],
                }
        for b in s["workers"]:
            if b["resource"] in workers:
                out["workers"][b["resource"]] = {
                    "calendar_listed": b["resource"] in (av.get("workers") or {}),
                    "open": bool((av.get("workers") or {}).get(b["resource"])),
                    "capacity_min": b["capacity_min"], "used_min": b["used_min"],
                    "free_min": b["free_min"], "load_pct": b["load_pct"],
                    "load_rate": b["load_rate"],
                    "ops": [(o["job"], o["seq"]) for o in b["ops"]],
                }
    return out


def compare(base: dict, cand: dict) -> dict:
    """base/cand 均为 {snapshot, result, state, rows, metrics, label}；逐单与汇总对比。"""
    bm, cm = base["metrics"], cand["metrics"]
    jobs = {}
    for job in bm["per_job"]:
        b = bm["per_job"][job]
        c = cm["per_job"].get(job) or {}
        jobs[job] = {
            "due_hhmm": b["due_hhmm"],
            "base_end_hhmm": b["end_hhmm"], "cand_end_hhmm": c.get("end_hhmm"),
            "base_tardiness": b["tardiness"], "cand_tardiness": c.get("tardiness"),
            "advance_min": (b["end"] - c["end"]) if (b["end"] is not None and c.get("end") is not None) else None,
            "base_on_time": b["on_time"], "cand_on_time": c.get("on_time"),
        }
    weight_delta = (bm["weighted_tardiness"] - cm["weighted_tardiness"]) \
        if (bm["weighted_tardiness"] is not None and cm["weighted_tardiness"] is not None) else None
    mk_delta = (bm["makespan"] - cm["makespan"]) \
        if (bm["makespan"] is not None and cm["makespan"] is not None) else None
    moves = sc.changes(base["snapshot"], base["rows"], cand["rows"])
    return {
        "label": cand["label"],
        "base_label": base["label"],
        "jobs": jobs,
        "summary": {
            "base_on_time": bm["on_time"], "cand_on_time": cm["on_time"],
            "base_weighted": bm["weighted_tardiness"],
            "cand_weighted": cm["weighted_tardiness"],
            "weighted_reduction": weight_delta,
            "base_makespan_hhmm": bm["makespan_hhmm"],
            "cand_makespan_hhmm": cm["makespan_hhmm"],
            "makespan_advance_min": mk_delta,
            "changed_ops": len(moves),
        },
        "changes": moves,
        "load": {"base": base.get("load"), "cand": cand.get("load")},
    }


def build_plan(snapshot: dict, frozen_rows, label: str, change_basis=None,
               machines=("M3", "M4"), workers=(), **kw) -> dict:
    """求解 -> 校验 -> 指标 -> 负荷，一次组装成一个可对比的方案对象。"""
    snap = copy.deepcopy(snapshot)
    res = solve_plan(snap, frozen_rows=frozen_rows, change_basis=change_basis, **kw)
    st = plan_state(snap, res, frozen_rows=frozen_rows, label=label)
    rows = res.get("rows") or []
    plan = {"label": label, "snapshot": snap, "result": res, "state": st, "rows": rows,
            "metrics": plan_metrics(snap, rows) if st["usable"] else None,
            "load": load_usage(snap, rows, machines=machines, workers=workers,
                               frozen_rows=frozen_rows) if st["usable"] else None,
            "rows_brief": brief_rows(rows)}
    return plan


def brief_rows(rows) -> list:
    keep = ("job", "seq", "kind", "min", "machine", "worker",
            "start", "start_hhmm", "end", "end_hhmm", "frozen")
    return [{k: r.get(k) for k in keep} for r in rows]
