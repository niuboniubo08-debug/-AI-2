# -*- coding: utf-8 -*-
"""决赛第 10a / 10b-1 / 10b-2 / 10b-3 步｜已发布计划与车间执行任务衔接。

* 入口：排程结果页调配场景末尾“车间任务”（schedule_page.render 调用本模块）。
* 版本来源：每次进入车间页或点击“刷新任务”重新查询 plan_store.list_summaries()，
  取全库最大整数 version_id，再用 plan_history.load_and_verify(version_id, DB_PATH)
  读取并核验；任务只来自该最新发布版正文，不读试算结果、历史查看选择或发布回执，
  也不因本会话“当前计划”手动恢复旧版而改变。
* 10a：只读任务表与三筛选；10b-1：模拟车间主管签收整个版本（workshop_store.signoff_version），
  筛选命中的待开工/未冻结/尚未开工任务可由工人确认开工（workshop_store.start_task），
  签收与开工写入由 workshop_store 的事务保护（旧页面提交旧版本被拒、重复请求返回首次结果、
  人机占用冲突拦截、异常整笔回滚）；本页本身零求解、不调用发布接口。
* 10b-2：已开工且未完工的任务可由工人录入完成总数/合格数/不合格数并确认完工
  （workshop_store.complete_task）：写入实际完工时间与数量到 task_completions；
  任务表新增“实际完工时间、完成数量、合格数量、不合格数量”列，报工状态区分
  未报工 / 已开工 / 已完工；完工后同版人员与设备资源释放，可开工后续共用资源的任务。
  本步不推断工单交付、不计算剩余工时、不重算交期、不自动重排。
* 10b-3：已开工任务可暂停（设备故障 / 其他暂停），暂停任务可恢复
  （workshop_store.pause_task / resume_task）：每次暂停独立记录到 task_pauses，
  保存原因、暂停时间、暂停时累计已做件数（可空）、恢复时间与故障恢复确认结果；
  报工状态增加“已暂停”（恢复回到“已开工”，保留原始开工时间），任务表展示
  当前暂停原因与累计暂停时长；暂停期间仍占用人机，仅成功完工释放；
  “设备故障”恢复须工人勾选“设备已复位、试切合格、产能已恢复”。本步不涉及
  跨版本故障接续、维修工单、人员改派、剩余工时或动态重排。
* 10c-1：车间任务内增加水平单选“报工操作 / 进度监控”（默认报工操作，workshop_monitor.py
  展示）。两视图共享 attach_report_state() 生成的全版任务表、同版暂停记录与本次刷新时刻；
  监控视图在报工筛选前接管并只读展示全版概览、当前暂停、人机占用、工单进度与工序明细；
  签收与各类报工按钮只在报工操作视图。页头显示统计截至时间。查看、切换、筛选与刷新
  零写库、零求解。
* 任务标识：(version_id, job, seq)，其中 version_id 与 seq 为整数；任务表保留原始
  开始/结束分钟供报工计算，界面只显示计划值。
* 会话键（均为 workshop_*）：
    workshop_refresh_btn   刷新任务按钮
    workshop_person/machine/status   筛选控件（默认全部；换版本时重置）
    workshop_version_id    当前筛选控件对应的版本 ID
    workshop_sign_btn      模拟车间主管签收按钮
    workshop_start_sel / workshop_start_btn   待开工工序选择 / 确认开工按钮
    workshop_done_sel      已开工待完工工序选择控件（独立键）
    workshop_done_total/qual/bad   完成总数/合格数量/不合格数量输入（独立键）
    workshop_done_target   数量输入当前对应的工序选择（切换任务时清空数量输入）
    workshop_done_btn      确认完工按钮
    workshop_pause_sel / workshop_pause_reason / workshop_pause_qty / workshop_pause_btn
                           待暂停工序选择 / 暂停原因 / 暂停时累计已做件数 / 确认暂停按钮
    workshop_resume_sel / workshop_resume_chk / workshop_resume_btn
                           待恢复工序选择 / 设备恢复确认勾选 / 确认恢复按钮
    workshop_msg / workshop_err   最近一次签收/开工/完工/暂停/恢复回调的回执与错误（仅显示）
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

import plan_history as hp
import plan_store as ps
import workshop_monitor as wm
import workshop_store as wst

SCENE_WORKSHOP = "车间任务"
PAGE_TITLE = "合成案例 · 车间任务"
VERIFY_HEAD = "最新发布版"
FILTER_ALL = "全部"
NO_DATA_HINT = "本地还没有已发布计划，请先到“方案对比”完成一次对比并发布。"
SIGN_PENDING_HINT = "待主管签收，仅供核对"
STATUS_NOTE = "计划状态按发布快照的事件时刻推算，实际进度待报工。"

KEY_REFRESH = "workshop_refresh_btn"
KEY_PERSON = "workshop_person"
KEY_MACHINE = "workshop_machine"
KEY_STATUS = "workshop_status"
SS_VER = "workshop_version_id"
KEY_SIGN = "workshop_sign_btn"
KEY_START_SEL = "workshop_start_sel"
KEY_START_BTN = "workshop_start_btn"
KEY_DONE_SEL = "workshop_done_sel"
KEY_DONE_TOTAL = "workshop_done_total"
KEY_DONE_QUAL = "workshop_done_qual"
KEY_DONE_BAD = "workshop_done_bad"
KEY_DONE_BTN = "workshop_done_btn"
SS_DONE_TARGET = "workshop_done_target"
# 10b-3 暂停 / 恢复控件键与会话键
KEY_PAUSE_SEL = "workshop_pause_sel"
KEY_PAUSE_REASON = "workshop_pause_reason"
KEY_PAUSE_QTY = "workshop_pause_qty"
KEY_PAUSE_BTN = "workshop_pause_btn"
KEY_RESUME_SEL = "workshop_resume_sel"
KEY_RESUME_CHK = "workshop_resume_chk"
KEY_RESUME_BTN = "workshop_resume_btn"
SS_PAUSE_TARGET = "workshop_pause_target"
SS_RESUME_TARGET = "workshop_resume_target"
SS_MSG = "workshop_msg"
SS_ERR = "workshop_err"

# 任务数据列（纯函数输出，保留内部标识与原分钟坐标）
TASK_COLS = [
    "版本ID", "版本号", "工单", "工序号", "工种", "设备", "计划人员",
    "计划开始", "计划结束", "计划工时（分钟）", "计划状态", "冻结",
    "开始分钟", "结束分钟",
]
# 报工状态列（10b-2；保持为任务表的最后 6 列）
REPORT_COLS = ["报工状态", "实际开工时间", "实际完工时间", "完成数量", "合格数量", "不合格数量"]
# 暂停展示列（10b-3，位于 REPORT_COLS 之前）
PAUSE_COLS = ["当前暂停原因", "累计暂停时长（分钟）", "实际人员", "实际设备"]
# 车间页面显示列（“实际人员/实际设备”为内部列，不上表）
DISPLAY_COLS = [
    "版本号", "工单", "工序号", "工种", "设备", "计划人员", "计划开始",
    "计划结束", "计划工时（分钟）", "计划状态", "冻结",
    "当前暂停原因", "累计暂停时长（分钟）",
    "报工状态", "实际开工时间",
    "实际完工时间", "完成数量", "合格数量", "不合格数量",
]
# 完工报工的三个数量输入键（切换任务/版本时清理）
DONE_QTY_KEYS = (KEY_DONE_TOTAL, KEY_DONE_QUAL, KEY_DONE_BAD)
PAUSE_OPTION_KEYS = (KEY_PAUSE_SEL, KEY_PAUSE_REASON, KEY_PAUSE_QTY)
RESUME_OPTION_KEYS = (KEY_RESUME_SEL, KEY_RESUME_CHK)
# 可用于开工确认的条件：计划状态待开工、未冻结、尚无开工记录
ELIGIBLE_STATUS = "待开工"
FROZEN_TEXT = "冻结"
_STATUS_ORDER = {"已完成": 0, "进行中": 1, "待开工": 2}


# ---------------------------------------------------------------- 纯函数（便于自测）

def make_identity(version_id, job, seq) -> tuple[int, str, int]:
    """稳定任务标识 (version_id, job, seq)；版本 ID 与工序号为整数。"""
    return int(version_id), str(job), int(seq)


def row_identity(row) -> tuple[int, str, int]:
    """从任务行（dict / pandas.Series）取稳定标识。"""
    return int(row["版本ID"]), str(row["工单"]), int(row["工序号"])


def build_tasks(plan: dict, version_id, ops=None) -> tuple[pd.DataFrame, list]:
    """从一份已核验方案生成任务表。

    ops 为工序表（schedule_page.op_table(plan) 的结果）；调用方传入可避免循环导入，
    不传时在此按需导入 schedule_page 生成。返回 (任务 DataFrame, 问题列表)；
    标识重复时问题列表非空且 DataFrame 为空（调用方应停止展示该版任务）。
    """
    if ops is None:
        import schedule_page as sp  # 局部导入，避免与 schedule_page 顶层导入循环
        ops = sp.op_table(plan)
    vid = int(version_id)
    records = ops.to_dict("records") if isinstance(ops, pd.DataFrame) else list(ops or [])
    version_label = ps.version_label(vid)

    identities: dict[tuple[int, str, int], int] = {}
    rows = []
    for r in records:
        job = str(r["工单"])
        seq = int(r["工序号"])
        key = make_identity(vid, job, seq)
        identities[key] = identities.get(key, 0) + 1
        rows.append({
            "版本ID": vid,
            "版本号": version_label,
            "工单": job,
            "工序号": seq,
            "工种": r.get("工种", ""),
            "设备": r.get("设备", ""),
            "计划人员": r.get("人员", ""),
            "计划开始": r.get("开始", ""),
            "计划结束": r.get("结束", ""),
            "计划工时（分钟）": int(r.get("工时分钟", 0)),
            "计划状态": r.get("状态", ""),
            "冻结": r.get("冻结", ""),
            "开始分钟": int(r["开始分钟"]),
            "结束分钟": int(r["结束分钟"]),
        })

    dups = sorted((k, n) for k, n in identities.items() if n > 1)
    if dups:
        desc = "、".join(
            f"版本 {ps.version_label(k[0])} / {k[1]} 第 {k[2]} 道（{n} 行）" for k, n in dups
        )
        return pd.DataFrame(columns=TASK_COLS), [f"任务标识重复：{desc}"]
    if not rows:
        return pd.DataFrame(columns=TASK_COLS), []

    rows.sort(key=lambda x: (x["开始分钟"], x["工单"], x["工序号"]))
    return pd.DataFrame(rows, columns=TASK_COLS), []


def filter_tasks(df: pd.DataFrame, person=FILTER_ALL, machine=FILTER_ALL,
                 status=FILTER_ALL) -> pd.DataFrame:
    """按人员/设备/计划状态组合筛选，保持按计划开始时间、工单、工序号排序。"""
    out = df
    if person and person != FILTER_ALL:
        out = out[out["计划人员"] == person]
    if machine and machine != FILTER_ALL:
        out = out[out["设备"] == machine]
    if status and status != FILTER_ALL:
        out = out[out["计划状态"] == status]
    if len(out):
        out = out.sort_values(["开始分钟", "工单", "工序号"], kind="mergesort")
    return out.reset_index(drop=True)


def find_task(df: pd.DataFrame, version_id, job, seq) -> pd.DataFrame:
    """按稳定标识 (version_id, job, seq) 在任意筛选/重排结果中定位任务。"""
    if df is None or len(df) == 0:
        return df.iloc[0:0] if df is not None else pd.DataFrame(columns=TASK_COLS)
    mask = (
        (df["版本ID"].astype(int) == int(version_id))
        & (df["工单"].astype(str) == str(job))
        & (df["工序号"].astype(int) == int(seq))
    )
    return df[mask]


def _options(df: pd.DataFrame, col: str) -> list:
    vals = [str(v) for v in df[col].dropna().tolist() if str(v)]
    uniq = set(vals)
    if col == "计划状态":
        ordered = sorted(uniq, key=lambda x: (_STATUS_ORDER.get(x, 9), x))
    else:
        ordered = sorted(uniq)
    return [FILTER_ALL] + ordered


# ---------------------------------------------------------------- 页面

def _render_header(ss, info: dict, version_id: int, nowdt=None) -> None:
    meta = info.get("meta") or {}
    version = meta.get("version") or ps.version_label(version_id)
    st.markdown(f"### 车间任务　`{PAGE_TITLE}`")
    st.markdown(f"#### {VERIFY_HEAD}　{version}")
    st.caption(
        f"版本号：{version}　｜　工况：{meta.get('case_code', '—')}"
        f"　｜　方案：{meta.get('plan_name', '—')}"
        f"　｜　发布时间：{meta.get('published_at', '—')}"
        f"　｜　主管签收状态：{hp.sign_text(meta.get('sign_state'))}"
    )
    if nowdt is not None:
        st.caption(
            f"统计截至时间：{wm.as_of_text(nowdt)}（本次刷新时刻；"
            "进行中暂停的本次持续时长与累计暂停分钟均计至此刻）"
        )
    if meta.get("sign_state") == ps.SIGN_PENDING:
        st.warning(f"签收状态：{hp.sign_text(meta.get('sign_state'))}；{SIGN_PENDING_HINT}")
    cur_id = ss.get(hp.SS_CUR_ID)
    if cur_id is not None and int(cur_id) != int(version_id):
        st.warning(
            f"提示：本会话“已发布计划”的当前计划为 {ps.version_label(int(cur_id))}，"
            f"与车间采用的最新发布版 {version} 不同；车间任务以最新发布版为准。"
        )


def _select(label, key, options, ss):
    cur = ss.get(key, FILTER_ALL)
    if cur not in options:
        if key in ss:
            del ss[key]
        cur = FILTER_ALL
    return st.selectbox(label, options, index=options.index(cur), key=key)


def _as_dt(value):
    """把 ISO 时间字符串或 datetime 转成 datetime（保留时区信息）。"""
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).strip())


def _now_dt(now=None):
    """当前时刻（带本地时区）；now 可注入 datetime 或 ISO 字符串便于测试。"""
    if now is None:
        return datetime.now().astimezone()
    return _as_dt(now)


def _fmt_minutes(v) -> str:
    """分钟数显示：整数去掉小数位，其余保留至多两位；空值留空。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    if str(v).strip() in ("", "None", "nan"):
        return ""
    try:
        num = float(v)
    except (TypeError, ValueError):
        return str(v)
    if abs(num - round(num)) < 1e-9:
        return str(int(round(num)))
    return f"{num:.2f}".rstrip("0").rstrip(".")


def _clean_minutes(v: float):
    return int(round(v)) if abs(v - round(v)) < 1e-9 else round(v, 2)


def pause_minutes(pauses, now=None):
    """累计暂停时长（分钟）：各段 resumed_at - paused_at 求和，进行中那段计至 now。"""
    total = 0.0
    n = _now_dt(now)
    for p in (pauses or []):
        start = _as_dt(p.get("paused_at"))
        end = _as_dt(p["resumed_at"]) if p.get("resumed_at") else n
        total += max(0.0, (end - start).total_seconds() / 60.0)
    return _clean_minutes(total)


def open_pause_of(pauses):
    """某任务当前尚未恢复的暂停记录（没有则 None）。"""
    for p in reversed(list(pauses or [])):
        if not p.get("resumed_at"):
            return p
    return None


def pause_record_text(p, now=None) -> dict:
    """把一条暂停记录整理成明细表用的 dict（纯函数，不改入参）。"""
    n = _now_dt(now)
    start = _as_dt(p.get("paused_at"))
    end = _as_dt(p["resumed_at"]) if p.get("resumed_at") else n
    minutes = _clean_minutes(max(0.0, (end - start).total_seconds() / 60.0))
    return {
        "暂停编号": int(p["pause_id"]),
        "工单": str(p.get("job", "")),
        "工序号": int(p.get("seq", 0)),
        "原因": str(p.get("reason", "")),
        "暂停时间": str(p.get("paused_at", "")),
        "已做件数（暂停时累计）": "未填" if p.get("done_qty") is None else int(p["done_qty"]),
        "恢复时间": str(p["resumed_at"]) if p.get("resumed_at") else "进行中",
        "暂停时长（分钟）": minutes,
        "故障恢复确认": str(p["fault_confirm"]) if p.get("fault_confirm") else "—",
    }


def attach_report_state(df: pd.DataFrame, starts: dict, completions=None,
                        pauses=None, now=None) -> pd.DataFrame:
    """在任务表上追加报工状态列（纯函数，不改入参；10b-3 增加暂停列）。

    starts 为 workshop_store.starts_for_version 的结果 {(job, seq): {...}}；
    completions 为 workshop_store.completions_for_version 的结果（缺省视为空）；
    pauses 为 workshop_store.pauses_for_version 的列表（缺省视为空）；
    now 为“截至时刻”，用于进行中暂停的累计时长（缺省取当前本地时刻）。
    报工状态：无开工记录 → “未报工”；已开工未完工未暂停 → “已开工”；
    有未恢复的暂停记录 → “已暂停”；已完工 → “已完工”。
    没有实际记录的时间与数量一律留空，不用计划值补齐。
    """
    comp = completions or {}
    pmap: dict[tuple[str, int], list] = {}
    for p in (pauses or []):
        pmap.setdefault((str(p["job"]), int(p["seq"])), []).append(p)
    nowdt = _now_dt(now)
    out = df.copy()
    if len(out) == 0:
        for col in PAUSE_COLS + REPORT_COLS:
            out[col] = pd.Series(dtype="object")
        return out
    status_col, start_col, done_col = [], [], []
    total_col, qual_col, bad_col = [], [], []
    reason_col, minutes_col, worker_col, machine_col = [], [], [], []
    for _, r in out.iterrows():
        key = (str(r["工单"]), int(r["工序号"]))
        srec = starts.get(key)
        crec = comp.get(key)
        plist = pmap.get(key, [])
        open_row = None if crec else open_pause_of(plist)
        start_col.append(str(srec.get("started_at", "")) if srec else "")
        worker_col.append(str(srec.get("worker", "")) if srec else "")
        machine_col.append(str(srec.get("machine", "")) if srec else "")
        reason_col.append(str(open_row.get("reason", "")) if open_row is not None else "")
        minutes_col.append(pause_minutes(plist, nowdt) if plist else 0)
        if crec:
            status_col.append(wst.COMPLETED)
            done_col.append(str(crec.get("completed_at", "")))
            total_col.append(int(crec["total"]))
            qual_col.append(int(crec["qualified"]))
            bad_col.append(int(crec["unqualified"]))
        elif open_row is not None:
            status_col.append(wst.PAUSED)
            done_col.append("")
            total_col.append("")
            qual_col.append("")
            bad_col.append("")
        elif srec:
            status_col.append(wst.STARTED)
            done_col.append("")
            total_col.append("")
            qual_col.append("")
            bad_col.append("")
        else:
            status_col.append(wst.NOT_STARTED)
            done_col.append("")
            total_col.append("")
            qual_col.append("")
            bad_col.append("")
    out["当前暂停原因"] = reason_col
    out["累计暂停时长（分钟）"] = minutes_col
    out["实际人员"] = worker_col
    out["实际设备"] = machine_col
    out["报工状态"] = status_col
    out["实际开工时间"] = start_col
    out["实际完工时间"] = done_col
    out["完成数量"] = total_col
    out["合格数量"] = qual_col
    out["不合格数量"] = bad_col
    return out


def done_candidates(shown: pd.DataFrame) -> pd.DataFrame:
    """可完工候选：已开工且尚未完工（只取当前筛选命中的任务；暂停中不在其中）。"""
    if shown is None or len(shown) == 0:
        return pd.DataFrame(columns=list(DISPLAY_COLS))
    mask = shown["报工状态"] == wst.STARTED
    return shown[mask].reset_index(drop=True)


def pause_candidates(shown: pd.DataFrame) -> pd.DataFrame:
    """可暂停候选：目前处于“已开工”（未暂停、未完工）的任务。"""
    if shown is None or len(shown) == 0:
        return pd.DataFrame(columns=list(DISPLAY_COLS))
    mask = shown["报工状态"] == wst.STARTED
    return shown[mask].reset_index(drop=True)


def resume_candidates(shown: pd.DataFrame) -> pd.DataFrame:
    """可恢复候选：目前处于“已暂停”（存在未恢复暂停记录）的任务。"""
    if shown is None or len(shown) == 0:
        return pd.DataFrame(columns=list(DISPLAY_COLS))
    mask = shown["报工状态"] == wst.PAUSED
    return shown[mask].reset_index(drop=True)


def _worker_of(r) -> str:
    v = r.get("实际人员", "") if hasattr(r, "get") else ""
    return str(v) if str(v).strip() else str(r.get("计划人员", ""))


def _device_of(r) -> str:
    v = r.get("实际设备", "") if hasattr(r, "get") else ""
    return str(v) if str(v).strip() else str(r.get("设备", ""))


def done_option_label(r) -> str:
    """完工下拉选项文字：版本、工单、工序号、设备、人员、实际开工时间、计划起止。"""
    return (
        f"{r['版本号']}｜{r['工单']} 第 {int(r['工序号'])} 道｜设备 {_device_of(r)}"
        f"｜人员 {_worker_of(r)}｜实际开工 {r['实际开工时间']}"
        f"｜计划 {r['计划开始']}–{r['计划结束']}"
    )


def pause_option_label(r) -> str:
    """暂停下拉选项文字：版本、工单、工序号、设备、人员、实际开工、计划起止。"""
    return (
        f"{r['版本号']}｜{r['工单']} 第 {int(r['工序号'])} 道｜设备 {_device_of(r)}"
        f"｜人员 {_worker_of(r)}｜实际开工 {r['实际开工时间']}"
        f"｜计划 {r['计划开始']}–{r['计划结束']}"
    )


def resume_option_label(r) -> str:
    """恢复下拉选项文字：版本、工单、工序号、设备、人员、暂停原因、已暂停分钟。"""
    return (
        f"{r['版本号']}｜{r['工单']} 第 {int(r['工序号'])} 道｜设备 {_device_of(r)}"
        f"｜人员 {_worker_of(r)}｜暂停原因 {r['当前暂停原因']}"
        f"｜已暂停 {_fmt_minutes(r['累计暂停时长（分钟）'])} 分钟"
    )


def eligible_candidates(shown: pd.DataFrame) -> pd.DataFrame:
    """可开工候选：计划状态待开工、未冻结、尚无开工记录（只取当前筛选命中的任务）。"""
    if shown is None or len(shown) == 0:
        return pd.DataFrame(columns=list(DISPLAY_COLS))
    mask = (
        (shown["计划状态"] == ELIGIBLE_STATUS)
        & (shown["冻结"] != FROZEN_TEXT)
        & (shown["报工状态"] == wst.NOT_STARTED)
    )
    return shown[mask].reset_index(drop=True)


def start_option_label(r) -> str:
    """开工下拉选项文字：版本、工单、工序号、工种、设备、计划人员、计划起止。"""
    return (
        f"{r['版本号']}｜{r['工单']} 第 {int(r['工序号'])} 道｜{r['工种']}｜"
        f"设备 {r['设备']}｜计划人员 {r['计划人员']}｜{r['计划开始']}–{r['计划结束']}"
    )


def _on_sign(ss, version_id) -> None:
    """签收回调：绑定渲染时的版本 ID；成功/失败都只写会话回执，由下一次渲染显示。"""
    ss[SS_MSG] = ""
    ss[SS_ERR] = ""
    try:
        rec = wst.signoff_version(int(version_id), ps.DB_PATH)
    except wst.WorkshopError as exc:
        ss[SS_ERR] = str(exc)
        return
    # 首次签收成功后由页头的“已签收”状态块展示角色与时间；重复提交时补充提示
    if rec.get("duplicate"):
        ss[SS_MSG] = (
            f"已签收（重复提交，返回首次签收记录）：版本 {rec['version']}"
            f"　｜　签收角色：{rec['role']}　｜　签收时间：{rec['signed_at']}"
        )
    else:
        ss[SS_MSG] = ""


def _on_start(ss, version_id, job, seq) -> None:
    """开工回调：绑定渲染时的版本与目标 (version_id, job, seq)。"""
    ss[SS_MSG] = ""
    ss[SS_ERR] = ""
    try:
        rec = wst.start_task(int(version_id), str(job), int(seq), ps.DB_PATH)
    except wst.WorkshopError as exc:
        ss[SS_ERR] = str(exc)
        return
    extra = "（重复提交，返回首次开工记录）" if rec.get("duplicate") else ""
    ss[SS_MSG] = (
        f"开工已记录：版本 {rec['version']}　｜　工单 {rec['job']} 第 {rec['seq']} 道"
        f"　｜　人员 {rec['worker']}　｜　设备 {rec['machine']}"
        f"　｜　实际开工时间：{rec['started_at']}{extra}"
    )


def _on_complete(ss, version_id, job, seq) -> None:
    """完工回调：绑定渲染时的版本与目标 (version_id, job, seq)；数量取自输入控件。"""
    ss[SS_MSG] = ""
    ss[SS_ERR] = ""
    total = ss.get(KEY_DONE_TOTAL, "")
    qualified = ss.get(KEY_DONE_QUAL, "")
    unqualified = ss.get(KEY_DONE_BAD, "")
    try:
        rec = wst.complete_task(
            int(version_id), str(job), int(seq),
            total, qualified, unqualified, ps.DB_PATH,
        )
    except wst.WorkshopError as exc:
        ss[SS_ERR] = str(exc)
        return
    extra = "（重复提交，返回首次完工记录）" if rec.get("duplicate") else ""
    ss[SS_MSG] = (
        f"完工已记录：版本 {rec['version']}　｜　工单 {rec['job']} 第 {rec['seq']} 道"
        f"　｜　人员 {rec['worker']}　｜　设备 {rec['machine']}"
        f"　｜　实际完工时间：{rec['completed_at']}"
        f"　｜　完成 {rec['total']} / 合格 {rec['qualified']} / 不合格 {rec['unqualified']}{extra}"
    )
    # 提交后清空数量输入，避免把同一组数字误用于下一道工序
    for k in DONE_QTY_KEYS:
        ss[k] = ""
    ss[SS_DONE_TARGET] = None


def _on_pause(ss, version_id, job, seq, expected_pause_id) -> None:
    """暂停回调：绑定渲染时的版本与目标 (version_id, job, seq, 上一条暂停 ID)。"""
    ss[SS_MSG] = ""
    ss[SS_ERR] = ""
    reason = ss.get(KEY_PAUSE_REASON, "") or ""
    qty_raw = ss.get(KEY_PAUSE_QTY, "")
    qty = qty_raw if str(qty_raw).strip() != "" else None
    try:
        rec = wst.pause_task(
            int(version_id), str(job), int(seq), reason, qty,
            expected_pause_id, ps.DB_PATH,
        )
    except wst.WorkshopError as exc:
        ss[SS_ERR] = str(exc)
        return
    extra = "（重复提交，返回首次暂停记录）" if rec.get("duplicate") else ""
    done_txt = "未填" if rec.get("done_qty") is None else f"{rec['done_qty']} 件"
    ss[SS_MSG] = (
        f"暂停已记录：版本 {rec['version']}　｜　工单 {rec['job']} 第 {rec['seq']} 道"
        f"　｜　设备 {rec['machine']}　｜　人员 {rec['worker']}"
        f"　｜　暂停编号 #{rec['pause_id']}　｜　原因 {rec['reason']}"
        f"　｜　暂停时间 {rec['paused_at']}　｜　暂停时累计已做：{done_txt}{extra}"
    )
    # 暂停成功后该任务变为“已暂停”：清除待暂停选择/原因/数量，等待重新选择
    for k in PAUSE_OPTION_KEYS:
        ss.pop(k, None)
    ss[SS_PAUSE_TARGET] = None


def _on_resume(ss, version_id, job, seq, pause_id) -> None:
    """恢复回调：绑定渲染时的版本、目标与具体暂停记录；故障确认取当前勾选值。"""
    ss[SS_MSG] = ""
    ss[SS_ERR] = ""
    fault_checked = bool(ss.get(KEY_RESUME_CHK, False))
    try:
        rec = wst.resume_task(
            int(version_id), str(job), int(seq), int(pause_id),
            fault_checked, ps.DB_PATH,
        )
    except wst.WorkshopError as exc:
        ss[SS_ERR] = str(exc)
        return
    extra = "（重复提交，返回首次恢复记录）" if rec.get("duplicate") else ""
    confirm = rec.get("fault_confirm")
    confirm_txt = f"设备恢复确认：{confirm}" if confirm else "设备恢复确认：不适用"
    ss[SS_MSG] = (
        f"恢复已记录：版本 {rec['version']}　｜　工单 {rec['job']} 第 {rec['seq']} 道"
        f"　｜　设备 {rec['machine']}　｜　人员 {rec['worker']}"
        f"　｜　暂停编号 #{rec['pause_id']}　｜　原因 {rec['reason']}"
        f"　｜　暂停时间 {rec['paused_at']}　｜　恢复时间 {rec['resumed_at']}"
        f"　｜　{confirm_txt}{extra}"
    )
    # 恢复成功后该任务回到“已开工”：清除恢复选择与故障确认勾选
    for k in RESUME_OPTION_KEYS:
        ss.pop(k, None)
    ss[SS_RESUME_TARGET] = None


def _clear_monitor_filters(ss) -> None:
    for k in (wm.KEY_MON_JOB, wm.KEY_MON_STATUS, wm.SS_MON_JOB, wm.SS_MON_STATUS):
        ss.pop(k, None)


def render(ss) -> None:
    """“车间任务”场景入口：最新发布版快照 → 任务表 → 报工操作，或进度监控（10c-1）。"""
    ss.setdefault(SS_MSG, "")
    ss.setdefault(SS_ERR, "")
    st.button("刷新任务", key=KEY_REFRESH)

    summaries = ps.list_summaries(ps.DB_PATH)
    if not summaries:
        st.markdown(f"### 车间任务　`{PAGE_TITLE}`")
        ss[SS_VER] = None
        _clear_monitor_filters(ss)
        st.info(NO_DATA_HINT)
        return

    latest = max(summaries, key=lambda s: int(s["version_id"]))
    vid = int(latest["version_id"])
    version = latest.get("version") or ps.version_label(vid)
    ok, info, err = hp.load_and_verify(vid, ps.DB_PATH)
    if not ok or not info:
        st.markdown(f"### 车间任务　`{PAGE_TITLE}`")
        st.markdown(f"#### {VERIFY_HEAD}　{version}")
        ss[SS_VER] = None
        _clear_monitor_filters(ss)
        st.error(f"版本 {version} 核验失败：{err}。任务区已清空，不会自动回退到旧版。")
        return

    # 换版本时重置筛选控件与报工表单（在控件实例化前删除旧键）
    if ss.get(SS_VER) != vid:
        for k in (KEY_PERSON, KEY_MACHINE, KEY_STATUS,
                  KEY_START_SEL, KEY_DONE_SEL, SS_DONE_TARGET, *DONE_QTY_KEYS,
                  *PAUSE_OPTION_KEYS, *RESUME_OPTION_KEYS,
                  wm.KEY_MON_JOB, wm.KEY_MON_STATUS, wm.SS_MON_JOB, wm.SS_MON_STATUS):
            if k in ss:
                del ss[k]
        ss[SS_PAUSE_TARGET] = None
        ss[SS_RESUME_TARGET] = None
        ss[SS_VER] = vid

    nowdt = datetime.now().astimezone()
    _render_header(ss, info, vid, nowdt)

    # 最近一次签收/开工回调的回执或错误（旧页面提交旧版本时也在这里显示）
    if ss.get(SS_ERR):
        st.error(ss[SS_ERR])
    elif ss.get(SS_MSG):
        st.success(ss[SS_MSG])

    plan = info["plan"]

    import schedule_page as sp  # 局部导入：复用 op_table 的排序/时间/状态判断
    ops = sp.op_table(plan)
    all_df, problems = build_tasks(plan, vid, ops=ops)
    if problems:
        st.error("；".join(problems))
        st.caption("该版本任务标识异常，已停止展示该版任务。")
        return

    # 报工状态来自数据库（按同一发布版读取）：开工记录 + 完工记录 + 暂停记录
    starts = wst.starts_for_version(vid, ps.DB_PATH)
    completions = wst.completions_for_version(vid, ps.DB_PATH)
    pauses = wst.pauses_for_version(vid, ps.DB_PATH)
    all_df = attach_report_state(all_df, starts, completions, pauses, nowdt)

    # 视图切换：两视图共享上面的全版 all_df、同版暂停记录与本次刷新时刻 nowdt
    view = st.radio(
        "车间任务视图", list(wm.VIEW_OPTIONS), index=0, key=wm.VIEW_KEY,
        horizontal=True, label_visibility="collapsed",
        help="“报工操作”办理签收与开工/完工/暂停/恢复；“进度监控”只读展示真实报工统计。",
    )
    if view == wm.VIEW_MONITOR:
        wm.render(
            ss, version_id=vid, version=version, meta=info.get("meta") or {},
            all_df=all_df, pauses=pauses, nowdt=nowdt,
        )
        return

    # ---------- 以下为报工操作视图：签收与各类报工按钮都在这里 ----------
    # 签收针对整个版本，与任务表筛选无关
    signoff = wst.get_signoff(vid, ps.DB_PATH)
    signed = (info["meta"].get("sign_state") == wst.SIGN_SIGNED) and signoff is not None
    if signed:
        st.success(
            f"已签收　｜　签收角色：{signoff['role']}　｜　签收时间：{signoff['signed_at']}"
        )
    else:
        st.button(
            f"模拟车间主管签收 {version}", key=KEY_SIGN,
            on_click=_on_sign, args=(ss, vid),
        )

    if len(all_df) == 0:
        st.info("该发布版没有可展示的工序任务。")
        return

    c1, c2, c3 = st.columns(3)
    with c1:
        person = _select("计划人员", KEY_PERSON, _options(all_df, "计划人员"), ss)
    with c2:
        machine = _select("设备", KEY_MACHINE, _options(all_df, "设备"), ss)
    with c3:
        status = _select("计划状态", KEY_STATUS, _options(all_df, "计划状态"), ss)

    shown = filter_tasks(all_df, person, machine, status)
    st.caption(
        f"筛选命中 {len(shown)} 行 / 全版共 {len(all_df)} 个任务　｜　{STATUS_NOTE}"
    )
    if len(shown) == 0:
        st.info("当前筛选条件下没有任务，请调整人员、设备或计划状态。")
        return
    # 数量列混有整数与空字符串：显示时统一成文本，空值保持空白（不改内部数据）
    disp = shown[DISPLAY_COLS].copy()
    for col in ("完成数量", "合格数量", "不合格数量"):
        disp[col] = disp[col].map(lambda v: "" if str(v).strip() in ("", "None", "nan") else str(int(v)))
    if "累计暂停时长（分钟）" in disp.columns:
        disp["累计暂停时长（分钟）"] = disp["累计暂停时长（分钟）"].map(_fmt_minutes)
    st.dataframe(disp.reset_index(drop=True), width="stretch", hide_index=True)
    st.caption(
        "任务标识为 (版本ID, 工单, 工序号)，筛选或重排后仍可按原标识定位工序；"
        "原始开始/结束分钟保留在任务数据中供报工计算。"
        "“计划状态”按发布快照的事件时刻推算；"
        "“报工状态/实际开工时间/实际完工时间/完成数量/合格数量/不合格数量”来自本地开工与完工记录，"
        "“当前暂停原因/累计暂停时长（分钟）”来自本地暂停记录（进行中计至本次刷新时刻）；"
        "未报工的工序时间与数量留空，不用计划值补齐。"
    )

    _render_start_section(ss, vid, version, shown)
    _render_done_section(ss, vid, version, shown)
    _render_pause_section(ss, vid, version, shown, pauses, starts, nowdt)


def _render_start_section(ss, vid, version, shown) -> None:
    """工序开工：从筛选命中的待开工/未冻结/未报工任务中选择并确认。"""
    st.markdown("#### 工序开工（工人确认）")
    cand = eligible_candidates(shown)
    if len(cand) == 0:
        parts = []
        frozen_n = int((shown["冻结"] == FROZEN_TEXT).sum())
        started_n = int((shown["报工状态"] == wst.STARTED).sum())
        not_todo_n = int((shown["计划状态"] != ELIGIBLE_STATUS).sum())
        if frozen_n:
            parts.append(f"冻结 {frozen_n} 行")
        if not_todo_n:
            parts.append(f"计划状态非“待开工” {not_todo_n} 行")
        if started_n:
            parts.append(f"已开工 {started_n} 行")
        st.info(
            "当前筛选结果中没有可开工工序（需同时满足：计划状态“待开工”、未冻结、尚未报工）。"
            + ("原因：" + "、".join(parts) + "。" if parts else "")
        )
        return

    ids, labels = [], {}
    for _, r in cand.iterrows():
        ident = f"{vid}|{r['工单']}|{int(r['工序号'])}"
        ids.append(ident)
        labels[ident] = start_option_label(r)

    # 切换版本或筛选导致原选择失效时清除旧选择（含控件状态），要求重新选定
    cur = ss.get(KEY_START_SEL)
    if cur is not None and cur not in ids:
        if KEY_START_SEL in ss:
            del ss[KEY_START_SEL]
        cur = None

    sel = st.selectbox(
        "选择待开工工序", ids, index=None, key=KEY_START_SEL,
        format_func=lambda k: labels.get(k, str(k)),
        placeholder="请选择一道待开工工序（计划状态为“待开工”、未冻结、尚未报工）",
    )
    st.caption(
        "候选只取当前筛选命中的任务：计划状态“待开工”、未冻结、尚无开工记录。"
        "演示身份使用该任务的匿名人员编号；选定后展示版本、工单、工序号、工种、设备、计划人员与计划起止。"
    )
    if sel is None:
        st.caption("请先选定一道工序并核对人员与设备；未选择时不会提交开工。")
        return

    hit = cand[[f"{vid}|{r['工单']}|{int(r['工序号'])}" == sel for _, r in cand.iterrows()]]
    row = hit.iloc[0]
    job, seq = str(row["工单"]), int(row["工序号"])
    st.markdown(
        f"**开工核对**：版本 {version}　｜　工单 {job} 第 {seq} 道"
        f"　｜　工种 {row['工种']}　｜　设备 {row['设备']}"
        f"　｜　计划人员 {row['计划人员']}　｜　计划起止 {row['计划开始']}–{row['计划结束']}"
    )
    st.caption(
        f"演示身份：{row['计划人员']}（该任务的匿名人员编号）。"
        f"确认按“人员 {row['计划人员']} + 设备 {row['设备']}”开工；"
        "实际开工时间在点击“确认开工”后写入本地库，计划起止只作对照。"
    )
    st.button(
        f"确认开工　{version} · {job} 第 {seq} 道", key=KEY_START_BTN,
        on_click=_on_start, args=(ss, vid, job, seq),
    )


def _render_done_section(ss, vid, version, shown) -> None:
    """工序完工报工：从筛选命中且已开工未完工的任务中选择并录入数量后确认。"""
    st.markdown("#### 工序完工报工（工人确认）")
    cand = done_candidates(shown)
    if len(cand) == 0:
        not_started_n = int((shown["报工状态"] == wst.NOT_STARTED).sum())
        completed_n = int((shown["报工状态"] == wst.COMPLETED).sum())
        parts = []
        if not_started_n:
            parts.append(f"未开工 {not_started_n} 行")
        if completed_n:
            parts.append(f"已完工 {completed_n} 行")
        st.info(
            "当前筛选结果中没有可完工工序（需已有实际开工记录且尚未完工）。"
            + ("原因：" + "、".join(parts) + "。" if parts else "")
        )
        return

    ids, labels = [], {}
    for _, r in cand.iterrows():
        ident = f"{vid}|{r['工单']}|{int(r['工序号'])}"
        ids.append(ident)
        labels[ident] = done_option_label(r)

    # 切换版本或筛选导致原选择失效时清除旧选择与数量输入，要求重新选定
    cur = ss.get(KEY_DONE_SEL)
    if cur is not None and cur not in ids:
        if KEY_DONE_SEL in ss:
            del ss[KEY_DONE_SEL]
        for k in DONE_QTY_KEYS:
            if k in ss:
                del ss[k]
        ss[SS_DONE_TARGET] = None
        cur = None

    sel = st.selectbox(
        "选择待完工工序", ids, index=None, key=KEY_DONE_SEL,
        format_func=lambda k: labels.get(k, str(k)),
        placeholder="请选择一道已开工且尚未完工的工序",
    )
    st.caption(
        "候选只取当前筛选命中的任务：已有实际开工记录且尚未完工。"
        "演示身份使用开工记录上的匿名人员编号；点击“确认完工”后记录实际完工时间与完成数量，"
        "并释放本版内该人员与设备的占用。"
    )
    if sel is None:
        st.caption("请先选定一道已开工工序；未选择时不会显示数量输入与确认按钮。")
        return

    hit = cand[[f"{vid}|{r['工单']}|{int(r['工序号'])}" == sel for _, r in cand.iterrows()]]
    row = hit.iloc[0]
    job, seq = str(row["工单"]), int(row["工序号"])
    st.markdown(
        f"**完工核对**：版本 {version}　｜　工单 {job} 第 {seq} 道"
        f"　｜　工种 {row['工种']}　｜　设备 {row['设备']}"
        f"　｜　计划人员 {row['计划人员']}　｜　计划起止 {row['计划开始']}–{row['计划结束']}"
        f"　｜　实际开工 {row['实际开工时间']}"
    )

    # 切换任务时清空数量输入，避免上一道工序的数字带入下一道
    if ss.get(SS_DONE_TARGET) != sel:
        for k in DONE_QTY_KEYS:
            if k in ss:
                del ss[k]
        ss[SS_DONE_TARGET] = sel
        for k in DONE_QTY_KEYS:
            ss.setdefault(k, "")

    c1, c2, c3 = st.columns(3)
    with c1:
        st.text_input("完成总数", key=KEY_DONE_TOTAL, placeholder="非负整数，例如 3")
    with c2:
        st.text_input("合格数量", key=KEY_DONE_QUAL, placeholder="非负整数，例如 2")
    with c3:
        st.text_input("不合格数量", key=KEY_DONE_BAD, placeholder="非负整数，例如 1")
    st.caption(
        "数量必须是非负整数，完成总数 > 0 且 = 合格数量 + 不合格数量；"
        "实际完工时间在点击“确认完工”后按本地时间（带时区、精确到秒）写入，计划起止只作对照。"
        "本步只记录实绩，不推断工单交付、不计算剩余工时、不重算交期。"
    )
    st.button(
        f"确认完工　{version} · {job} 第 {seq} 道", key=KEY_DONE_BTN,
        on_click=_on_complete, args=(ss, vid, job, seq),
    )


def _task_pauses(pauses, job, seq) -> list:
    """取某任务的暂停记录（按 pause_id 升序，调用方保证来源已按版本过滤）。"""
    out = [p for p in (pauses or []) if str(p.get("job")) == str(job) and int(p.get("seq", -1)) == int(seq)]
    return sorted(out, key=lambda p: int(p["pause_id"]))


def _pause_detail_table(pauses, starts, nowdt) -> pd.DataFrame:
    """把暂停记录整理成折叠明细表（工单/工序/设备/人员/暂停编号/原因/时间/已做/时长/确认）。"""
    cols = ["工单", "工序号", "设备", "人员", "暂停编号", "原因", "暂停时间",
            "已做件数（暂停时累计）", "恢复时间", "暂停时长（分钟）", "故障恢复确认"]
    rows = []
    for p in (pauses or []):
        d = pause_record_text(p, nowdt)
        srec = starts.get((str(d["工单"]), int(d["工序号"])))
        d["设备"] = str(srec.get("machine", "")) if srec else ""
        d["人员"] = str(srec.get("worker", "")) if srec else ""
        rows.append(d)
    if not rows:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame(rows)[cols]


def _render_pause_section(ss, vid, version, shown, pauses, starts, nowdt) -> None:
    """工序暂停（设备故障 / 其他暂停）与恢复：候选都只取当前筛选命中的任务。"""
    st.markdown("#### 工序暂停与恢复（工人确认）")

    # ---------------- 暂停 ----------------
    st.markdown("**暂停报工**")
    pcand = pause_candidates(shown)
    if len(pcand) == 0:
        parts = []
        n_not = int((shown["报工状态"] == wst.NOT_STARTED).sum())
        n_paused = int((shown["报工状态"] == wst.PAUSED).sum())
        n_done = int((shown["报工状态"] == wst.COMPLETED).sum())
        if n_not:
            parts.append(f"未开工 {n_not} 行")
        if n_paused:
            parts.append(f"已暂停 {n_paused} 行")
        if n_done:
            parts.append(f"已完工 {n_done} 行")
        st.info(
            "当前筛选结果中没有可暂停工序（需已有实际开工记录、尚未完工且当前未暂停）。"
            + ("原因：" + "、".join(parts) + "。" if parts else "")
        )
    else:
        pids, plabels = [], {}
        for _, r in pcand.iterrows():
            ident = f"{vid}|{r['工单']}|{int(r['工序号'])}"
            pids.append(ident)
            plabels[ident] = pause_option_label(r)
        cur = ss.get(KEY_PAUSE_SEL)
        if cur is not None and cur not in pids:
            ss.pop(KEY_PAUSE_SEL, None)
            cur = None
        psel = st.selectbox(
            "选择待暂停工序", pids, index=None, key=KEY_PAUSE_SEL,
            format_func=lambda k: plabels.get(k, str(k)),
            placeholder="请选择一道已开工、未完工且未暂停的工序",
        )
        st.caption(
            "候选只取当前筛选命中的任务：已有实际开工记录、尚未完工、当前未暂停。"
            "演示身份使用开工记录上的匿名人员编号；暂停期间人员与设备仍被占用，仅成功完工后释放。"
        )
        if psel is None:
            st.caption("请先选定一道工序；未选择时不会暂停。")
        else:
            # 切换工序时清理上一道工序留下的原因与已做件数
            if ss.get(SS_PAUSE_TARGET) != psel:
                for k in (KEY_PAUSE_REASON, KEY_PAUSE_QTY):
                    ss.pop(k, None)
                ss[SS_PAUSE_TARGET] = psel
            hit = pcand[[f"{vid}|{r['工单']}|{int(r['工序号'])}" == psel for _, r in pcand.iterrows()]]
            row = hit.iloc[0]
            job, seq = str(row["工单"]), int(row["工序号"])
            prev = _task_pauses(pauses, job, seq)
            last = prev[-1] if prev else None
            expected = int(last["pause_id"]) if last is not None else None
            known_qty = max((int(p["done_qty"]) for p in prev if p.get("done_qty") is not None), default=None)
            st.markdown(
                f"**暂停核对**：版本 {version}　｜　工单 {job} 第 {seq} 道"
                f"　｜　设备 {_device_of(row)}　｜　人员 {_worker_of(row)}"
                f"　｜　实际开工 {row['实际开工时间']}"
                f"　｜　上一条暂停 {'#' + str(expected) if expected is not None else '无'}"
                f"　｜　此前已累计暂停 {_fmt_minutes(row['累计暂停时长（分钟）'])} 分钟"
            )
            st.selectbox(
                "暂停原因（必选）", list(wst.PAUSE_REASONS), index=None, key=KEY_PAUSE_REASON,
                placeholder="请选择暂停原因",
            )
            st.text_input(
                "暂停时累计已做件数（可留空）", key=KEY_PAUSE_QTY,
                placeholder="非负整数（截至本次暂停累计完成总数）；未知可留空",
            )
            st.caption(
                "已做件数为截至暂停时该工序累计完成总数，可填 0 或留空；"
                + (f"此前已知累计 {known_qty} 件，本次不得低于该值；" if known_qty is not None else "")
                + "暂停时间在点击“确认暂停”后按本地时间（带时区、精确到秒）写入，计划起止只作对照。"
            )
            st.button(
                f"确认暂停　{version} · {job} 第 {seq} 道", key=KEY_PAUSE_BTN,
                on_click=_on_pause, args=(ss, vid, job, seq, expected),
            )

    # ---------------- 恢复 ----------------
    st.markdown("**暂停恢复**")
    rcand = resume_candidates(shown)
    if len(rcand) == 0:
        n_started = int((shown["报工状态"] == wst.STARTED).sum())
        parts = []
        if n_started:
            parts.append(f"已开工未暂停 {n_started} 行")
        st.info(
            "当前筛选结果中没有可恢复工序（需当前处于“已暂停”状态）。"
            + ("原因：" + "、".join(parts) + "。" if parts else "")
        )
    else:
        rids, rlabels = [], {}
        for _, r in rcand.iterrows():
            ident = f"{vid}|{r['工单']}|{int(r['工序号'])}"
            rids.append(ident)
            rlabels[ident] = resume_option_label(r)
        cur = ss.get(KEY_RESUME_SEL)
        if cur is not None and cur not in rids:
            ss.pop(KEY_RESUME_SEL, None)
            ss.pop(KEY_RESUME_CHK, None)
            ss[SS_RESUME_TARGET] = None
            cur = None
        rsel = st.selectbox(
            "选择待恢复工序", rids, index=None, key=KEY_RESUME_SEL,
            format_func=lambda k: rlabels.get(k, str(k)),
            placeholder="请选择一道当前处于暂停的工序",
        )
        st.caption(
            "候选只取当前筛选命中且当前处于“已暂停”的工序；恢复只更新该工序当前未恢复的那次暂停记录，"
            "不会改动其他暂停记录，也不会改回原始开工时间。"
        )
        if rsel is None:
            st.caption("请先选定一道已暂停工序；未选择时不会恢复。")
        else:
            hit = rcand[[f"{vid}|{r['工单']}|{int(r['工序号'])}" == rsel for _, r in rcand.iterrows()]]
            row = hit.iloc[0]
            job, seq = str(row["工单"]), int(row["工序号"])
            open_row = open_pause_of(_task_pauses(pauses, job, seq))
            if open_row is None:
                st.error("未找到该工序尚未恢复的暂停记录，请点击“刷新任务”后再试。")
            else:
                # 切换恢复目标时清除故障恢复确认勾选，避免把勾选带到另一道工序
                if ss.get(SS_RESUME_TARGET) != rsel:
                    ss.pop(KEY_RESUME_CHK, None)
                    ss[SS_RESUME_TARGET] = rsel
                pid = int(open_row["pause_id"])
                started = _as_dt(open_row["paused_at"])
                cur_pause_min = _clean_minutes(max(0.0, (nowdt - started).total_seconds() / 60.0))
                done_txt = "未填" if open_row.get("done_qty") is None else f"{int(open_row['done_qty'])} 件"
                st.markdown(
                    f"**恢复核对**：版本 {version}　｜　工单 {job} 第 {seq} 道"
                    f"　｜　设备 {_device_of(row)}　｜　人员 {_worker_of(row)}"
                    f"　｜　暂停编号 #{pid}　｜　原因 {open_row['reason']}"
                    f"　｜　暂停时间 {open_row['paused_at']}　｜　暂停时累计已做 {done_txt}"
                    f"　｜　本次暂停已持续 {_fmt_minutes(cur_pause_min)} 分钟"
                )
                if open_row["reason"] == wst.FAULT_REASON:
                    st.checkbox(
                        f"设备恢复确认：{wst.FAULT_CONFIRM_TEXT}（设备故障恢复必须勾选）",
                        key=KEY_RESUME_CHK,
                    )
                    st.caption(
                        "“设备故障”恢复须工人主动勾选上述确认（设备已复位、试切合格、产能已恢复），"
                        "默认未勾选；未勾选时点击“确认恢复”会被拦截，勾选结果将随本次恢复留存。"
                    )
                else:
                    st.caption("“其他暂停”无需设备恢复确认，可直接恢复。")
                st.button(
                    f"确认恢复　{version} · {job} 第 {seq} 道", key=KEY_RESUME_BTN,
                    on_click=_on_resume, args=(ss, vid, job, seq, pid),
                )

    # ---------------- 折叠明细 ----------------
    plist = list(pauses or [])
    with st.expander(f"暂停与恢复明细（{version}，共 {len(plist)} 条）", expanded=False):
        if not plist:
            st.info("该版本尚无暂停记录。")
        else:
            pdf = _pause_detail_table(plist, starts, nowdt)
            pdf["暂停时长（分钟）"] = pdf["暂停时长（分钟）"].map(_fmt_minutes)
            st.dataframe(pdf, width="stretch", hide_index=True)
            st.caption(
                "每次暂停独立一行（按暂停编号排序）：原因、暂停时累计已做件数、暂停与恢复时间、"
                "暂停时长（进行中计至本次页面刷新时刻）与故障恢复确认结果；完工后仍可在此查看。"
                "累计暂停时长为各次暂停实际时间差之和；暂停与恢复期间人员、设备仍被占用，仅成功完工后释放。"
            )
