# -*- coding: utf-8 -*-
"""决赛第 09g-2 步｜已发布计划：历史版本查看与恢复为当前计划。

* 入口：排程结果页的调配场景末尾“已发布计划”（schedule_page.render 调用本模块）。
* 只读 SQLite：筛选浏览用 plan_store.list_summaries()，选中某版才用
  plan_store.read_version() 取正文；自动载入、手动恢复共用 load_and_verify()。
* 历史操作（筛选、查看、恢复）零求解、零写入；数据库内容不被修改。
* 独立会话键（均为 sch_history_*）：
    sch_history_initialized   新会话初始化标记
    sch_history_current_id    当前计划版本号（整数 ID）
    sch_history_current_plan  已核验的当前计划 {label, snapshot, rows, state, metrics}
    sch_history_current_meta  当前计划的版本元信息（摘要）
    sch_history_error         启动载入/恢复失败等提示（当前计划仍保留原有有效版本）
    sch_history_filter_case   工况筛选控件值（全部/A/B）
    sch_history_view_id       查看版本控件值（V000001 形式）
    sch_history_seen_receipts 本会话已处理的新发布回执版本 ID 列表
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

import decision_panel as dp
import machine_trial as mt
import plan_compare as pc
import plan_store as ps
import sched_core as sc

SCENE_HISTORY = "已发布计划"
PAGE_TITLE = "合成案例 · 已发布计划"
FILTER_ALL = "全部"
CASES = ("A", "B")

SS_INIT = "sch_history_initialized"
SS_CUR_ID = "sch_history_current_id"
SS_CUR_PLAN = "sch_history_current_plan"
SS_CUR_META = "sch_history_current_meta"
SS_ERR = "sch_history_error"
SS_FILTER = "sch_history_filter_case"      # 逻辑值（跨场景保留）
SS_VIEW = "sch_history_view_id"            # 逻辑值（跨场景保留）
SS_FILTER_W = "sch_history_filter_widget"  # 控件键
SS_VIEW_W = "sch_history_view_widget"      # 控件键
SS_SEEN = "sch_history_seen_receipts"

BTN_CURRENT = "sch_history_btn_current"
BTN_RESTORE = "sch_history_btn_restore"

_SIGN_TEXT = {ps.SIGN_PENDING: ps.SIGN_PENDING_TEXT}


# ---------------------------------------------------------------- 纯函数（便于自测）

def sign_text(state) -> str:
    """签收状态显示文本；未知状态原样展示。"""
    return _SIGN_TEXT.get(state, state or "—")


def _num_same(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 1e-6
    return a == b


def plan_from_payload(rec: dict) -> dict:
    """把已发布版本正文包装成排程展示/校验函数可用的 plan 结构。"""
    p = rec.get("payload") or {}
    return {
        "label": rec.get("plan_name") or p.get("plan_name") or "",
        "snapshot": p.get("snapshot"),
        "rows": p.get("rows"),
        "state": p.get("state") or {},
        "metrics": p.get("metrics") or {},
    }


def _meta_from_record(rec: dict) -> dict:
    return {
        "version_id": rec.get("version_id"),
        "version": rec.get("version"),
        "case_code": rec.get("case_code"),
        "case_label": rec.get("case_label"),
        "plan_name": rec.get("plan_name"),
        "published_at": rec.get("published_at"),
        "role": rec.get("role"),
        "reason": rec.get("reason"),
        "sign_state": rec.get("sign_state"),
        "prev_version": rec.get("prev_version"),
        "prev_version_id": rec.get("prev_version_id"),
    }


def _metrics_problems(stored: dict, now: dict) -> list:
    """比对已存交期指标与重算结果，返回中文差异列表。"""
    out = []
    if not isinstance(stored, dict) or not stored:
        return ["缺少已存交期指标"]
    names = {"on_time": "按时单数", "weighted_tardiness": "加权延期",
             "makespan": "最晚完工分钟", "makespan_hhmm": "最晚完工时刻"}
    for key, name in names.items():
        if not _num_same(stored.get(key), now.get(key)):
            out.append(f"{name} {stored.get(key)} → {now.get(key)}")
    sp = stored.get("per_job") or {}
    np_ = now.get("per_job") or {}
    if set(sp) != set(np_):
        out.append(f"工单集合 {sorted(sp)} → {sorted(np_)}")
        return out
    for job in sorted(np_):
        a, b = sp.get(job) or {}, np_.get(job) or {}
        for key, name in (("due", "要求交期"), ("end", "预计完工"),
                          ("tardiness", "延期分钟"), ("on_time", "按时状态")):
            if not _num_same(a.get(key), b.get(key)):
                out.append(f"{job} {name} {a.get(key)} → {b.get(key)}")
    return out


def verify_record(rec, version_id=None) -> tuple[bool, dict | None, str]:
    """合并核验：版本身份、必要字段、可用状态、独立校验、交期重算。

    返回 (ok, info, error_text)。info = {"record", "plan", "meta", "frozen", "metrics"}。
    """
    if not rec or not isinstance(rec, dict):
        return False, None, "版本不存在或数据库不可读"
    problems = []
    vid = rec.get("version_id")
    if vid is None:
        problems.append("缺少版本号")
    elif version_id is not None and int(vid) != int(version_id):
        problems.append("版本号与请求不一致")
    p = rec.get("payload")
    if not isinstance(p, dict) or not p:
        return False, None, "正文缺失或无法解析"
    required = ("snapshot", "rows", "state", "metrics", "frozen_rows",
                "base_snapshot", "base_rows", "changes")
    missing = [k for k in required if k not in p]
    if missing:
        problems.append("缺少字段：" + "、".join(missing))
    snap = p.get("snapshot")
    rows = p.get("rows")
    state = p.get("state")
    metrics = p.get("metrics")
    frozen = p.get("frozen_rows")
    if not isinstance(snap, dict) or not snap:
        problems.append("方案快照缺失")
    if not isinstance(rows, list) or not rows:
        problems.append("工序行缺失")
    if not isinstance(state, dict) or not state.get("usable"):
        problems.append("方案状态为不可用")
    if not isinstance(frozen, list):
        problems.append("冻结行缺失")
    if rec.get("case_code") is not None and p.get("case_code") not in (None, rec.get("case_code")):
        problems.append("工况与正文不一致")
    if rec.get("plan_name") is not None and p.get("plan_name") not in (None, rec.get("plan_name")):
        problems.append("方案名称与正文不一致")

    if not problems:
        try:
            problems.extend(sc.validate(snap, rows, frozen_rows=frozen))
        except Exception as exc:  # noqa: BLE001
            problems.append(f"独立校验异常（{type(exc).__name__}）")
    if not problems:
        try:
            now = pc.plan_metrics(snap, rows)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"交期重算异常（{type(exc).__name__}）")
        else:
            diffs = _metrics_problems(metrics, now)
            if diffs:
                problems.append("已存交期与重算不一致（" + "；".join(diffs) + "）")

    if problems:
        return False, None, "；".join(problems)
    info = {
        "record": rec,
        "plan": plan_from_payload(rec),
        "meta": _meta_from_record(rec),
        "frozen": frozen,
        "metrics": metrics,
    }
    return True, info, ""


def load_and_verify(version_id, db_path=None) -> tuple[bool, dict | None, str]:
    """按 ID 从数据库读取并核验（自动载入与手动恢复共用）。"""
    db = db_path if db_path is not None else ps.DB_PATH
    try:
        rec = ps.read_version(int(version_id), db)
    except Exception as exc:  # noqa: BLE001 —— 正文损坏（JSON 解析失败）等
        return False, None, f"正文读取失败（{type(exc).__name__}）"
    if rec is None:
        return False, None, "版本不存在或数据库不可读"
    return verify_record(rec, version_id=int(version_id))


# ---------------------------------------------------------------- 会话语义

def init_state(ss) -> None:
    """新会话初始化：按全库最大整数 ID 自动载入最近发布版本。

    仅在该会话第一次运行时执行；普通重绘与切换场景保留手动恢复的当前计划。
    """
    ss.setdefault(SS_SEEN, [])
    ss.setdefault(SS_ERR, "")
    if ss.get(SS_INIT):
        return
    ss[SS_INIT] = True
    ss[SS_CUR_ID] = None
    ss[SS_CUR_PLAN] = None
    ss[SS_CUR_META] = None

    summaries = ps.list_summaries(ps.DB_PATH)
    if not summaries:
        return
    latest = summaries[0]  # list_summaries 已按 ID 降序
    ok, info, err = load_and_verify(latest["version_id"])
    if ok:
        ss[SS_CUR_ID] = latest["version_id"]
        ss[SS_CUR_PLAN] = info["plan"]
        ss[SS_CUR_META] = info["meta"]
    else:
        ss[SS_ERR] = (
            f"最近发布版本 {latest['version']} 载入失败：{err}。"
            "当前计划暂未设定，请在下方手动选择有效版本并恢复。"
        )


def sync_receipt(ss) -> None:
    """09g-1 本会话新增发布时：以新回执更新当前计划；重复提交返回旧回执时不回退。"""
    rec = ss.get(dp.SS_PUB_RECEIPT)
    if not isinstance(rec, dict):
        return
    vid = rec.get("version_id")
    if vid is None:
        return
    vid = int(vid)
    seen = ss.setdefault(SS_SEEN, [])
    if vid in seen:
        return
    seen.append(vid)
    cur_id = ss.get(SS_CUR_ID)
    if cur_id is not None and vid <= int(cur_id):
        # 重复提交/旧回执：不覆盖当前计划，也不回退
        return
    ok, info, err = load_and_verify(vid)
    if ok:
        ss[SS_CUR_ID] = vid
        ss[SS_CUR_PLAN] = info["plan"]
        ss[SS_CUR_META] = info["meta"]
        ss[SS_ERR] = ""
    else:
        ss[SS_ERR] = f"新发布版本 {ps.version_label(vid)} 核验失败：{err}；当前计划保持不变。"


def _do_restore(ss, version_id: int) -> None:
    """“恢复为当前计划”按钮回调：按所选 ID 重新读取并核验，成功后一次性切换。"""
    ok, info, err = load_and_verify(version_id)
    if ok:
        ss[SS_CUR_ID] = int(version_id)
        ss[SS_CUR_PLAN] = info["plan"]
        ss[SS_CUR_META] = info["meta"]
        ss[SS_ERR] = ""
        ss[SS_VIEW] = ps.version_label(version_id)
    else:
        ss[SS_ERR] = (
            f"恢复 {ps.version_label(version_id)} 失败：{err}；当前有效计划保持不变。"
        )


def _goto_current(ss) -> None:
    """“查看当前计划”按钮回调：把查看选择切回当前版本（必要时放宽工况筛选）。"""
    cid = ss.get(SS_CUR_ID)
    if cid is None:
        return
    ss[SS_FILTER] = FILTER_ALL
    ss[SS_VIEW] = ps.version_label(int(cid))
    for k in (SS_FILTER_W, SS_VIEW_W):
        if k in ss:
            del ss[k]


# ---------------------------------------------------------------- 页面

def _render_current(ss) -> None:
    st.markdown("#### 当前计划")
    if ss.get(SS_ERR):
        st.error(ss[SS_ERR])
    cur_id = ss.get(SS_CUR_ID)
    cur_plan = ss.get(SS_CUR_PLAN)
    meta = dict(ss.get(SS_CUR_META) or {})
    if cur_id is None or not cur_plan:
        st.info("尚无当前计划：本地还没有已发布版本。请先到“方案对比”完成一次对比并发布。")
        return
    # 签收状态按当前版本从库里重读（车间主管签收后历史页重绘即可显示“已签收”）
    try:
        fresh = next((s for s in ps.list_summaries(ps.DB_PATH)
                      if int(s["version_id"]) == int(cur_id)), None)
    except Exception:  # noqa: BLE001 —— 数据库不可读时保留缓存显示
        fresh = None
    if fresh is not None and fresh.get("sign_state") != meta.get("sign_state"):
        meta["sign_state"] = fresh.get("sign_state")
        ss[SS_CUR_META] = meta
    m = cur_plan.get("metrics") or {}
    st.markdown(
        f"**版本 {meta.get('version') or ps.version_label(cur_id)}**"
        f"　｜　工况 {meta.get('case_code', '—')}（{meta.get('case_label', '—')}）"
        f"　｜　方案 {meta.get('plan_name', '—')}"
    )
    st.caption(
        f"按时单数 {m.get('on_time', '—')}　｜　加权延期 {m.get('weighted_tardiness', '—')}"
        f"　｜　最晚完工 {m.get('makespan_hhmm') or '—'}"
        f"　｜　签收状态 {sign_text(meta.get('sign_state'))}"
    )
    st.button("查看当前计划", key=BTN_CURRENT, on_click=_goto_current, args=(ss,))


def _render_list(summaries: list) -> list:
    """渲染工况筛选与版本选择，返回当前筛选后的摘要列表（ID 降序）。"""
    cases = [FILTER_ALL] + sorted({str(s.get("case_code")) for s in summaries
                                   if s.get("case_code")})
    if st.session_state.get(SS_FILTER) not in cases:
        st.session_state[SS_FILTER] = FILTER_ALL
    if SS_FILTER_W in st.session_state and st.session_state.get(SS_FILTER_W) not in cases:
        del st.session_state[SS_FILTER_W]
    flt = st.selectbox("工况筛选", cases, index=cases.index(st.session_state[SS_FILTER]),
                       key=SS_FILTER_W)
    st.session_state[SS_FILTER] = flt
    filtered = [s for s in summaries if flt == FILTER_ALL or s.get("case_code") == flt]
    return filtered


def _render_detail(ss) -> None:
    import schedule_page as sp  # 放在函数内，避免与 schedule_page 的顶层导入循环

    summaries = ps.list_summaries(ps.DB_PATH)
    if not summaries:
        st.info("本地还没有已发布计划。请先到“方案对比”完成一次对比并发布。")
        return

    st.markdown("#### 历史版本")
    filtered = _render_list(summaries)
    if not filtered:
        st.info("该工况暂无已发布版本，可切换工况筛选查看其他版本。")
        return

    labels = [s["version"] for s in filtered]

    # 版本号降序列表
    table_rows = [{
        "版本号": s["version"],
        "工况": s["case_code"],
        "方案": s["plan_name"],
        "发布时间": s["published_at"],
        "同工况上一版": s["prev_version"] or "—",
        "签收状态": sign_text(s["sign_state"]),
    } for s in filtered]
    st.dataframe(pd.DataFrame(table_rows), width="stretch", hide_index=True)

    # 版本选择：原选择失效（换筛选/新发布）时选筛选结果中最新一版（labels[0]）
    if st.session_state.get(SS_VIEW) not in labels:
        st.session_state[SS_VIEW] = labels[0]
    if SS_VIEW_W in st.session_state and st.session_state.get(SS_VIEW_W) not in labels:
        del st.session_state[SS_VIEW_W]
    cur_label = st.selectbox("版本号", labels,
                             index=labels.index(st.session_state[SS_VIEW]),
                             key=SS_VIEW_W)
    st.session_state[SS_VIEW] = cur_label
    try:
        view_id = int(str(cur_label)[1:])
    except (ValueError, TypeError):
        st.error(f"版本号 {cur_label} 无法识别。")
        return

    st.markdown(f"#### 版本详情　{cur_label}")
    try:
        rec = ps.read_version(view_id, ps.DB_PATH)
    except Exception as exc:  # noqa: BLE001 —— 正文 JSON 损坏等
        st.error(f"版本 {cur_label} 核验失败：正文读取失败（{type(exc).__name__}）。"
                 "当前计划保持不变，可查看其他版本。")
        return
    if rec is None:
        st.error(f"版本 {cur_label} 核验失败：版本不存在或数据库不可读。"
                 "当前计划保持不变，可查看其他版本。")
        return
    ok, info, err = verify_record(rec, version_id=view_id)
    if not ok:
        st.error(f"版本 {cur_label} 核验失败：{err}。当前计划保持不变，可查看其他版本。")
        return

    p = rec.get("payload") or {}
    m = p.get("metrics") or {}
    changes = p.get("changes") or []
    st.caption(
        f"发布原因：{rec.get('reason') or '—'}　｜　确认角色：{rec.get('role') or '—'}"
        f"　｜　发布时间：{rec.get('published_at') or '—'}"
        f"　｜　签收状态：{sign_text(rec.get('sign_state'))}"
        f"　｜　上一发布版本：{rec.get('prev_version') or '无'}"
    )
    st.caption(
        f"按时单数 {m.get('on_time', '—')}　｜　加权延期 {m.get('weighted_tardiness', '—')}"
        f"　｜　最晚完工 {m.get('makespan_hhmm') or '—'}　｜　变动道数 {len(changes)}"
    )

    st.markdown("**工单交期**")
    st.dataframe(sp.job_table(p), width="stretch", hide_index=True)
    st.markdown("**工序排程**（状态按该版本快照事件时刻判定）")
    st.dataframe(sp.op_table(p), width="stretch", hide_index=True)

    st.markdown("**变动明细（相对该版本发布当轮的原计划）**")
    if changes:
        st.dataframe(mt.changes_table(p, p["base_snapshot"]), width="stretch", hide_index=True)
        st.caption("设备/人员/开始/结束中任一项变化的工序才列出；上一发布版本号只用于追溯，不作比较基准。")
    else:
        st.caption("与发布当轮的原计划相比没有工序变动（零变动）。")

    if ss.get(SS_CUR_ID) == view_id:
        st.caption("该版本已是当前计划。")
    else:
        st.button("恢复为当前计划", key=BTN_RESTORE, on_click=_do_restore,
                  args=(ss, view_id))


def render(ss) -> None:
    """“已发布计划”场景入口。"""
    init_state(ss)
    sync_receipt(ss)
    st.markdown(f"### 已发布计划　`{PAGE_TITLE}`")
    st.caption("只读本地版本库：按工况与版本号回看交期、工序和变动；恢复只改变本次会话的当前计划，"
               "不改历史记录、不重新求解。")
    _render_current(ss)
    _render_detail(ss)
