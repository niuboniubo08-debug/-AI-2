# -*- coding: utf-8 -*-
"""决赛第 09f-1 步｜备用设备调配试算（合成案例 · 设备调配前后交期对比）。

在“排程结果”页现有基准方案（甘特图 / 工单交期 / 工序排程 / 资源负荷与瓶颈分析）之后，
增加“合成案例 · 备用设备调配试算”区：
  * 时段选项来自 run_step08a.WINDOWS（默认 M4 开放 11:00–12:00，另一个 11:00–11:50）；
    只在点击“试算调配”时，把当前基准快照深拷贝一份，仅打开 M4 的所选可用时段，
    调一次 plan_compare.build_plan() 求解候选；每次试算都从当前基准出发，冻结行固定。
  * 候选通过独立校验后才调 plan_compare.compare()；对比表只在试算成功后渲染。
  * 候选、所选窗口、对比结果、错误信息存在独立的 sch_trial_* 会话键里；
    换时段清旧试算与提示，换突出工单 / 换分析班次 / 切页返回复用同一结果，不重新求解；
    基准重新排产前由 schedule_page 调 clear_trial() 清掉旧试算。
  * 基准方案不可用时不调用本模块（render_trial 由 schedule_page 在可用分支末尾调用）。
  * 本页只展示匿名合成代号（J1/J2、M1..M4、W1/W2），不涉及企业数据。
"""

from __future__ import annotations

import copy

import pandas as pd
import streamlit as st

import plan_compare as pc
import run_step08a
import sched_core as sc

SS_WIN = "sch_trial_window"      # 所选时段（控件键，也即本次试算窗口标识）
SS_CAND = "sch_trial_cand"       # 本次候选方案
SS_CMP = "sch_trial_compare"     # 本次对比结果
SS_ERR = "sch_trial_error"       # 本次试算失败原因（成功为空）
SS_FOR = "sch_trial_for"         # 当前候选对应的时段标签

BTN_KEY = "sch_trial_btn"

SUMMARY_COLS = ["指标", "调配前（基准）", "试算后（候选）"]
JOB_COLS = ["工单", "要求交期", "调配前完工", "试算后完工",
            "调配前延期分钟", "试算后延期分钟",
            "调配前按时状态", "试算后按时状态", "提前分钟"]
CHANGE_COLS = ["工单", "工序号", "变动项", "设备（前→后）", "人员（前→后）",
               "开始（前→后）", "结束（前→后）"]
LOAD_COLS = ["设备", "可用分钟（前→后）", "已占分钟（前→后）", "空闲分钟（前→后）",
             "负荷率（前→后）", "开放状态（前→后）"]

FIELD_ZH = {"machine": "设备", "worker": "人员", "start": "开始", "end": "结束"}
LOAD_DEVICES = ("M3", "M4")


# ---------------------------------------------------------------- 时段选项（纯函数）

def window_catalog() -> list:
    """把 run_step08a.WINDOWS 转成 [(标签, 独立窗口副本)]，供选择框与试算使用。"""
    return [(str(label), [list(w) for w in wins]) for label, wins in run_step08a.WINDOWS]


def find_window(label: str):
    """按标签取窗口副本；标签不存在返回 None。"""
    for lb, wins in window_catalog():
        if lb == label:
            return wins
    return None


def merge_windows(wins):
    """合并重叠或相邻的可用区间，返回按开始排序的 [(start, end)]。"""
    out = []
    for a, b in sorted((int(a), int(b)) for a, b in wins or []):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def continuous_minutes(wins) -> int:
    """窗口内最长连续可用分钟（多段不拼接）。"""
    segs = merge_windows(wins)
    return max((b - a for a, b in segs), default=0)


def span_text(snapshot: dict, wins) -> str:
    """把可用区间转成班内时刻文本，如 11:00–12:00；多段用顿号分隔。"""
    segs = merge_windows(wins)
    if not segs:
        return "—"
    return "、".join(f"{sc.hhmm(snapshot, a)}–{sc.hhmm(snapshot, b)}" for a, b in segs)


# ---------------------------------------------------------------- 会话键

def init_state(ss) -> None:
    """初始化试算会话键（不预置选择框的值，默认由选择框 index=0 给出）。"""
    ss.setdefault(SS_CAND, None)
    ss.setdefault(SS_CMP, None)
    ss.setdefault(SS_ERR, "")
    ss.setdefault(SS_FOR, None)


def clear_trial(ss) -> None:
    """清除旧候选、旧对比、旧错误与对应时段；不影响所选时段控件与其他页面状态。"""
    ss[SS_CAND] = None
    ss[SS_CMP] = None
    ss[SS_ERR] = ""
    ss[SS_FOR] = None


# ---------------------------------------------------------------- 表格（纯函数）

def state_texts(state: dict) -> tuple:
    """与排程结果页同口径：返回 (求解状态展示, 独立校验展示)。"""
    status = state.get("status") or "UNKNOWN"
    zh = state.get("status_zh") or ""
    if state.get("optimal_proven"):
        solve = f"{status} · 已证明最优"
    elif status in ("OPTIMAL", "FEASIBLE"):
        solve = f"{status} · {zh}（未证明最优）"
    else:
        solve = f"{status} · {zh}" if zh else status
    problems = state.get("problems") or []
    if state.get("usable"):
        check = f"通过（{len(problems)} 个问题）"
    elif problems:
        check = f"未通过（{len(problems)} 个问题）"
    else:
        check = "未执行完整校验"
    return solve, check


def _num_text(v) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def _on_time_text(v) -> str:
    if v is True:
        return "按时"
    if v is False:
        return "延期"
    return "不可判断"


def conclusion_text(cmp: dict) -> str:
    """一句话说明哪些工单提前、推迟或交期没有改善（从 jobs 的 advance_min 生成）。"""
    jobs = cmp.get("jobs") or {}
    up, down = [], []
    for job in sorted(jobs):
        adv = jobs[job].get("advance_min")
        if adv is None:
            continue
        if adv > 0:
            up.append((job, int(adv)))
        elif adv < 0:
            down.append((job, abs(int(adv))))
    if not up and not down:
        return "与调配前相比：各工单完工时刻不变，交期没有改善。"
    parts = []
    if up:
        parts.append("、".join(f"{j} 提前 {m} 分钟" for j, m in up))
    if down:
        parts.append("、".join(f"{j} 推迟 {m} 分钟" for j, m in down))
    text = "与调配前相比：" + "；".join(parts) + "。"
    if not up:
        text += "交期没有改善。"
    return text


def summary_table(cmp: dict) -> pd.DataFrame:
    s = cmp.get("summary") or {}
    rows = [
        {"指标": "按时单数", "调配前（基准）": s.get("base_on_time") or "—",
         "试算后（候选）": s.get("cand_on_time") or "—"},
        {"指标": "总加权延期（分钟）", "调配前（基准）": _num_text(s.get("base_weighted")),
         "试算后（候选）": _num_text(s.get("cand_weighted"))},
        {"指标": "最晚完工", "调配前（基准）": s.get("base_makespan_hhmm") or "—",
         "试算后（候选）": s.get("cand_makespan_hhmm") or "—"},
        {"指标": "变动工序数（道）", "调配前（基准）": "—",
         "试算后（候选）": str(s.get("changed_ops", 0))},
    ]
    return pd.DataFrame(rows, columns=SUMMARY_COLS)


def jobs_table(cmp: dict) -> pd.DataFrame:
    rows = []
    jobs = cmp.get("jobs") or {}
    for job in sorted(jobs):
        j = jobs[job]
        adv = j.get("advance_min")
        if adv is None:
            adv_txt = "—"
        elif adv > 0:
            adv_txt = f"{int(adv)}（提前）"
        elif adv < 0:
            adv_txt = f"{abs(int(adv))}（推迟）"
        else:
            adv_txt = "0（不变）"
        rows.append({
            "工单": job,
            "要求交期": j.get("due_hhmm") or "—",
            "调配前完工": j.get("base_end_hhmm") or "—",
            "试算后完工": j.get("cand_end_hhmm") or "—",
            "调配前延期分钟": _num_text(j.get("base_tardiness")),
            "试算后延期分钟": _num_text(j.get("cand_tardiness")),
            "调配前按时状态": _on_time_text(j.get("base_on_time")),
            "试算后按时状态": _on_time_text(j.get("cand_on_time")),
            "提前分钟": adv_txt,
        })
    return pd.DataFrame(rows, columns=JOB_COLS)


def changes_table(cmp: dict, snapshot: dict) -> pd.DataFrame:
    """变动工序：用 changes 的 from / to 展示，分钟坐标经 hhmm() 转为班内时刻。"""
    rows = []
    for mv in cmp.get("changes") or []:
        frm, to = mv.get("from"), mv.get("to")
        if not frm or not to:
            rows.append({"工单": mv.get("job"), "工序号": mv.get("seq"),
                         "变动项": "已移除（无对应工序）",
                         "设备（前→后）": "—", "人员（前→后）": "—",
                         "开始（前→后）": "—", "结束（前→后）": "—"})
            continue
        fields = mv.get("fields") or []
        rows.append({
            "工单": mv.get("job"),
            "工序号": mv.get("seq"),
            "变动项": "、".join(FIELD_ZH.get(f, f) for f in fields) or "—",
            "设备（前→后）": f"{frm['machine']} → {to['machine']}",
            "人员（前→后）": f"{frm['worker']} → {to['worker']}",
            "开始（前→后）": f"{sc.hhmm(snapshot, frm['start'])} → {sc.hhmm(snapshot, to['start'])}",
            "结束（前→后）": f"{sc.hhmm(snapshot, frm['end'])} → {sc.hhmm(snapshot, to['end'])}",
        })
    return pd.DataFrame(rows, columns=CHANGE_COLS)


def _open_text(block: dict) -> str:
    if not block.get("open"):
        return "未开放"
    if int(block.get("used_min", 0)) == 0:
        return "已开放、占用为零"
    return "已开放"


def load_table(cmp: dict) -> pd.DataFrame:
    """首班 M3、M4 的可用 / 占用 / 空闲分钟与负荷率对照。"""
    load = cmp.get("load") or {}
    lb = ((load.get("base") or {}).get("machines") or {})
    lc = ((load.get("cand") or {}).get("machines") or {})
    rows = []
    for m in LOAD_DEVICES:
        b = lb.get(m) or {}
        c = lc.get(m) or {}
        rows.append({
            "设备": m,
            "可用分钟（前→后）": f"{_num_text(b.get('capacity_min', 0))} → {_num_text(c.get('capacity_min', 0))}",
            "已占分钟（前→后）": f"{_num_text(b.get('used_min', 0))} → {_num_text(c.get('used_min', 0))}",
            "空闲分钟（前→后）": f"{_num_text(b.get('free_min', 0))} → {_num_text(c.get('free_min', 0))}",
            "负荷率（前→后）": f"{b.get('load_pct', '—')} → {c.get('load_pct', '—')}",
            "开放状态（前→后）": f"{_open_text(b)} → {_open_text(c)}",
        })
    return pd.DataFrame(rows, columns=LOAD_COLS)


# ---------------------------------------------------------------- 试算说明（纯函数）

def _unfrozen_ops_for(base: dict, spare: str) -> list:
    """基准中 spare 能加工的未冻结工序（按工序类型用 eligible() 判定）。"""
    snap_b = base.get("snapshot") or {}
    out = []
    for r in base.get("rows") or []:
        if r.get("frozen"):
            continue
        kind = r.get("kind")
        if not kind:
            for seq, k, _dur in sc.ops_of(snap_b, r["job"]):
                if seq == int(r["seq"]):
                    kind = k
                    break
        if not kind:
            continue
        machines, _workers = sc.eligible(snap_b, kind)
        if spare in machines:
            out.append(r)
    return out


def explanation_lines(base: dict, cand: dict, cmp: dict) -> list:
    """从实际排程生成试算说明；只陈述可核对的事实，不推断求解器动机。"""
    lines = []
    spare = run_step08a.SPARE
    snap_c = cand.get("snapshot") or {}
    avail = (((snap_c.get("availability") or {}).get("machines") or {}).get(spare)) or []
    spare_rows = [r for r in (cand.get("rows") or []) if r.get("machine") == spare]
    if not avail:
        lines.append(f"{spare} 在本次试算中未开放（无可用时段），仍不参与加工。")
    elif spare_rows:
        desc = "、".join(
            f"{r['job']} #{int(r['seq'])}（{sc.hhmm(snap_c, r['start'])}–{sc.hhmm(snap_c, r['end'])}）"
            for r in spare_rows)
        lines.append(f"{spare} 本次开放并承担了 {len(spare_rows)} 道工序：{desc}。")
    else:
        cont = continuous_minutes(avail)
        eligible_ops = _unfrozen_ops_for(base, spare)
        if not eligible_ops:
            lines.append(f"{spare} 已开放但本次未获分配；基准中没有 {spare} 可加工的未冻结工序。")
        else:
            shortest = min(int(r.get("min", 0)) for r in eligible_ops)
            if cont < shortest:
                lines.append(
                    f"{spare} 已开放但未获分配：基准中 {spare} 可加工的未冻结工序最短需 {shortest} 分钟，"
                    f"所选窗口最长连续可用 {cont} 分钟，差 {shortest - cont} 分钟。")
            else:
                lines.append(
                    f"{spare} 已开放但本次未获分配；窗口最长连续可用 {cont} 分钟，"
                    f"基准中 {spare} 可加工的未冻结工序最短需 {shortest} 分钟。")
    changed = (cmp.get("summary") or {}).get("changed_ops", 0)
    if changed == 0:
        lines.append("试算后没有工序改变设备、人员或起止时刻（变动工序 0 道），交期指标与基准相同。")
    return lines


def _load_pair(cmp: dict):
    """返回 (基准负荷, 候选负荷, 不可用原因列表)。"""
    load = cmp.get("load") or {}
    lb = load.get("base") or {}
    lc = load.get("cand") or {}
    reasons = []
    if not lb.get("ok"):
        reasons.append("调配前：" + (lb.get("reason") or "未给出原因"))
    if not lc.get("ok"):
        reasons.append("试算后：" + (lc.get("reason") or "未给出原因"))
    return lb, lc, reasons


# ---------------------------------------------------------------- 页面

def _run_trial(ss, base: dict, frozen: list, win_label: str, wins) -> None:
    """一次试算：深拷贝基准快照，仅打开 M4 所选时段，求解候选并对比。"""
    err = ""
    cand = None
    cmp = None
    try:
        snap = copy.deepcopy(base["snapshot"])
        if not isinstance(snap.get("availability"), dict):
            snap["availability"] = {}
        if not isinstance(snap["availability"].get("machines"), dict):
            snap["availability"]["machines"] = {}
        snap["availability"]["machines"][run_step08a.SPARE] = [list(w) for w in wins]
        cand = pc.build_plan(snap, frozen, f"试算后 · {win_label}",
                             change_basis=base["rows"])
        if cand["state"].get("usable"):
            cmp = pc.compare(base, cand)
        else:
            err = "候选方案不可用：" + (cand["state"].get("reason") or "未给出原因")
    except Exception as exc:  # noqa: BLE001 —— 页面给中文提示并保留基准
        cand = None
        cmp = None
        err = f"试算异常（{type(exc).__name__}）。旧对比已清除，基准方案保持不变，可重新点击“试算调配”重试。"
    ss[SS_CAND] = cand
    ss[SS_CMP] = cmp
    ss[SS_ERR] = err
    ss[SS_FOR] = win_label


def render_trial(plan: dict, frozen=None) -> None:
    """在基准“资源负荷与瓶颈分析”之后显示备用设备调配试算区。"""
    ss = st.session_state
    frozen = frozen or []
    st.markdown("### 合成案例 · 备用设备调配试算")
    if not (plan.get("state") or {}).get("usable"):
        return

    catalog = window_catalog()
    labels = [lb for lb, _ in catalog]
    if not labels:
        st.info("没有可用的试算时段。")
        return
    if ss.get(SS_WIN) not in labels:
        ss.pop(SS_WIN, None)

    win_label = st.selectbox("备用设备 M4 的开放时段（试算输入）", labels, index=0, key=SS_WIN)
    wins = find_window(win_label) or []
    snap0 = plan.get("snapshot") or {}
    st.caption(
        f"所选时段：{win_label}；M4 可连续开放 {span_text(snap0, wins)}（{continuous_minutes(wins)} 分钟）。"
        "上方甘特图、工单交期、工序排程与资源负荷均为“调配前”基准；"
        "试算只在点击“试算调配”时发生，每次从当前基准出发、冻结行固定不变。")

    done_for = ss.get(SS_FOR)
    if done_for is not None and done_for != win_label:
        clear_trial(ss)
        st.info("已更换试算时段：旧试算结果与提示已清除，请点击“试算调配”重新试算。")

    if st.button("试算调配", key=BTN_KEY, type="primary"):
        clear_trial(ss)
        with st.spinner("正在求解试算候选（CP-SAT）……"):
            _run_trial(ss, plan, frozen, win_label, wins)
        st.rerun()

    err = ss.get(SS_ERR) or ""
    cand = ss.get(SS_CAND)
    if err:
        if cand is not None:
            solve_txt, check_txt = state_texts(cand.get("state") or {})
            st.caption(f"试算后（候选）求解状态：{solve_txt}　｜　独立校验：{check_txt}")
        st.error(err)
        st.caption("旧对比表已清除；上方基准方案保持不变。可调整时段或再次点击“试算调配”重试。")
        return

    cmp = ss.get(SS_CMP)
    if cand is None or cmp is None:
        st.info("尚未试算。选择 M4 的开放时段后点击“试算调配”：只增加 M4 的可用时段，"
                "其余输入、设备能力与人员技能保持不变。")
        return

    if ss.get(SS_FOR) != win_label:
        # 理论上不会走到：换时段时已在上方清除；这里兜底避免展示与所选时段不符的旧结果
        clear_trial(ss)
        st.info("所选时段与旧试算不一致，旧结果已清除；请点击“试算调配”重新试算。")
        return

    solve_txt, check_txt = state_texts(cand.get("state") or {})
    st.caption(f"试算后（候选）求解状态：{solve_txt}　｜　独立校验：{check_txt}")

    st.markdown("##### 调配对比（调配前 → 试算后）")
    st.markdown(f"**一句话结论：** {conclusion_text(cmp)}")
    st.markdown("**总量对照**")
    st.table(summary_table(cmp))
    st.markdown("**逐单交期**")
    st.table(jobs_table(cmp))

    st.markdown("**变动工序**")
    df_chg = changes_table(cmp, cand.get("snapshot") or {})
    if df_chg.empty:
        st.info("变动工序 0 道：各工序的设备、人员与起止时刻均与调配前相同。")
    else:
        st.table(df_chg)

    st.markdown("**首班 M3 / M4 负荷对照**")
    _lb, _lc, reasons = _load_pair(cmp)
    if reasons:
        st.warning("负荷报告不可用：" + "；".join(reasons) + "。交期对比仍有效，负荷对照从略。")
    else:
        st.table(load_table(cmp))

    st.markdown("**试算说明**")
    for line in explanation_lines(plan, cand, cmp):
        st.markdown(f"• {line}")
