# -*- coding: utf-8 -*-
"""决赛第 07 步｜班次负荷与人机共同空档（纯计算，只读已排计划）

复用 `sched_core` 的 `check_snapshot()` / `hhmm()` / `shift_window()` /
`windows()` / `resource_names()` / `eligible()` / `validate()`，只用标准库做区间运算。

口径
  * 时间坐标与第 06 步一致：首日 08:00 = 0，半开区间 [开始, 结束)；
  * 可用时间 = 班次窗口 ∩ 资源日历；旧快照无 `availability` 时取全班；
    给出 `availability` 后漏列的资源按零可用处理（负荷率为 None，显示“无可用时段”）；
  * 已占时间 = 分配在该资源上的工序与该班次窗口的交集长度；每道工序只计一次，
    冻结工序同样只计一次；
  * 只统计计划里实际分配到的资源；无解/未通过独立校验的结果不算负荷，
    避免把“无解”显示成“全班空闲”。
"""

from __future__ import annotations

import sched_core as sc

NO_CAPACITY = "无可用时段"


# ------------------------------------------------------------------ 区间工具

def _clip(intervals, lo, hi):
    out = []
    for a, b in intervals:
        a, b = max(a, lo), min(b, hi)
        if b > a:
            out.append((a, b))
    return out


def _merge(intervals):
    out = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _union_len(intervals):
    return sum(b - a for a, b in _merge(intervals))


def _subtract(base, used):
    """base 减去 used（均为区间列表），返回剩余区间。"""
    rest = []
    for a, b in _merge(base):
        cur = a
        for c, d in _merge(used):
            if d <= cur or c >= b:
                continue
            if c > cur:
                rest.append((cur, min(c, b)))
            cur = max(cur, d)
            if cur >= b:
                break
        if cur < b:
            rest.append((cur, b))
    return _merge(rest)


def available_intervals(snapshot, side, name, lo, hi):
    """某资源在 [lo, hi) 内的可用区间。无 availability -> 全班；漏列 -> 空。"""
    wins = sc.windows(snapshot, side, name)
    if wins is None:                       # 旧快照：全班可用
        return [(lo, hi)]
    return _clip(wins, lo, hi)


# ------------------------------------------------------------------ 成果检查

def _gate(snapshot, rows, frozen_rows, status):
    """返回 (ok, reason)。任一前提不满足就不算负荷。"""
    problems = sc.check_snapshot(snapshot)
    if problems:
        return False, "快照校验未通过：" + "；".join(problems[:3])
    if status is not None and status not in ("OPTIMAL", "FEASIBLE"):
        return False, f"求解状态 {status}：无可用排程，不做负荷计算"
    if not rows:
        return False, "工序表为空：没有已排工序可统计"
    bad = sc.validate(snapshot, rows, frozen_rows=frozen_rows, label="负荷")
    if bad:
        return False, "独立校验未通过：" + "；".join(bad[:3])
    return True, ""


# ------------------------------------------------------------------ 负荷明细

def _resource_block(snapshot, rows, side, name, s_idx, lo, hi):
    wins = sc.windows(snapshot, side, name)
    avail_ivs = available_intervals(snapshot, side, name, lo, hi)
    cap = _union_len(avail_ivs)
    mine = [r for r in rows if r.get("machine" if side == "machines" else "worker") == name]
    in_shift = []
    for r in mine:
        a, b = max(int(r["start"]), lo), min(int(r["end"]), hi)
        if b > a:
            in_shift.append((a, b, r))
    used_ivs = _merge([(a, b) for a, b, _ in in_shift])
    used = _union_len(used_ivs)
    gaps = _subtract(avail_ivs, used_ivs)
    rate = (used / cap) if cap > 0 else None
    return {
        "shift": s_idx,
        "shift_label": _shift_label(s_idx, snapshot),
        "resource": name,
        "side": "设备" if side == "machines" else "人员",
        "calendar_listed": wins is not None,
        "capacity_min": cap,
        "used_min": used,
        "free_min": cap - used,
        "load_rate": None if rate is None else round(rate, 4),
        "load_pct": NO_CAPACITY if rate is None else f"{rate * 100:.2f}%",
        "gaps": [{"start": a, "end": b, "start_hhmm": sc.hhmm(snapshot, a),
                  "end_hhmm": sc.hhmm(snapshot, b), "min": b - a} for a, b in gaps],
        "ops": [{"job": r["job"], "seq": int(r["seq"]), "kind": r["kind"],
                 "start": int(r["start"]), "end": int(r["end"]),
                 "start_hhmm": sc.hhmm(snapshot, int(r["start"])),
                 "end_hhmm": sc.hhmm(snapshot, int(r["end"])),
                 "min": int(r["min"]), "frozen": bool(r.get("frozen"))}
                for _, _, r in sorted(in_shift, key=lambda t: t[0])],
    }


def _shift_label(s_idx, snapshot):
    lo, hi = sc.shift_window(snapshot, s_idx)
    return f"第{s_idx + 1}班 {sc.hhmm(snapshot, lo)}–{sc.hhmm(snapshot, hi)}"


def load_report(snapshot, rows, frozen_rows=None, status=None, include=None):
    """按班次统计设备/人员负荷。返回 {ok, reason, shifts, totals}。

    include={"machines": [...], "workers": [...]} 可把「本次未排到但需要对照」的
    资源也列入（例如尚未开放的备用机，占用 0、可用 0）。
    """
    ok, reason = _gate(snapshot, rows, frozen_rows, status)
    if not ok:
        return {"ok": False, "reason": reason, "shifts": [], "totals": None}

    days = int(snapshot["shift"]["days"])
    include = include or {}
    machines = sorted({r["machine"] for r in rows} | set(include.get("machines", ())))
    workers = sorted({r["worker"] for r in rows} | set(include.get("workers", ())))
    shifts, t_machine, t_worker = [], 0, 0
    for d in range(days):
        lo, hi = sc.shift_window(snapshot, d)
        m_blocks = [_resource_block(snapshot, rows, "machines", m, d, lo, hi) for m in machines]
        w_blocks = [_resource_block(snapshot, rows, "workers", p, d, lo, hi) for p in workers]
        rank = lambda b: (b["load_rate"] is None, -(b["load_rate"] or 0))   # noqa: E731
        m_blocks.sort(key=rank)
        w_blocks.sort(key=rank)
        m_used = sum(b["used_min"] for b in m_blocks)
        w_used = sum(b["used_min"] for b in w_blocks)
        t_machine += m_used
        t_worker += w_used
        shifts.append({
            "index": d, "label": _shift_label(d, snapshot), "window": [lo, hi],
            "window_hhmm": [sc.hhmm(snapshot, lo), sc.hhmm(snapshot, hi)],
            "machines": m_blocks, "workers": w_blocks,
            "machine_used_min": m_used, "worker_used_min": w_used,
        })
    return {
        "ok": True, "reason": "",
        "shifts": shifts,
        "totals": {"machine_used_min": t_machine, "worker_used_min": t_worker,
                   "machine_count": len(machines), "worker_count": len(workers)},
        "notes": [
            "合成数据，仅反映已排工序负荷",
            "可用时间 = 班次窗口 ∩ 资源日历；旧快照无日历时取全班",
            "未计入负荷：企业路线、工时或人员授权缺失的订单",
        ],
    }


# ------------------------------------------------------------------ 共同空档试算

def common_slot(snapshot, rows, shift_index, kind, machine, worker, minutes,
                frozen_rows=None, event_at=None):
    """指定人机组合在某班次还能否放下一道连续 minutes 分钟的工序。"""
    minutes = int(minutes)
    if minutes <= 0:
        return {"ok": False, "fits": False, "reason": "所需分钟数必须为正整数"}

    ok, reason = _gate(snapshot, rows, frozen_rows, None)
    if not ok:
        return {"ok": False, "fits": False, "reason": reason}

    # 资格：设备能做该类型、人员具备该技能
    machines, workers = sc.eligible(snapshot, kind)
    if machine not in machines:
        return {"ok": False, "fits": False,
                "reason": f"{machine} 不是 {kind} 工序的合格设备"}
    if worker not in workers:
        return {"ok": False, "fits": False,
                "reason": f"{worker} 不具备 {kind} 工序技能"}

    days = int(snapshot["shift"]["days"])
    if not (0 <= int(shift_index) < days):
        return {"ok": False, "fits": False, "reason": f"班次序号越界：{shift_index}"}
    lo, hi = sc.shift_window(snapshot, int(shift_index))
    gate_at = int(snapshot["event_at"]) if event_at is None else int(event_at)
    floor = max(lo, gate_at)

    def free_for(side, name):
        cap = available_intervals(snapshot, side, name, lo, hi)
        used = [(max(int(r["start"]), lo), min(int(r["end"]), hi))
                for r in rows
                if r.get("machine" if side == "machines" else "worker") == name]
        return _subtract(cap, [(a, b) for a, b in used if b > a])

    free_m, free_w = free_for("machines", machine), free_for("workers", worker)
    common = []
    for a1, b1 in free_m:
        for a2, b2 in free_w:
            a, b = max(a1, a2, floor), min(b1, b2)
            if b > a:
                common.append((a, b))
    common = _merge(common)

    windows = [{"start": a, "end": b, "start_hhmm": sc.hhmm(snapshot, a),
                "end_hhmm": sc.hhmm(snapshot, b), "min": b - a} for a, b in common]
    longest = max((b - a for a, b in common), default=0)
    fit = [(a, b) for a, b in common if b - a >= minutes]
    out = {
        "ok": True,
        "shift": int(shift_index),
        "shift_label": _shift_label(int(shift_index), snapshot),
        "kind": kind, "machine": machine, "worker": worker,
        "need_min": minutes,
        "event_at_floor": floor,
        "common_windows": windows,
        "longest_min": longest,
        "fits": bool(fit),
        "earliest": None,
        "reason": "",
    }
    if fit:
        a, _ = fit[0]
        out["earliest"] = {"start": a, "end": a + minutes,
                           "start_hhmm": sc.hhmm(snapshot, a),
                           "end_hhmm": sc.hhmm(snapshot, a + minutes)}
        out["reason"] = f"可放入：最长连续共同空档 {longest} 分钟 ≥ {minutes} 分钟"
    else:
        if longest == 0:
            out["reason"] = "该班次人机没有共同空档"
        else:
            out["reason"] = (f"放不下：最长连续共同空档仅 {longest} 分钟 < {minutes} 分钟；"
                             f"多段空档不能拼接，工序须落在单个连续窗口内")
    out["boundary_note"] = "此判断只说明现有计划下人机时间是否足够；交期与整单可行性由后续重排判断"
    return out
