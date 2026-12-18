# -*- coding: utf-8 -*-
"""决赛第 09d-1 步｜排程结果工作台（合成案例 · 设备调配前）。

在现有计划员工作台里新增“排程结果”一级标签：
  * 点击“一键排产 / 重新排产”时依次调用
        snap   = run_step08a.base_snapshot()
        frozen = run_step08a.frozen_rows(snap)
        plan   = plan_compare.build_plan(snap, frozen, "设备调配前")
    每次点击求解一次，直接用返回值；读取历史结果 JSON、调用脚本 main() 都不在此列。
  * 完整方案保存在会话键 schedule_plan，对应冻结行保存在 schedule_frozen；
    切换标签或操作其他页面时复用，不触发求解。

本页只做合成案例的求解结果展示；企业在制单的工艺路线、工时、资源授权与可用时段
仍需补齐后才能据此排产。第 09d-2 步加入设备甘特图（gantt_chart.py），只读当前
方案、只改显示；第 09e 步在工序排程表下方加入“资源负荷与瓶颈分析”
（load_panel.py），复用同一方案与工序表；第 09f-1 步在负荷分析之后加入
“合成案例 · 备用设备调配试算”（machine_trial.py），只在点击试算时从当前基准备份
求解一个候选，交互与切页复用结果、不重新求解；第 09f-2 步在 _render_case_note()
之前加入“调配场景”单选（默认“备用设备调配”），选“人员调配”时调用
worker_trial.render() 并返回，人员案例使用独立的 sch_worker_* 会话键与
run_step08b 基准；第 09f-3 步在“调配场景”末尾追加“方案对比”，选它时调用
decision_panel.render() 并返回（两个工况各求解原计划、仅借设备、仅借人员三组
并给建议，结果只存 sch_decision_* 会话键）；第 09g-1 步在方案对比中接通发布与本地
SQLite 版本留痕（plan_store.py）；第 09g-2 步在调配场景末尾追加“已发布计划”
（plan_history.py），新会话自动载入最近发布版本，可筛选、查看历史版本并恢复为当前计划，
历史操作只读、零求解。原计划发布入口与防重逻辑保持不变；第 10a 步在调配场景末尾
追加“车间任务”（workshop_tasks.py），每次进入或点击“刷新任务”都按数据库最新发布版
生成只读任务表，与本会话“当前计划”相互独立，零求解、零写入。
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

import decision_panel as dp
import gantt_chart as gc
import load_panel as lp
import machine_trial as mt
import plan_compare as pc
import plan_history as hp
import run_step08a
import sched_core as sc
import worker_trial as wt
import workshop_tasks as ws

LABEL = "设备调配前"
CASE_TITLE = "合成案例 · 设备调配前"
SCENE_KEY = "sch_scene"
SCENE_DEVICE = "备用设备调配"
SCENE_WORKER = "人员调配"
SCENE_COMPARE = "方案对比"
SCENE_WORKSHOP = ws.SCENE_WORKSHOP

SS_PLAN = "schedule_plan"
SS_FROZEN = "schedule_frozen"
SS_ERR = "schedule_error"
SS_GANTT_JOB = "sch_gantt_job"      # 甘特图“突出工单”选择（控件键）

JOB_COLS = ["工单", "权重", "要求交期", "预计完工", "延期分钟", "按时状态"]
OP_COLS = ["工单", "工序号", "工种", "设备", "人员", "开始", "结束", "工时分钟",
           "开始分钟", "结束分钟", "状态", "冻结"]

STATUS_DONE, STATUS_DOING, STATUS_TODO = "已完成", "进行中", "待开工"


# ---------------------------------------------------------------- 纯函数（便于自测）

def op_status(start, end, event_at) -> str:
    """按案例事件时刻区分：结束不晚于事件时刻=已完成；跨事件时刻=进行中；其余=待开工。"""
    if end <= event_at:
        return STATUS_DONE
    if start <= event_at < end:
        return STATUS_DOING
    return STATUS_TODO


def job_table(plan: dict) -> pd.DataFrame:
    """工单交期表：从 plan["metrics"]["per_job"] 取数，权重取 plan["snapshot"]["orders"]。"""
    metrics = plan.get("metrics") or {}
    per_job = metrics.get("per_job") or {}
    orders = (plan.get("snapshot") or {}).get("orders") or {}
    rows = []
    for job in sorted(per_job):
        info = per_job[job]
        weight = orders.get(job, {}).get("weight")
        on_time = info.get("on_time")
        rows.append({
            "工单": job,
            "权重": int(weight) if weight is not None else None,
            "要求交期": info.get("due_hhmm") or "—",
            "预计完工": info.get("end_hhmm") or "—",
            "延期分钟": info.get("tardiness"),
            "按时状态": "按时" if on_time is True else ("延期" if on_time is False else "不可判断"),
        })
    df = pd.DataFrame(rows, columns=JOB_COLS)
    if len(df):
        # 延期工单排在前面，方便一眼看到风险
        df["_late"] = df["按时状态"] != "按时"
        df = df.sort_values(["_late", "延期分钟", "工单"], ascending=[False, False, True],
                            kind="mergesort").drop(columns="_late").reset_index(drop=True)
    return df


def op_table(plan: dict) -> pd.DataFrame:
    """工序排程表：从 plan["rows"] 取数，按 start、工单、工序号排序；保留分钟坐标。"""
    snap = plan.get("snapshot") or {}
    event_at = int(snap.get("event_at", 0))
    rows = sorted(plan.get("rows") or [],
                  key=lambda r: (r["start"], r["job"], int(r["seq"])))
    out = []
    for r in rows:
        out.append({
            "工单": r["job"],
            "工序号": int(r["seq"]),
            "工种": r.get("kind", ""),
            "设备": r.get("machine", ""),
            "人员": r.get("worker", ""),
            "开始": r.get("start_hhmm", ""),
            "结束": r.get("end_hhmm", ""),
            "工时分钟": int(r.get("min", 0)),
            "开始分钟": int(r["start"]),
            "结束分钟": int(r["end"]),
            "状态": op_status(int(r["start"]), int(r["end"]), event_at),
            "冻结": "冻结" if r.get("frozen") else "",
        })
    return pd.DataFrame(out, columns=OP_COLS)


def state_texts(state: dict) -> tuple[str, str]:
    """返回 (求解状态展示, 独立校验展示)。只有 optimal_proven 为真才称为最优。"""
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


def solve_once():
    """点一次按钮求解一次：返回 (plan, frozen, error_text)。异常时给简短中文提示。"""
    try:
        snap = run_step08a.base_snapshot()
        frozen = run_step08a.frozen_rows(snap)
        plan = pc.build_plan(snap, frozen, LABEL)
    except Exception as exc:  # noqa: BLE001 —— 页面给出简短提示，不把内部细节摊给计划员
        return None, None, f"排产计算异常（{type(exc).__name__}）。已清除上次结果，可点击“重新排产”重试。"
    return plan, frozen, ""


# ---------------------------------------------------------------- 页面

def _render_case_note() -> None:
    st.markdown(f"### 排程结果　`{CASE_TITLE}`")
    st.caption(
        "演示时刻 10:30（08:00 起算 150 分钟）：钻床 M3 从 13:00 起可用，备用钻床 M4 尚未开放。"
        "冻结行是事件时刻前已开工的工序（J1 #10 已完成、J2 #10 进行中），设备/人员/起止固定不动。"
    )
    st.info(
        "本页只演示合成案例。企业在制单还需补齐工艺路线、工时、资源授权和可用时段，"
        "才能据此排产；演示独立运行，输入只取合成快照，不受在制页与资源页操作影响。"
    )


def _render_gantt(plan: dict, df_op: pd.DataFrame) -> None:
    """设备甘特图 + 突出工单选择 + 相邻工序等待文字（只读当前方案，不求解）。"""
    snap = plan.get("snapshot") or {}
    lo, hi = sc.shift_window(snap, 0)
    st.markdown("#### 设备甘特图")
    st.caption(
        f"首班 {sc.hhmm(snap, lo)}–{sc.hhmm(snap, hi)}　｜　每台设备一行（含未开放的备用机）；"
        "色块只画实际加工占用，绿色可用区未被色块覆盖的部分为空闲。"
    )
    jobs = sorted(set((snap.get("orders") or {}).keys())
                  | {str(j) for j in df_op["工单"].tolist()})
    options = [gc.ALL_JOBS] + jobs
    cur = st.session_state.get(SS_GANTT_JOB, gc.ALL_JOBS)
    if cur not in options:
        # 重新排产后旧工单选项失效：丢弃旧选择，控件回到“全部”
        del st.session_state[SS_GANTT_JOB]
        cur = gc.ALL_JOBS
    selected = st.selectbox("突出工单（只改显示，不重新求解）", options,
                            index=options.index(cur), key=SS_GANTT_JOB)
    chart = gc.build_chart(plan, df_op, selected)
    st.altair_chart(chart, width="stretch", theme=None)
    st.caption(
        "图例：浅灰=设备未开放；浅绿=设备可用，未被色块覆盖即空闲；色块按工单着色。"
        "条内短标签：完=已完成，进=进行中，待=待开工；带 🔒 且深色描边的色块为冻结工序。"
        "悬停色块查看工单、工序号、工种、设备、人员、起止时刻、工时分钟、状态与冻结标记；"
        "选择“突出工单”只高亮该单、淡化其他单，不重新求解。"
    )
    st.markdown("**相邻工序等待**（后道开始 − 前道结束；设备行只绘制实际加工占用）")
    lines = gc.wait_lines(snap, df_op, selected)
    for line in lines:
        st.markdown(f"- {line}")


def _render_plan(plan: dict, frozen=None) -> None:
    """渲染一份可用方案；frozen 为本次排产冻结的工序行，供负荷分析复用。"""
    state = plan.get("state") or {}
    if not state.get("usable"):
        solve, check = state_texts(state)
        reason = state.get("reason") or "未给出原因"
        st.error(f"方案不可用：{reason}")
        st.caption(f"求解状态：{solve}　｜　独立校验：{check}")
        st.info("旧指标与结果表已隐藏；修正输入后点击“重新排产”可重试。")
        return

    metrics = plan.get("metrics") or {}
    solve, check = state_texts(state)
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("求解状态", solve)
    c2.metric("独立校验", check, help="独立校验（含冻结行）未发现问题才算可用")
    c3.metric("按时工单数", f"{metrics.get('on_time_num', 0)}/{metrics.get('on_time_den', 0)}",
              help="末道工序预计完工不晚于要求交期的工单数")
    c4.metric("总加权延期", f"{metrics.get('weighted_tardiness', 0):g}",
              help="各工单延期分钟 × 权重后求和")
    c5.metric("最晚完工", metrics.get("makespan_hhmm") or "—")

    if state.get("optimal_proven"):
        st.caption("求解状态为最优，指 CP-SAT 在时限内证明了最优性；"
                   "未证明时仅称可行解/可行方案。")
    else:
        st.caption("当前方案未被证明为最优，只作可行解展示；总加权延期为指导值。")

    df_op = op_table(plan)
    _render_gantt(plan, df_op)

    st.markdown("#### 工单交期")
    df_job = job_table(plan)
    late = [r for r in df_job.to_dict("records") if r["按时状态"] == "延期"]
    if late:
        items = "、".join(f"{r['工单']}（延期 {r['延期分钟']} 分钟）" for r in late)
        st.warning(f"延期工单：{items}")
    else:
        st.success("全部工单按时完工。")
    st.dataframe(df_job, width="stretch", hide_index=True)
    st.caption("按各工单末道工序预计完工核算交期；总加权延期 = Σ（各单延期分钟 × 权重）。")

    st.markdown("#### 工序排程")
    st.dataframe(df_op, width="stretch", hide_index=True)
    n_done = int((df_op["状态"] == STATUS_DONE).sum())
    n_doing = int((df_op["状态"] == STATUS_DOING).sum())
    n_todo = int((df_op["状态"] == STATUS_TODO).sum())
    n_frozen = int((df_op["冻结"] == "冻结").sum())
    st.caption(
        f"按案例时刻 10:30 区分：已完成 {n_done} 道、进行中 {n_doing} 道、待开工 {n_todo} 道；"
        f"其中冻结 {n_frozen} 道（冻结标记单列）。开始/结束分钟保留原始坐标（08:00 = 0）。"
    )

    lp.render_analysis(plan, df_op, frozen or [])
    mt.render_trial(plan, frozen or [])


def render(ss) -> None:
    """“排程结果”一级标签页入口；只读写 schedule_*/sch_* 会话键，不触碰在制页与资源页状态。"""
    ss.setdefault(SS_PLAN, None)
    ss.setdefault(SS_FROZEN, None)
    ss.setdefault(SS_ERR, "")
    mt.init_state(ss)
    wt.init_state(ss)
    hp.init_state(ss)          # 新会话按全库最大整数 ID 自动载入最近发布版本
    hp.sync_receipt(ss)        # 09g-1 本会话新增发布时同步当前计划

    scene = st.radio("调配场景", [SCENE_DEVICE, SCENE_WORKER, SCENE_COMPARE, hp.SCENE_HISTORY, SCENE_WORKSHOP],
                     key=SCENE_KEY, horizontal=True, label_visibility="collapsed",
                     help="“备用设备调配”沿用 09f-1 设备案例；“人员调配”进入独立的合成人员案例；"
                          "“方案对比”比较原计划、仅借设备与仅借人员三组方案并给建议；"
                          "“已发布计划”查看本地已发布版本并可将历史版本恢复为当前计划；"
                          "“车间任务”按数据库最新发布版生成只读任务表。")
    if scene == SCENE_WORKER:
        wt.render(ss)
        return
    if scene == SCENE_COMPARE:
        dp.render(ss)
        return
    if scene == hp.SCENE_HISTORY:
        hp.render(ss)
        return
    if scene == SCENE_WORKSHOP:
        ws.render(ss)
        return

    _render_case_note()

    has_plan = ss.get(SS_PLAN) is not None
    label = "重新排产" if (has_plan or ss.get(SS_ERR)) else "一键排产"
    clicked = st.button(label, key="sch_run_btn", type="primary")

    if clicked:
        # 每次求解前清掉旧方案、旧试算、冻结行与错误，失败不留半截结果
        mt.clear_trial(ss)
        ss[SS_PLAN] = None
        ss[SS_FROZEN] = None
        ss[SS_ERR] = ""
        with st.spinner("正在求解合成案例排程（CP-SAT）……"):
            plan, frozen, err = solve_once()
        if err:
            ss[SS_ERR] = err
        else:
            ss[SS_PLAN] = plan
            ss[SS_FROZEN] = frozen
        # 结果已落入会话键；重跑一次让按钮文案与结果区立即反映本次求解（不再求解）
        st.rerun()

    if ss.get(SS_ERR):
        st.error(ss[SS_ERR])
        st.caption("本次未保留任何旧指标或结果表；点击“重新排产”可重试。")
        return

    plan = ss.get(SS_PLAN)
    if plan is None:
        st.info("尚未排产。点击“一键排产”调用 OR-Tools CP-SAT 内核求解本合成案例。")
        return

    frozen = ss.get(SS_FROZEN) or []
    st.caption(f"方案标签：合成案例 · {plan.get('label', LABEL)}　｜　冻结行：{len(frozen)} 道")
    _render_plan(plan, frozen)
