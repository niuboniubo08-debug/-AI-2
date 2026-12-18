# -*- coding: utf-8 -*-
"""决赛第 09f-3 步｜调配方案汇总与辅助决策（合成案例 · 方案对比）。

在“排程结果”页的“调配场景”中加入“方案对比”：计划员在 10:30 有一次 11:00–12:00
的支援机会，借一台钻床（M4）或借一名钻工（W3）。选择工况后点击“一键对比”，
依次求解原计划、仅借设备、仅借人员三组方案并给出建议：

  * 工况 A（默认）：M3 11:00 开放、W1 12:00 返岗，取 run_step08b.snapshot_base()；
  * 工况 B：M3 13:00 开放、W1 在岗，取 run_step08a.base_snapshot()，并在生成基准前
    给 W3 登记钻工技能（只赋予技能，不给可用时段）；
  * 两个工况的基准均无 M4、W3 可用时段；基准用 run_step08a.frozen_rows(snap)，
    负荷口径为 M3/M4 与 run_step08b.LOAD["workers"]；
  * 每个候选从深拷贝的原计划快照起步，只改一项日历：仅借设备把
    availability.machines[M4] 设为 11:00–12:00，仅借人员把 availability.workers[W3]
    设为 11:00–12:00；通过 state["usable"] 后才调 plan_compare.compare()；
  * 推荐规则：可用方案按（总加权延期、变动工序数、最晚完工分钟）从小到大比较，
    原计划变动数按 0 计；原计划并列第一时建议保留原计划，两项调配并列更优时并列展示；
  * 复用 machine_trial / worker_trial 的表格函数展示逐单交期、变动工序与首班负荷。

所有结果只存在内存与会话键 sch_decision_* 中；不读取企业工作簿、历史 JSON，
也不调用 run_step08a / run_step08b 的 main()。页面只显示匿名合成代号。
"""

from __future__ import annotations

import copy
import uuid

import pandas as pd
import streamlit as st

import machine_trial as mt
import plan_compare as pc
import plan_store as ps
import resource_load as rl
import run_step08a as a
import run_step08b as b
import sched_core as sc
import worker_trial as wt

# ---------------------------------------------------------------- 常量

CASE_A = "A · M3 11:00 开放，W1 12:00 返岗"
CASE_B = "B · M3 13:00 开放，W1 在岗"
CASES = [CASE_A, CASE_B]

TITLE = "合成案例 · 方案对比"
PLAN_BASE = "原计划"
PLAN_DEVICE = "仅借设备"
PLAN_WORKER = "仅借人员"
TARGET_KIND = "钻"

SS_CASE = "sch_decision_case"      # 所选工况（单选控件键）
SS_CASE_SAVED = "sch_decision_case_saved"  # 记住所选工况：切到其他场景再返回时恢复
SS_BASE = "sch_decision_base"      # 本工况原计划方案
SS_ROWS = "sch_decision_rows"      # 两个候选的对比结果（列表）
SS_ERR = "sch_decision_error"      # 基准级失败原因（候选失败记录在行内）
SS_FOR = "sch_decision_for"        # 结果对应的工况标签
BTN_KEY = "sch_decision_btn"

# 发布（09g-1）：会话键一律 sch_publish_*；仅显式点击“确认发布”才写库
SS_RUN = "sch_decision_run"                # 每轮成功对比生成一次的轮次标识
SS_PUB_KIND = "sch_publish_kind"           # 发布方案选择（单选，值为方案名称）
SS_PUB_REASON = "sch_publish_reason"       # 发布原因
SS_PUB_OK = "sch_publish_confirm"          # “模拟生产副总确认”勾选框
SS_PUB_SUBMIT = "sch_publish_submit"       # “确认发布”按钮
SS_PUB_RECEIPT = "sch_publish_receipt"     # 发布回执（含版本号等）
SS_PUB_ERR = "sch_publish_error"           # 发布错误提示
SS_PUB_SIG = "sch_publish_sig"             # 确认对应的（轮次, 方案）
SS_PUB_RUN = "sch_publish_run"             # 发布区初始化时的轮次

CASE_CODES = {CASE_A: "A", CASE_B: "B"}

LOAD_KW = {"machines": ("M3", "M4"), "workers": tuple(b.LOAD["workers"])}

SUMMARY_COLS = ["方案", "求解与校验状态", "按时单数", "总加权延期（加权分钟）",
                "最晚完工", "变动工序数", "M4 占用/可用分钟", "W3 占用/可用分钟"]


# ---------------------------------------------------------------- 小工具（纯函数）

def _support_window() -> tuple:
    """支援时段（分钟坐标）：11:00–12:00 对应 180–240。"""
    seg = a.WINDOWS[0][1][0]
    return int(seg[0]), int(seg[1])


def _span(snap: dict, wins) -> str:
    """把区间列表转成班内时刻文本；空列表返回“—”。"""
    if not wins:
        return "—"
    return "、".join(f"{sc.hhmm(snap, int(s))}–{sc.hhmm(snap, int(e))}" for s, e in wins)


def _support_text(snap: dict) -> str:
    lo, hi = _support_window()
    return f"{sc.hhmm(snap, lo)}–{sc.hhmm(snap, hi)}"


def _num_text(v) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else f"{v:g}"
    return str(v)


def init_state(ss) -> None:
    """初始化会话键（不预置工况，默认由单选的 index=0 给出）。"""
    ss.setdefault(SS_BASE, None)
    ss.setdefault(SS_ROWS, None)
    ss.setdefault(SS_ERR, "")
    ss.setdefault(SS_FOR, None)
    ss.setdefault(SS_CASE_SAVED, None)
    ss.setdefault(SS_RUN, None)
    ss.setdefault(SS_PUB_RECEIPT, None)
    ss.setdefault(SS_PUB_ERR, "")
    ss.setdefault(SS_PUB_SIG, None)
    ss.setdefault(SS_PUB_RUN, None)


def _clear_pub_inputs(ss) -> None:
    """清除发布确认、原因、旧回执与错误（确认须对应当前轮次与方案）。"""
    ss[SS_PUB_REASON] = ""
    ss[SS_PUB_OK] = False
    ss[SS_PUB_RECEIPT] = None
    ss[SS_PUB_ERR] = ""


def clear_result(ss) -> None:
    """清除旧基准、旧候选结果、旧建议、旧错误与发布确认/回执；不动所选工况控件。"""
    ss[SS_BASE] = None
    ss[SS_ROWS] = None
    ss[SS_ERR] = ""
    ss[SS_FOR] = None
    ss[SS_RUN] = None
    _clear_pub_inputs(ss)
    ss[SS_PUB_SIG] = None
    ss[SS_PUB_RUN] = None


# ---------------------------------------------------------------- 快照与求解（纯函数）

def snapshot_for(case: str) -> dict:
    """返回该工况的基准快照（每次独立深拷贝，不共享可变对象）。"""
    if case == CASE_A:
        return b.snapshot_base()
    snap = a.base_snapshot()
    snap["workers"]["W3"] = [TARGET_KIND]      # 只赋予技能，不给可用时段
    return snap


def _row(label: str, kind: str, plan, usable: bool, reason: str = "", cmp=None) -> dict:
    plan = plan or {}
    state = plan.get("state") or {}
    metrics = plan.get("metrics") if usable else None
    return {
        "label": label, "kind": kind,
        "plan": plan or None, "state": state,
        "usable": bool(usable), "reason": reason, "cmp": cmp,
        "metrics": metrics,
        "changed_ops": (cmp["summary"]["changed_ops"] if cmp else (0 if usable else None)),
    }


def base_row(base: dict) -> dict:
    """原计划行：基准参与推荐，变动数按 0 计。"""
    return _row(PLAN_BASE, "base", base, True)


def run_compare(case: str) -> dict:
    """点击一次“一键对比”：原计划 1 次 + 仅借设备 1 次 + 仅借人员 1 次 build_plan。

    返回 {"case", "base", "rows", "error"}。基准异常/不可用时停止、不试算候选；
    单个候选异常/不可用时记入该行原因并继续另一项。
    """
    out = {"case": case, "base": None, "rows": [], "error": ""}
    try:
        snap = snapshot_for(case)
        frozen = a.frozen_rows(snap)
        base = pc.build_plan(snap, frozen, PLAN_BASE, **LOAD_KW)
    except Exception as exc:  # noqa: BLE001 —— 页面给简短中文提示
        out["error"] = (f"原计划计算异常（{type(exc).__name__}）。"
                        "未继续试算候选，可点击“一键对比”重试。")
        return out
    out["base"] = base
    if not (base.get("state") or {}).get("usable"):
        why = (base.get("state") or {}).get("reason") or "未给出原因"
        out["error"] = f"原计划不可用：{why}。未继续试算候选，可点击“一键对比”重试。"
        return out

    specs = ((PLAN_DEVICE, "device", "machines", a.WINDOWS[0][1]),
             (PLAN_WORKER, "worker", "workers", b.WINDOWS[0][1]))
    for label, kind, side, wins in specs:
        try:
            trial = copy.deepcopy(base["snapshot"])
            if side == "machines":
                trial["availability"]["machines"][a.SPARE] = copy.deepcopy(wins)
            else:
                trial["availability"]["workers"]["W3"] = copy.deepcopy(wins)
            cand = pc.build_plan(trial, frozen, label, change_basis=base["rows"], **LOAD_KW)
        except Exception as exc:  # noqa: BLE001
            out["rows"].append(_row(label, kind, None, False,
                                    f"计算异常（{type(exc).__name__}）"))
            continue
        cstate = cand.get("state") or {}
        if not cstate.get("usable"):
            out["rows"].append(_row(label, kind, cand, False,
                                    cstate.get("reason") or "方案不可用"))
            continue
        try:
            cmp = pc.compare(base, cand)
        except Exception as exc:  # noqa: BLE001
            out["rows"].append(_row(label, kind, cand, False,
                                    f"对比计算异常（{type(exc).__name__}）"))
            continue
        out["rows"].append(_row(label, kind, cand, True, "", cmp))
    return out


# ---------------------------------------------------------------- 推荐（纯函数）

def rank_key(row: dict):
    """可用方案的比较键：总加权延期、变动工序数、最晚完工分钟（数值字段）。"""
    m = row.get("metrics") or {}
    wt_ = m.get("weighted_tardiness")
    mk = m.get("makespan")
    if wt_ is None or mk is None:
        return None
    ch = 0 if row.get("kind") == "base" else row.get("changed_ops")
    if ch is None:
        return None
    return (float(wt_), int(ch), int(mk))


def best_rows(base: dict, rows: list) -> list:
    """返回并列第一的方案行；只在本轮可用方案中比较。原计划排在最前。"""
    items = [base_row(base)] + [r for r in rows if r.get("usable") and r.get("metrics")]
    scored = []
    for i, r in enumerate(items):
        k = rank_key(r)
        if k is not None:
            scored.append((k, i, r))
    if not scored:
        return []
    best_key = min(x[0] for x in scored)
    tied = [x for x in scored if x[0] == best_key]
    tied.sort(key=lambda x: (0 if x[2]["kind"] == "base" else 1, x[1]))
    return [x[2] for x in tied]


def recommendation_text(base: dict, tied_rows: list) -> str:
    """推荐句：行动、时段、按时单数变化、加权延期变化与改动道数。"""
    bm = base.get("metrics") or {}
    b_on = bm.get("on_time") or "—"
    b_wt = _num_text(bm.get("weighted_tardiness"))
    if any(r["kind"] == "base" for r in tied_rows):
        others = [r["label"] for r in tied_rows if r["kind"] != "base"]
        extra = f"（{'、'.join(others)} 与基准并列）" if others else ""
        return (f"建议保留原计划{extra}：按时工单 {b_on}（不变），"
                f"总加权延期 {b_wt} 加权分钟（不变），不需要借设备或借人员。")
    win = _support_text(base["snapshot"])
    parts = []
    for r in tied_rows:
        m = r.get("metrics") or {}
        act = "借入备用钻床 M4" if r["kind"] == "device" else "借入钻工 W3"
        parts.append(
            f"{act}（{win}）：按时工单 {b_on} → {m.get('on_time') or '—'}，"
            f"总加权延期 {b_wt} → {_num_text(m.get('weighted_tardiness'))} 加权分钟，"
            f"改动 {r.get('changed_ops')} 道工序。")
    if len(parts) == 1:
        return "推荐：" + parts[0]
    return "两项调配并列更优，可任选其一：" + "　".join(parts)


def gap_text(plan: dict) -> str:
    """候选可用但相对原计划 0 变动时，按 eligible()、日历与排程行解释缺哪一侧。"""
    snap = plan.get("snapshot") or {}
    lo, hi = _support_window()
    win_txt = f"{sc.hhmm(snap, lo)}–{sc.hhmm(snap, hi)}"
    sh_lo, sh_hi = sc.shift_window(snap, 0)
    m_ok, w_ok = sc.eligible(snap, TARGET_KIND)
    m_open = [m for m in m_ok if rl.available_intervals(snap, "machines", m, lo, hi)]
    w_open = [w for w in w_ok if rl.available_intervals(snap, "workers", w, lo, hi)]
    parts = []
    if not m_open:
        d = []
        for m in m_ok:
            wins = rl.available_intervals(snap, "machines", m, sh_lo, sh_hi)
            if wins:
                d.append(f"{m} 首班 {_span(snap, wins)} 开放、{win_txt} 不在开放时段")
            else:
                d.append(f"{m} 未开放")
        parts.append(f"{win_txt} 窗口内没有开放的合格{TARGET_KIND}床（" + "；".join(d) + "）。")
    if not w_open:
        d = []
        for w in w_ok:
            wins = rl.available_intervals(snap, "workers", w, sh_lo, sh_hi)
            if wins:
                d.append(f"{w} 在 {win_txt} 不在岗，在岗时段 {_span(snap, wins)}")
            else:
                d.append(f"{w} 未到岗")
        parts.append(f"{win_txt} 窗口内没有在岗的合格{TARGET_KIND}工（" + "；".join(d) + "）。")
    rows = plan.get("rows") or []
    in_win = [r for r in rows if r["start"] < hi and r["end"] > lo]
    if in_win:
        occ = "；".join(
            f"{r['job']} #{r['seq']}（{r['machine']}/{r['worker']}，{r['start_hhmm']}–{r['end_hhmm']}）"
            for r in sorted(in_win, key=lambda r: (r["start"], r["job"], r["seq"])))
        occ_txt = f"窗口内实际加工占用：{occ}。"
    else:
        occ_txt = "窗口内没有实际加工占用。"
    if not parts:
        return (f"{win_txt} 窗口内设备与合格人员均在岗，但排程与基准相同；"
                f"{occ_txt}证据不足以判断其他瓶颈。")
    return "".join(parts) + f"仅调整其中一项资源未让排程提前；{occ_txt}"


# ---------------------------------------------------------------- 表格（纯函数）

def _res_cell(plan: dict, side: str, name: str) -> str:
    """资源占用/可用分钟：未列日历/无可用时段写“未开放”或“未到岗”，否则写 占用/可用。"""
    load = (plan or {}).get("load") or {}
    if not load.get("ok"):
        return "—"
    block = (load.get(side) or {}).get(name)
    if not block:
        return "—"
    if not block.get("calendar_listed") or not block.get("open"):
        return "未开放" if side == "machines" else "未到岗"
    return f"{_num_text(block.get('used_min'))}/{_num_text(block.get('capacity_min'))}"


def summary_table(base: dict, rows: list) -> pd.DataFrame:
    """三行汇总表：原计划 + 两个候选；失败行的数值列用“—”并写明原因。"""
    out = []
    for r in [base_row(base)] + list(rows):
        plan = r.get("plan") or {}
        state = r.get("state") or {}
        usable = bool(r.get("usable"))
        m = r.get("metrics") or {}
        if usable:
            solve, check = mt.state_texts(state)
            status = f"{solve}；{check}"
        else:
            status = r.get("reason") or "不可用"
        ch = r.get("changed_ops")
        out.append({
            "方案": r["label"],
            "求解与校验状态": status,
            "按时单数": (m.get("on_time") or "—") if usable else "—",
            "总加权延期（加权分钟）": _num_text(m.get("weighted_tardiness")) if usable else "—",
            "最晚完工": (m.get("makespan_hhmm") or "—") if usable else "—",
            "变动工序数": str(ch) if (usable and ch is not None) else ("0" if usable else "—"),
            "M4 占用/可用分钟": _res_cell(plan, "machines", a.SPARE) if usable else "—",
            "W3 占用/可用分钟": _res_cell(plan, "workers", "W3") if usable else "—",
        })
    return pd.DataFrame(out, columns=SUMMARY_COLS)


def _load_pair(cmp: dict):
    """返回 (基准负荷, 候选负荷, 不可用原因列表)。"""
    load = cmp.get("load") or {}
    lb = load.get("base") or {}
    lc = load.get("cand") or {}
    reasons = []
    if not lb.get("ok"):
        reasons.append("原计划：" + (lb.get("reason") or "未给出原因"))
    if not lc.get("ok"):
        reasons.append("候选：" + (lc.get("reason") or "未给出原因"))
    return lb, lc, reasons


# ---------------------------------------------------------------- 页面

def _case_facts(snap: dict) -> str:
    lo, hi = sc.shift_window(snap, 0)
    orders = snap.get("orders") or {}
    dues = "，".join(f"{j} 交期 {sc.hhmm(snap, int(orders[j]['due']))}" for j in sorted(orders))
    m3 = rl.available_intervals(snap, "machines", "M3", lo, hi)
    w1 = rl.available_intervals(snap, "workers", "W1", lo, hi)
    return (f"交期：{dues}　｜　M3 开放：{_span(snap, m3) or '未开放'}"
            f"　｜　W1 在岗：{_span(snap, w1) or '不在岗'}"
            f"　｜　支援时段：{_support_text(snap)}（借一台钻床或一名钻工，二者取其一）")


def _render_details(base: dict, row: dict) -> None:
    """一个可用候选的折叠区：逐单交期、变动工序、首班人机负荷。"""
    cmp = row["cmp"]
    st.markdown("**逐单交期（相对原计划）**")
    st.table(mt.jobs_table(cmp))
    st.markdown("**变动工序**")
    df_chg = mt.changes_table(cmp, base["snapshot"])
    if df_chg.empty:
        st.info("变动工序 0 道：各工序的设备、人员与起止时刻均与原计划相同。")
    else:
        st.table(df_chg)
    st.markdown("**首班人机负荷对照**")
    _, _, reasons = _load_pair(cmp)
    if reasons:
        st.warning("负荷报告不可用：" + "；".join(reasons) + "。逐单交期仍有效，负荷对照从略。")
    else:
        st.table(mt.load_table(cmp))
        st.table(wt.worker_load_table(cmp))


def _late_jobs(metrics: dict) -> list:
    """剩余延期工单：末道完工晚于交期的工单号（按工单号排序）。"""
    per_job = (metrics or {}).get("per_job") or {}
    late = []
    for job in sorted(per_job):
        td = per_job[job].get("tardiness")
        if td is not None and td > 0:
            late.append(job)
    return late


def _render_publish(ss, case: str, base: dict, rows: list) -> None:
    """“确认发布”区：选一份可用方案 → 预览 → 填原因 → 勾确认 → 写入 → 回执。"""
    st.markdown("#### 确认发布")
    st.caption("合成案例 · 演示发布")

    base_r = base_row(base)
    model = {"base": base_r}
    for r in rows or []:
        if r.get("usable") and r.get("kind") in ("device", "worker"):
            model[r["kind"]] = r
    order = [k for k in ("base", "device", "worker") if k in model]
    label_of = {k: model[k]["label"] for k in order}
    kind_of = {label_of[k]: k for k in order}

    tied = best_rows(base, rows or [])
    default_kind = tied[0]["kind"] if (tied and tied[0]["kind"] in model) else "base"

    run = ss.get(SS_RUN) or ""
    if not run:
        run = uuid.uuid4().hex
        ss[SS_RUN] = run

    if ss.get(SS_PUB_RUN) != run:
        ss[SS_PUB_KIND] = label_of[default_kind]
        _clear_pub_inputs(ss)
        ss[SS_PUB_RUN] = run
        ss[SS_PUB_SIG] = None
    if ss.get(SS_PUB_KIND) not in kind_of:
        ss[SS_PUB_KIND] = label_of[default_kind]
        _clear_pub_inputs(ss)

    labels = [label_of[k] for k in order]
    picked = st.radio("发布方案选择", labels, key=SS_PUB_KIND, horizontal=True,
                      label_visibility="collapsed")
    kind = kind_of[picked]
    sig = (run, kind)
    if ss.get(SS_PUB_SIG) != sig:
        _clear_pub_inputs(ss)
        ss[SS_PUB_SIG] = sig

    if len(tied) > 1:
        names = "、".join(r["label"] for r in tied if r.get("kind") in model)
        if any(r.get("kind") == "base" for r in tied):
            st.info(f"并列第一：{names}（原计划并列优先），默认选中 {label_of[default_kind]}；可改选任一可用方案。")
        else:
            st.info(f"并列第一：{names}，默认选中 {label_of[default_kind]}；可改选另一项。")

    row = model[kind]
    m = row.get("metrics") or {}
    ch = 0 if kind == "base" else row.get("changed_ops")
    late = _late_jobs(m)
    st.caption(
        f"工况：{case}　｜　选中方案：{row['label']}　｜　按时单数：{m.get('on_time', '—')}"
        f"　｜　总加权延期：{_num_text(m.get('weighted_tardiness'))} 加权分钟"
        f"　｜　最晚完工：{m.get('makespan_hhmm', '—')}"
        f"　｜　变动道数：{_num_text(ch)}"
        f"　｜　剩余延期工单：{'、'.join(late) or '无'}")

    st.text_input("发布原因", key=SS_PUB_REASON,
                  placeholder="例如：借入钻工 W3（11:00–12:00），两单均按时完工，申请发布执行。")
    st.checkbox("模拟生产副总确认", key=SS_PUB_OK)
    clicked = st.button("确认发布", key=SS_PUB_SUBMIT, type="primary")

    if clicked:
        ss[SS_PUB_RECEIPT] = None
        reason = (ss.get(SS_PUB_REASON) or "").strip()
        confirmed = bool(ss.get(SS_PUB_OK))
        missing = []
        if not reason:
            missing.append("填写发布原因")
        if not confirmed:
            missing.append("勾选“模拟生产副总确认”")
        if missing:
            ss[SS_PUB_ERR] = "请先" + "、".join(missing) + "，再点击“确认发布”。"
        else:
            err = ""
            # 提交时重新定位：核对工况、轮次与方案可用状态（均来自本轮会话结果）
            fresh = {"base": base_r}
            for r in ss.get(SS_ROWS) or []:
                if r.get("usable"):
                    fresh[r.get("kind")] = r
            target = fresh.get(kind)
            if ss.get(SS_FOR) != case:
                err = "工况已变化，请重新点击“一键对比”后再发布。"
            elif ss.get(SS_RUN) != run:
                err = "本轮对比已过期，请重新点击“一键对比”后再发布。"
            elif (target is None or not target.get("usable") or not target.get("plan")
                  or target.get("plan") is not row.get("plan")):
                err = "所选方案不可用或与本轮结果不一致，请重新对比后再发布。"
            else:
                try:
                    rec = ps.publish_version(
                        case_code=CASE_CODES.get(case, "A"), case_label=case,
                        run_id=run, row=target, base=base, reason=reason,
                        db_path=ps.DB_PATH)
                except ps.PublishRejected as exc:
                    err = str(exc)
                except ps.PlanStoreError as exc:
                    err = str(exc)
                else:
                    ss[SS_PUB_RECEIPT] = rec
            ss[SS_PUB_ERR] = err
    else:
        ss[SS_PUB_ERR] = ""

    if ss.get(SS_PUB_ERR):
        st.error(ss[SS_PUB_ERR])

    rec = ss.get(SS_PUB_RECEIPT)
    if rec:
        sign_state = rec.get("sign_state")
        # 回执重绘时按该回执版本重读签收状态（车间主管签收后不继续显示过期“待签收”）
        try:
            fresh = next((s for s in ps.list_summaries(ps.DB_PATH)
                          if int(s["version_id"]) == int(rec["version_id"])), None)
        except Exception:  # noqa: BLE001 —— 数据库不可读时保留回执缓存
            fresh = None
        if fresh is not None:
            sign_state = fresh.get("sign_state")
        sign = "待车间主管签收" if sign_state == ps.SIGN_PENDING else (sign_state or "")
        dup = "（同一轮同方案重复提交，返回已有版本，未新增记录）" if rec.get("duplicate") else ""
        st.success(
            f"已发布：版本号 {rec['version']}　｜　工况 {rec.get('case_code')}　｜　方案 {rec.get('plan_name')}"
            f"　｜　发布时间 {rec.get('published_at')}　｜　{sign}{dup}")
        st.caption(
            f"上一发布版本：{rec.get('prev_version') or '无（该工况首次发布）'}"
            f"　｜　演示确认角色：{rec.get('role')}　｜　签收状态：{sign}")


def render(ss) -> None:
    """“方案对比”场景入口；只读写 sch_decision_* 会话键。"""
    init_state(ss)
    st.markdown(f"### 排程结果　`{TITLE}`")
    saved = ss.get(SS_CASE_SAVED)
    if saved in CASES and SS_CASE not in ss:
        # 切到其他场景时该单选未渲染，控件状态会被清掉；返回时按上次所选工况恢复
        ss[SS_CASE] = saved
    case = st.radio("对比工况", CASES, index=0, key=SS_CASE,
                    label_visibility="collapsed",
                    help="两个工况各自独立比较；切换工况后需要重新点击“一键对比”。")
    ss[SS_CASE_SAVED] = case
    snap0 = snapshot_for(case)
    st.caption(_case_facts(snap0))

    if ss.get(SS_FOR) is not None and ss.get(SS_FOR) != case:
        clear_result(ss)
        st.info("已切换工况：旧建议、旧结果与错误已清除；请点击“一键对比”重新比较。")

    if st.button("一键对比", key=BTN_KEY, type="primary"):
        clear_result(ss)
        with st.spinner("正在求解原计划与两项调配候选（CP-SAT）……"):
            out = run_compare(case)
        ss[SS_BASE] = out["base"]
        ss[SS_ROWS] = out["rows"]
        ss[SS_ERR] = out["error"]
        ss[SS_FOR] = case
        if out["base"] is not None and bool((out["base"].get("state") or {}).get("usable")):
            ss[SS_RUN] = uuid.uuid4().hex      # 每轮成功对比生成一次轮次标识
        st.rerun()

    base = ss.get(SS_BASE)
    rows = ss.get(SS_ROWS)
    err = ss.get(SS_ERR) or ""
    base_usable = base is not None and bool((base.get("state") or {}).get("usable"))

    if err and not base_usable:
        st.error(err)
        if base is not None:
            solve, check = mt.state_texts(base.get("state") or {})
            st.caption(f"原计划求解与校验：{solve}　｜　{check}")
        return

    if base is None or rows is None:
        st.info("尚未对比。默认工况 A；点击“一键对比”后依次求解原计划、仅借设备 M4、仅借人员 W3"
                "（支援时段均为 11:00–12:00）。")
        return

    solve, check = mt.state_texts(base.get("state") or {})
    st.caption(f"原计划求解与校验：{solve}　｜　{check}")

    usable = [r for r in rows if r.get("usable")]
    failed = [r for r in rows if not r.get("usable")]

    st.markdown("#### 建议")
    if not usable:
        st.warning("两项调配候选均不可用，保留原计划；请查看原因后点击“一键对比”重试。")
    else:
        tied = best_rows(base, rows)
        st.success(recommendation_text(base, tied))
        for r in usable:
            if r.get("changed_ops", 0) > 0:
                st.markdown(f"• {r['label']}：{mt.conclusion_text(r['cmp'])}")
            else:
                st.markdown(f"• {r['label']}为什么没有起效：{gap_text(r['plan'])}")

    st.markdown("#### 三方案汇总")
    st.table(summary_table(base, rows))
    st.caption(
        "口径：设备与人员两列的分钟为“占用分钟/可用分钟”；“未开放”表示设备在首班没有可用时段，"
        "“未到岗”表示人员在首班没有可用时段；“0/60”表示已可用 60 分钟、占用 0 分钟。"
        "变动工序数相对原计划，原计划为 0。")

    if failed:
        for r in failed:
            st.error(f"{r['label']}：{r.get('reason') or '不可用'}")
        if usable:
            ok_txt = "、".join(r["label"] for r in usable)
            bad_txt = "、".join(r["label"] for r in failed)
            st.caption(f"比较范围：{ok_txt} 可用并参与推荐；{bad_txt} 未参与推荐（原因见上）。")
        else:
            st.caption("比较范围：仅原计划可用；两项调配候选均未成功。")
            st.table(wt.base_jobs_table(base))

    for r in usable:
        with st.expander(f"{r['label']} · 相对原计划的逐单交期、变动工序与首班负荷",
                         expanded=False):
            _render_details(base, r)

    if ss.get(SS_FOR) == case and base_usable:
        _render_publish(ss, case, base, rows)
