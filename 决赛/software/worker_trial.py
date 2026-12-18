# -*- coding: utf-8 -*-
"""决赛第 09f-2 步｜人员调配与交期对比工作台（合成案例 · 人员调配）。

“排程结果”页的“调配场景”选到“人员调配”时进入本页：
  * 首次点击“试算人员调配”依次生成无支援基准与所选候选，后续试算复用该基准：
        snap   = run_step08b.snapshot_base()
        frozen = run_step08a.frozen_rows(snap)
        base   = plan_compare.build_plan(snap, frozen, "无支援", **run_step08b.LOAD)
        trial  = copy.deepcopy(base["snapshot"])
        trial["availability"]["workers"]["W3"] = copy.deepcopy(wins)
        cand   = plan_compare.build_plan(trial, frozen, label,
                                         change_basis=base["rows"], **run_step08b.LOAD)
    两次都传 run_step08b.LOAD，取得首班 M3 与 W1/W2/W3 的完整负荷。
  * 仅当双方 state["usable"] 均为真时调用 plan_compare.compare(base, cand)；
    结果表格复用 machine_trial 的 state_texts / conclusion_text / summary_table /
    jobs_table / changes_table；人员与设备负荷对照、试算说明按 08b 数据生成。
  * 人员案例使用独立的 sch_worker_* 会话键，与设备案例（schedule_*、sch_trial_*、
    sch_gantt_job、sch_load_shift）互不读写；切换场景或切页只更新显示、
    不触发求解，返回时按时段与结果一致。
  * 换支援时段立即清除旧候选、结论与错误，等点击后才重算；基准失败停止后续求解；
    候选失败或异常保留有效基准、清除旧对比并给出原因，可重试。
  * 本页只显示匿名合成代号（J1/J2、M1..M4、W1/W2/W3），不读取企业工作簿、
    历史结果 JSON 或任何脚本 main()。
"""

from __future__ import annotations

import copy

import pandas as pd
import streamlit as st

import machine_trial as mt
import plan_compare as pc
import resource_load as rl
import run_step08a as a08
import run_step08b as b08
import sched_core as sc

# ---------------------------------------------------------------- 会话键（仅 sch_worker_*）

SS_BASE = "sch_worker_base"       # 无支援基准方案
SS_FROZEN = "sch_worker_frozen"   # 基准冻结行
SS_CAND = "sch_worker_cand"       # 本次支援候选方案
SS_CMP = "sch_worker_compare"     # 本次对比结果
SS_ERR = "sch_worker_error"       # 本次失败原因（成功为空）
SS_FOR = "sch_worker_for"         # 当前候选对应的支援时段标签
SS_WIN = "sch_worker_window"      # 所选支援时段（控件键）

BTN_KEY = "sch_worker_btn"

WORKERS = ("W1", "W2", "W3")
TARGET_MACHINE = "M3"

SUMMARY_COLS_BASE = ["指标", "无支援（基准）"]
BASE_JOB_COLS = ["工单", "要求交期", "预计完工", "延期分钟", "按时状态"]
LOAD_COLS_W = ["资源", "可用分钟（前→后）", "已占分钟（前→后）", "空闲分钟（前→后）",
               "负荷率（前→后）", "到岗与承担（前→后）"]
LOAD_COLS_M = ["设备", "可用分钟（前→后）", "已占分钟（前→后）", "空闲分钟（前→后）",
               "负荷率（前→后）", "开放状态（前→后）"]

_KIND_ZH = {"铣": "铣", "钻": "钻"}


# ---------------------------------------------------------------- 时段选项（纯函数）

def window_catalog() -> list:
    """把 run_step08b.WINDOWS 转成 [(标签, 独立窗口副本)]，供选择框与试算使用。"""
    return [(str(label), copy.deepcopy([list(w) for w in wins]))
            for label, wins in b08.WINDOWS]


def find_window(label: str):
    """按标签取支援窗口副本；标签不存在返回 None。"""
    for lb, wins in window_catalog():
        if lb == label:
            return wins
    return None


def _trade_text(kinds) -> str:
    """工种代号列表 → 可读工种（如 ['钻'] → '钻工'）。"""
    return "、".join(f"{_KIND_ZH.get(str(k), str(k))}工" for k in (kinds or []))


# ---------------------------------------------------------------- 会话键

def init_state(ss) -> None:
    """初始化人员试算会话键（不预置选择框的值，默认由选择框 index=0 给出）。"""
    ss.setdefault(SS_BASE, None)
    ss.setdefault(SS_FROZEN, None)
    ss.setdefault(SS_CAND, None)
    ss.setdefault(SS_CMP, None)
    ss.setdefault(SS_ERR, "")
    ss.setdefault(SS_FOR, None)


def clear_trial(ss) -> None:
    """清除旧候选、旧对比、旧错误与对应时段；保留无支援基准与冻结行。"""
    ss[SS_CAND] = None
    ss[SS_CMP] = None
    ss[SS_ERR] = ""
    ss[SS_FOR] = None


# ---------------------------------------------------------------- 表格（纯函数）

def _num_text(v) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def _open_text(block: dict) -> str:
    if not block.get("open"):
        return "未开放"
    if int(block.get("used_min", 0)) == 0:
        return "已开放、占用为零"
    return "已开放"


def _duty(block: dict) -> str:
    """人员状态：未到岗 / 到岗未分配任务 / 已承担任务（列出工单与工序号）。"""
    if not block or not block.get("calendar_listed") or not block.get("open"):
        return "未到岗"
    ops = block.get("ops") or []
    if int(block.get("used_min", 0)) == 0 or not ops:
        return "到岗未分配任务"
    desc = "、".join(f"{j} #{int(s)}" for j, s in ops)
    return f"已承担 {len(ops)} 道工序：{desc}"


def _load_pct(block: dict) -> str:
    return str(block.get("load_pct") or "—")


def base_summary_table(base: dict) -> pd.DataFrame:
    m = base.get("metrics") or {}
    rows = [
        {"指标": "按时单数", "无支援（基准）": m.get("on_time") or "—"},
        {"指标": "总加权延期（分钟）", "无支援（基准）": _num_text(m.get("weighted_tardiness"))},
        {"指标": "最晚完工", "无支援（基准）": m.get("makespan_hhmm") or "—"},
    ]
    return pd.DataFrame(rows, columns=SUMMARY_COLS_BASE)


def base_jobs_table(base: dict) -> pd.DataFrame:
    per_job = (base.get("metrics") or {}).get("per_job") or {}
    rows = []
    for job in sorted(per_job):
        info = per_job[job]
        on_time = info.get("on_time")
        rows.append({
            "工单": job,
            "要求交期": info.get("due_hhmm") or "—",
            "预计完工": info.get("end_hhmm") or "—",
            "延期分钟": info.get("tardiness"),
            "按时状态": "按时" if on_time is True else ("延期" if on_time is False else "不可判断"),
        })
    return pd.DataFrame(rows, columns=BASE_JOB_COLS)


def worker_load_table(cmp: dict) -> pd.DataFrame:
    """首班 W1/W2/W3 可用 / 已占 / 空闲分钟、负荷率与到岗状态（前→后）。"""
    load = cmp.get("load") or {}
    bw = ((load.get("base") or {}).get("workers") or {})
    cw = ((load.get("cand") or {}).get("workers") or {})
    rows = []
    for name in WORKERS:
        b = bw.get(name) or {}
        c = cw.get(name) or {}
        rows.append({
            "资源": name,
            "可用分钟（前→后）": f"{_num_text(b.get('capacity_min', 0))} → {_num_text(c.get('capacity_min', 0))}",
            "已占分钟（前→后）": f"{_num_text(b.get('used_min', 0))} → {_num_text(c.get('used_min', 0))}",
            "空闲分钟（前→后）": f"{_num_text(b.get('free_min', 0))} → {_num_text(c.get('free_min', 0))}",
            "负荷率（前→后）": f"{_load_pct(b)} → {_load_pct(c)}",
            "到岗与承担（前→后）": f"{_duty(b)} → {_duty(c)}",
        })
    return pd.DataFrame(rows, columns=LOAD_COLS_W)


def machine_load_table(cmp: dict) -> pd.DataFrame:
    """首班 M3 可用 / 已占 / 空闲分钟与负荷率（前→后）。"""
    load = cmp.get("load") or {}
    bm = (((load.get("base") or {}).get("machines") or {}).get(TARGET_MACHINE) or {})
    cm = (((load.get("cand") or {}).get("machines") or {}).get(TARGET_MACHINE) or {})
    row = {
        "设备": TARGET_MACHINE,
        "可用分钟（前→后）": f"{_num_text(bm.get('capacity_min', 0))} → {_num_text(cm.get('capacity_min', 0))}",
        "已占分钟（前→后）": f"{_num_text(bm.get('used_min', 0))} → {_num_text(cm.get('used_min', 0))}",
        "空闲分钟（前→后）": f"{_num_text(bm.get('free_min', 0))} → {_num_text(cm.get('free_min', 0))}",
        "负荷率（前→后）": f"{_load_pct(bm)} → {_load_pct(cm)}",
        "开放状态（前→后）": f"{_open_text(bm)} → {_open_text(cm)}",
    }
    return pd.DataFrame([row], columns=LOAD_COLS_M)


def _load_pair(cmp: dict):
    """返回 (基准负荷, 候选负荷, 不可用原因列表)。"""
    load = cmp.get("load") or {}
    lb = load.get("base") or {}
    lc = load.get("cand") or {}
    reasons = []
    if not lb.get("ok"):
        reasons.append("无支援：" + (lb.get("reason") or "未给出原因"))
    if not lc.get("ok"):
        reasons.append("支援后：" + (lc.get("reason") or "未给出原因"))
    return lb, lc, reasons


def frozen_text(plan: dict) -> str:
    """冻结工序一句话（来自当前候选方案 rows，非写死）。"""
    rows = sorted((r for r in plan.get("rows") or [] if r.get("frozen")),
                  key=lambda r: (int(r["start"]), r["job"], int(r["seq"])))
    if not rows:
        return "本次方案无冻结工序。"
    desc = "、".join(f"{r['job']} #{int(r['seq'])}（{r['machine']}/{r['worker']}，"
                     f"{r['start_hhmm']}–{r['end_hhmm']}）" for r in rows)
    return "冻结工序保持：" + desc + "。"


# ---------------------------------------------------------------- 试算说明（纯函数）

def _calendar_text(snap: dict, side: str, name: str, lo: int, hi: int) -> str:
    """某资源在 [lo,hi) 内已列出的可用时段（不在日历里显示 —）。"""
    cal = ((snap.get("availability") or {}).get(side) or {})
    if name not in cal:
        return "—"
    segs = rl.available_intervals(snap, side, name, lo, hi)
    return mt.span_text(snap, segs) if segs else "无"


def _off_text(snap: dict, side: str, name: str, lo: int, hi: int) -> str:
    """某资源在 [lo,hi) 内不在岗 / 不可用的时段（补集）。"""
    cal = ((snap.get("availability") or {}).get(side) or {})
    if name not in cal:
        return "未列日历"
    segs = rl.available_intervals(snap, side, name, lo, hi)
    gaps = []
    cur = int(lo)
    for a, b in sorted((max(int(a), lo), min(int(b), hi)) for a, b in segs if int(b) > lo and int(a) < hi):
        if a > cur:
            gaps.append((cur, a))
        cur = max(cur, b)
    if cur < int(hi):
        gaps.append((cur, int(hi)))
    return mt.span_text(snap, gaps) if gaps else "无"


def explanation_lines(base: dict, cand: dict, cmp: dict) -> list:
    """从实际日历、支援窗口与排程 rows 生成说明；只陈述可核对的事实。"""
    snap_b = base.get("snapshot") or {}
    snap_c = cand.get("snapshot") or {}
    lo, hi = sc.shift_window(snap_c, 0)
    lines = []

    w1_on = _calendar_text(snap_b, "workers", "W1", lo, hi)
    w1_off = _off_text(snap_b, "workers", "W1", lo, hi)
    lines.append(f"W1 在岗时段：{w1_on}；不在岗时段：{w1_off}（不在岗时不参与排程）。")

    wins = (((snap_c.get("availability") or {}).get("workers") or {}).get("W3")) or []
    span = mt.span_text(snap_c, wins)
    cont = mt.continuous_minutes(wins)
    lines.append(f"W3 支援窗口：{span}（共 {cont} 分钟）；无支援基准中 W3 未列日历（未到岗）。")

    base_m3 = sorted((r for r in base.get("rows") or [] if r.get("machine") == TARGET_MACHINE),
                     key=lambda r: (int(r["start"]), r["job"], int(r["seq"])))
    if base_m3:
        desc = "、".join(f"{r['job']} #{int(r['seq'])} 由 {r['worker']} 承担"
                         f"（{r['start_hhmm']}–{r['end_hhmm']}）" for r in base_m3)
        lines.append(f"无支援基准中 {TARGET_MACHINE} 上的钻工序：{desc}。")

    cand_m3 = sorted((r for r in cand.get("rows") or [] if r.get("machine") == TARGET_MACHINE),
                     key=lambda r: (int(r["start"]), r["job"], int(r["seq"])))
    w3_rows = sorted((r for r in cand.get("rows") or [] if r.get("worker") == "W3"),
                     key=lambda r: (int(r["start"]), r["job"], int(r["seq"])))
    if w3_rows:
        for r in w3_rows:
            prev = next((x for x in base.get("rows") or []
                         if x["job"] == r["job"] and int(x["seq"]) == int(r["seq"])), None)
            piece = (f"W3 到岗后承担 {r['job']} #{int(r['seq'])}"
                     f"（{r['start_hhmm']}–{r['end_hhmm']}，{r['machine']}）")
            if prev is not None:
                if int(prev["start"]) > int(r["start"]):
                    piece += (f"；基准中该工序由 {prev['worker']} 在 {prev['start_hhmm']}–{prev['end_hhmm']} 承担，"
                              f"提前 {int(prev['start']) - int(r['start'])} 分钟")
                else:
                    piece += (f"；基准中该工序由 {prev['worker']} 在 "
                              f"{prev['start_hhmm']}–{prev['end_hhmm']} 承担")
            lines.append(piece + "。")
        for r in cand_m3:
            if r.get("worker") == "W3":
                continue
            if any(int(w["end"]) == int(r["start"]) and w.get("machine") == r.get("machine")
                   for w in w3_rows):
                lines.append(f"{r['worker']} 于 {r['start_hhmm']} 接续 {r['job']} #{int(r['seq'])}"
                             f"（{r['start_hhmm']}–{r['end_hhmm']}，{r['machine']}）："
                             "与 W3 支援结束时刻首尾相接。")
    else:
        overlaps = []
        for r in cand_m3:
            if any(int(r["start"]) < int(b) and int(r["end"]) > int(a) for a, b in wins):
                overlaps.append(r)
        if overlaps:
            desc = "、".join(f"{r['job']} #{int(r['seq'])}（{r['worker']}，"
                             f"{r['start_hhmm']}–{r['end_hhmm']}）" for r in overlaps)
            m4_open = bool((((snap_c.get("availability") or {}).get("machines") or {}).get("M4")))
            tail = ("" if m4_open else
                    f"；M4 未开放，{span} 内没有可独立承担钻工序的空闲设备时段")
            lines.append(f"W3 到岗但未获分配任务：支援窗口 {span} 与 {TARGET_MACHINE} 上的 "
                         f"{desc}重合，{TARGET_MACHINE} 同一时刻只能加工一道工序{tail}。")
        else:
            lines.append(f"W3 到岗但未获分配任务：支援窗口 {span} 内 {TARGET_MACHINE} 上没有加工工序。")

    changed = (cmp.get("summary") or {}).get("changed_ops")
    if changed == 0:
        lines.append("与无支援基准相比，各工序的设备、人员与起止时刻没有变化（变动工序 0 道），交期指标相同。")
    return lines


# ---------------------------------------------------------------- 求解

def _run_trial(ss, win_label: str, wins) -> None:
    """首次点击依次生成无支援基准与候选；后续点击复用基准，只重解候选。"""
    base = ss.get(SS_BASE)
    frozen = ss.get(SS_FROZEN)
    cand = None
    cmp = None
    err = ""
    try:
        if base is None or not ((base.get("state") or {}).get("usable")):
            snap = b08.snapshot_base()
            frozen = a08.frozen_rows(snap)
            base = pc.build_plan(snap, frozen, "无支援", **b08.LOAD)
            ss[SS_BASE] = base
            ss[SS_FROZEN] = frozen
        if not ((base.get("state") or {}).get("usable")):
            err = "基准方案不可用：" + ((base.get("state") or {}).get("reason") or "未给出原因")
        else:
            trial = copy.deepcopy(base["snapshot"])
            av = trial.setdefault("availability", {})
            workers_cal = av.setdefault("workers", {})
            workers_cal["W3"] = copy.deepcopy([list(w) for w in wins])
            cand = pc.build_plan(trial, frozen, win_label, change_basis=base["rows"], **b08.LOAD)
            if (cand.get("state") or {}).get("usable"):
                cmp = pc.compare(base, cand)
            else:
                err = "候选方案不可用：" + ((cand.get("state") or {}).get("reason") or "未给出原因")
    except Exception as exc:  # noqa: BLE001 —— 页面给中文提示，保留可用的基准
        cand = None
        cmp = None
        if base is None:
            err = (f"人员调配基准求解异常（{type(exc).__name__}）。"
                   "未保留任何旧结果，可重新点击“试算人员调配”重试。")
            ss[SS_BASE] = None
            ss[SS_FROZEN] = None
        else:
            err = (f"试算异常（{type(exc).__name__}）。"
                   "人员基准保持不变，旧对比已清除，可重新点击“试算人员调配”重试。")
    ss[SS_CAND] = cand
    ss[SS_CMP] = cmp
    ss[SS_ERR] = err
    ss[SS_FOR] = win_label


# ---------------------------------------------------------------- 页面

def _render_case_note(snap: dict) -> None:
    event = int(snap.get("event_at", 0))
    lo, hi = sc.shift_window(snap, 0)
    m3_ivs = (((snap.get("availability") or {}).get("machines") or {}).get("M3")) or []
    m3_open = sc.hhmm(snap, min(int(a) for a, _ in m3_ivs)) if m3_ivs else "未开放"
    m4_open = bool((((snap.get("availability") or {}).get("machines") or {}).get("M4")))
    w1_off = _off_text(snap, "workers", "W1", lo, hi)
    w2 = _trade_text((snap.get("workers") or {}).get("W2"))
    w3 = _trade_text((snap.get("workers") or {}).get("W3"))
    orders = snap.get("orders") or {}
    j1_due = sc.hhmm(snap, int(orders["J1"]["due"])) if "J1" in orders else "—"
    j2_due = sc.hhmm(snap, int(orders["J2"]["due"])) if "J2" in orders else "—"
    st.markdown("### 排程结果　`合成案例 · 人员调配`")
    st.caption(
        f"演示时刻 {sc.hhmm(snap, event)}（08:00 起算 {event} 分钟）：钻床 M3 于 {m3_open} 开放，"
        f"备用钻床 M4 {'开放' if m4_open else '未开放'}；W1 在 {w1_off} 离岗，W2 仅能{w2}，"
        f"W3 具备{w3}技能。J1 交期 {j1_due}，J2 交期 {j2_due}。")
    st.info(
        "本页只演示合成人员调配案例：与设备调配案例各自独立运行，人员试算只从本案例"
        "“无支援”基准出发，不读取设备基准或 M4 候选。企业在制单还需补齐工艺路线、工时、"
        "资源授权和可用时段，才能据此排产。")


def _render_base_block(base: dict) -> None:
    """有效但暂无对比时展示无支援基准（候选失败或尚未试算时保留）。"""
    st.markdown("**无支援（基准）**")
    bsolve, bcheck = mt.state_texts(base.get("state") or {})
    st.caption(f"求解状态：{bsolve}　｜　独立校验：{bcheck}")
    st.table(base_summary_table(base))
    st.table(base_jobs_table(base))


def render(ss) -> None:
    """“人员调配”场景入口；只读写 sch_worker_* 会话键。"""
    init_state(ss)
    snap0 = b08.snapshot_base()
    _render_case_note(snap0)

    catalog = window_catalog()
    labels = [lb for lb, _ in catalog]
    if not labels:
        st.info("没有可用的支援时段。")
        return
    if ss.get(SS_WIN) not in labels:
        ss.pop(SS_WIN, None)

    win_label = st.selectbox("W3 支援时段（试算输入）", labels, index=0, key=SS_WIN)
    wins = find_window(win_label) or []

    _machines, workers_ok = sc.eligible(snap0, "钻")
    trade = _trade_text((snap0.get("workers") or {}).get("W3")) or "—"
    skill_ok = "W3" in workers_ok
    st.caption(
        f"可支援人选：W3（{trade}）；技能核对（钻）：{'通过，可承担钻工序' if skill_ok else '未通过'}。"
        "界面只显示代号与工种。")
    st.caption(
        f"所选时段：{win_label}；W3 可支援 {mt.span_text(snap0, wins)}"
        f"（{mt.continuous_minutes(wins)} 分钟）。无支援基准中 W3 未到岗；"
        "候选只把 W3 加入支援时段，设备日历、人员技能、冻结行与其余输入保持不变。")

    done_for = ss.get(SS_FOR)
    if done_for is not None and done_for != win_label:
        clear_trial(ss)
        st.info("已更换支援时段：旧试算结果与提示已清除，请点击“试算人员调配”重新试算。")

    if st.button("试算人员调配", key=BTN_KEY, type="primary"):
        clear_trial(ss)
        with st.spinner("正在求解人员调配基准与候选（CP-SAT）……"):
            _run_trial(ss, win_label, wins)
        st.rerun()

    base = ss.get(SS_BASE)
    cand = ss.get(SS_CAND)
    cmp = ss.get(SS_CMP)

    err = ss.get(SS_ERR) or ""
    if err:
        if base is not None and ((base.get("state") or {}).get("usable")):
            bsolve, bcheck = mt.state_texts(base.get("state") or {})
            st.caption(f"无支援（基准）求解状态：{bsolve}　｜　独立校验：{bcheck}")
        if cand is not None:
            csolve, ccheck = mt.state_texts(cand.get("state") or {})
            st.caption(f"支援后（候选）求解状态：{csolve}　｜　独立校验：{ccheck}")
        st.error(err)
        if base is not None and ((base.get("state") or {}).get("usable")):
            st.caption("旧对比表已清除；无支援（基准）保持不变，可调整时段或再次点击“试算人员调配”重试。")
            _render_base_block(base)
        else:
            st.caption("人员基准不可用或未生成，未继续求解候选；旧对比表已清除，可再次点击“试算人员调配”重试。")
        return

    if cand is None or cmp is None or base is None:
        if base is not None and ((base.get("state") or {}).get("usable")):
            st.info("尚未生成候选。选择 W3 的支援时段后点击“试算人员调配”求解候选并对比；无支援基准已保留。")
            _render_base_block(base)
        else:
            st.info(
                "尚未试算。选择 W3 的支援时段后点击“试算人员调配”：首次点击先生成无支援基准，"
                "再求解所选支援候选；后续试算复用该基准。")
        return

    if ss.get(SS_FOR) != win_label:
        clear_trial(ss)
        st.info("所选时段与旧试算不一致，旧结果已清除；请点击“试算人员调配”重新试算。")
        return

    bsolve, bcheck = mt.state_texts(base.get("state") or {})
    csolve, ccheck = mt.state_texts(cand.get("state") or {})
    st.caption(f"无支援（基准）求解状态：{bsolve}　｜　独立校验：{bcheck}")
    st.caption(f"支援后（候选）求解状态：{csolve}　｜　独立校验：{ccheck}")

    st.markdown("##### 人员调配对比（无支援 → 支援后）")
    st.markdown(f"**一句话结论：** {mt.conclusion_text(cmp)}")
    st.markdown("**总量对照**")
    st.table(mt.summary_table(cmp))
    st.markdown("**逐单交期**")
    st.table(mt.jobs_table(cmp))

    st.markdown("**变动工序**")
    df_chg = mt.changes_table(cmp, cand.get("snapshot") or {})
    if df_chg.empty:
        st.info("变动工序 0 道：各工序的设备、人员与起止时刻均与无支援基准相同。")
    else:
        st.table(df_chg)

    st.markdown("**首班人员与设备负荷对照（W1 / W2 / W3 与 M3）**")
    _lb, _lc, reasons = _load_pair(cmp)
    if reasons:
        st.warning("负荷报告不可用：" + "；".join(reasons) + "。交期对比仍有效，负荷对照从略。")
    else:
        st.table(worker_load_table(cmp))
        st.table(machine_load_table(cmp))

    st.markdown("**试算说明**")
    for line in explanation_lines(base, cand, cmp):
        st.markdown(f"• {line}")

    st.caption(frozen_text(cand))
