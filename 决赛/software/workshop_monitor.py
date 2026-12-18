"""实际生产进度监控（第 10c-1 / 10c-2 步）：进度监控视图的统计与展示。

在“排程结果 → 车间任务”内提供“进度监控”视图（只读），全部数据来自
10b-1～10b-3 的真实报工记录（开工、完工、暂停/恢复），不写数据库、不求解。

- 统计口径以 (版本ID, 工单, 工序号) 唯一识别，按报工状态互斥计数；
  “已开工”在监控页显示为“加工中”。
- 所有统计写成纯函数，刷新时刻 nowdt 可注入（固定时刻测试用）；
  页面只做展示，筛选控件仅影响工序明细。
- 10c-2 在工序明细下方增加“工时偏差分析”表，与工序明细共用工单与报工状态
  筛选（全部按秒计算、展示时换算为分钟至多两位小数）；只做工序级用时分析。
"""

from __future__ import annotations

import math
from datetime import datetime

import pandas as pd
import streamlit as st

import workshop_store as wst

# ---------------------------------------------------------------- 常量

VIEW_KEY = "workshop_view_mode"
VIEW_REPORT = "报工操作"
VIEW_MONITOR = "进度监控"
VIEW_OPTIONS = (VIEW_REPORT, VIEW_MONITOR)

KEY_MON_JOB = "workshop_mon_job"
KEY_MON_STATUS = "workshop_mon_status"
# 逻辑筛选值（非控件键）：控件未渲染时 Streamlit 会清理控件键，改存这里以便
# 切到“报工操作”再返回“进度监控”时恢复上次的工单/报工状态筛选。
SS_MON_JOB = "workshop_mon_job_saved"
SS_MON_STATUS = "workshop_mon_status_saved"
FILTER_ALL = "全部"

TODO = "未报工"
DOING = "加工中"
PAUSED = "已暂停"
DONE = "已完工"
STATUS_ORDER = (TODO, DOING, PAUSED, DONE)
DISPLAY = {
    wst.NOT_STARTED: TODO,
    wst.STARTED: DOING,
    wst.PAUSED: PAUSED,
    wst.COMPLETED: DONE,
}
PLAN_STATE_ORDER = {"已完成": 0, "进行中": 1, "待开工": 2}

PAUSE_NOW_COLS = [
    "原因", "实际设备", "实际人员", "工单", "工序号",
    "本次暂停开始", "本次持续分钟", "本次暂停时累计已做件数",
]
OCC_COLS = ["资源类型", "资源编号", "工单", "工序号", "报工状态"]
JOB_COLS = [
    "工单", "报工完成率", "完成情况", "完成道数", "总道数",
    "加工中", "暂停", "未报工", "未报工工序计划状态",
]
DETAIL_COLS = [
    "工单", "工序号", "计划状态", "报工状态", "实际人员", "实际设备",
    "实际开工时间", "实际完工时间", "当前暂停原因", "累计暂停分钟",
    "完成数量", "合格数量", "不合格数量",
]

# 工时偏差分析（10c-2）列：数值结果供展示与测试（未完成/缺失数据留空为 None）
WORKTIME_COLS = [
    "工单", "工序号", "报工状态", "计划工时（分钟）",
    "实际经过时间（分钟）", "累计暂停时间（分钟）", "其中设备故障时间（分钟）",
    "净加工时间（分钟）", "净加工工时偏差（分钟）", "净加工偏差率（%）",
    "总耗时偏差（分钟）", "提示",
]
PLAN_HINT = "计划工时待核"
TIME_HINT = "报工时间待核"


# ---------------------------------------------------------------- 基础工具

def _txt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and pd.isna(v):
        return ""
    s = str(v).strip()
    return "" if s in ("None", "nan", "<NA>") else s


def _as_dt(value) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).strip())


def _now_dt(now=None) -> datetime:
    if now is None:
        return datetime.now().astimezone()
    return _as_dt(now)


def _clean_minutes(v: float):
    return int(round(v)) if abs(v - round(v)) < 1e-9 else round(v, 2)


def _fmt_minutes(v) -> str:
    """分钟数显示：整数去掉小数位，其余至多两位；空值留空。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    s = str(v).strip()
    if s in ("", "None", "nan"):
        return ""
    try:
        num = float(v)
    except (TypeError, ValueError):
        return s
    if abs(num - round(num)) < 1e-9:
        return str(int(round(num)))
    return f"{num:.2f}".rstrip("0").rstrip(".")


def _qty_text(v) -> str:
    s = _txt(v)
    if s == "":
        return ""
    try:
        return str(int(float(s)))
    except (TypeError, ValueError):
        return s


def _status_of(row) -> str:
    raw = _txt(row.get("报工状态", "")) if hasattr(row, "get") else ""
    if raw == "":
        raw = wst.NOT_STARTED
    return DISPLAY.get(raw, raw)


def _pct(rate: float) -> str:
    return f"{rate * 100:.0f}%"


def as_of_text(nowdt) -> str:
    """统计截至时间的显示文本（本地时区、精确到秒）。"""
    return _now_dt(nowdt).isoformat(timespec="seconds")


# ---------------------------------------------------------------- 纯统计函数

def status_counts(all_df: pd.DataFrame) -> dict:
    """全版概览：总数与四种报工状态互斥计数（未报工/加工中/已暂停/已完工）。"""
    out = {"工序总数": 0, TODO: 0, DOING: 0, PAUSED: 0, DONE: 0}
    if all_df is None or len(all_df) == 0:
        return out
    out["工序总数"] = int(len(all_df))
    for _, r in all_df.iterrows():
        s = _status_of(r)
        if s in out and s != "工序总数":
            out[s] += 1
    return out


def _open_pause_map(pauses, default_vid=None) -> dict:
    """把尚未恢复的暂停记录按 (版本ID, 工单, 工序号) 建索引。"""
    out = {}
    for p in (pauses or []):
        if p.get("resumed_at"):
            continue
        vid = p.get("version_id", default_vid)
        key = (int(vid) if vid is not None else None, str(p["job"]), int(p["seq"]))
        out[key] = p
    return out


def paused_now(all_df: pd.DataFrame, pauses, nowdt=None) -> pd.DataFrame:
    """当前暂停工序表：设备故障排在最前，其余按暂停开始时间升序。

    列：原因、实际设备、实际人员、工单、工序号、本次暂停开始、本次持续分钟、
    本次暂停时累计已做件数（未知留空，0 如实显示）。
    """
    now_dt = _now_dt(nowdt)
    rows = []
    if all_df is None or len(all_df) == 0:
        return pd.DataFrame(rows, columns=PAUSE_NOW_COLS)
    default_vid = int(all_df["版本ID"].iloc[0]) if "版本ID" in all_df.columns else None
    pmap = _open_pause_map(pauses, default_vid)
    for _, r in all_df.iterrows():
        if _status_of(r) != PAUSED:
            continue
        vid = int(r["版本ID"]) if "版本ID" in r.index and _txt(r["版本ID"]) != "" else default_vid
        p = pmap.get((vid, str(r["工单"]), int(r["工序号"])))
        reason = _txt(p.get("reason")) if p is not None else _txt(r.get("当前暂停原因"))
        paused_at = _txt(p.get("paused_at")) if p is not None else ""
        dur = ""
        if paused_at:
            dur = _clean_minutes(max(0.0, (now_dt - _as_dt(paused_at)).total_seconds() / 60.0))
        qty = ""
        if p is not None and p.get("done_qty") is not None:
            qty = int(p["done_qty"])
        rows.append({
            "原因": reason,
            "实际设备": _txt(r.get("实际设备")),
            "实际人员": _txt(r.get("实际人员")),
            "工单": str(r["工单"]),
            "工序号": int(r["工序号"]),
            "本次暂停开始": paused_at,
            "本次持续分钟": dur,
            "本次暂停时累计已做件数": qty,
            "_sort_at": paused_at or "9999",
        })
    rows.sort(key=lambda x: (
        0 if x["原因"] == wst.FAULT_REASON else 1,
        x["_sort_at"], x["工单"], x["工序号"],
    ))
    for x in rows:
        x.pop("_sort_at", None)
    return pd.DataFrame(rows, columns=PAUSE_NOW_COLS)


def fault_devices(paused_df: pd.DataFrame) -> list:
    """当前故障设备（未恢复且原因为“设备故障”的实际设备，按设备去重）。"""
    if paused_df is None or len(paused_df) == 0:
        return []
    vals = [
        _txt(v) for v in paused_df.loc[paused_df["原因"] == wst.FAULT_REASON, "实际设备"].tolist()
    ]
    return sorted({v for v in vals if v})


def occupancy(all_df: pd.DataFrame) -> pd.DataFrame:
    """当前人机占用表：来自“已开工/已暂停”行的实际设备与实际人员（分别列出）。"""
    rows = []
    if all_df is None or len(all_df) == 0:
        return pd.DataFrame(rows, columns=OCC_COLS)
    for _, r in all_df.iterrows():
        s = _status_of(r)
        if s not in (DOING, PAUSED):
            continue
        job, seq = str(r["工单"]), int(r["工序号"])
        dev = _txt(r.get("实际设备"))
        if dev:
            rows.append({"资源类型": "设备", "资源编号": dev, "工单": job, "工序号": seq, "报工状态": s})
        w = _txt(r.get("实际人员"))
        if w:
            rows.append({"资源类型": "人员", "资源编号": w, "工单": job, "工序号": seq, "报工状态": s})
    df = pd.DataFrame(rows, columns=OCC_COLS)
    if len(df):
        df["_ord"] = df["资源类型"].map({"设备": 0, "人员": 1})
        df = df.sort_values(["_ord", "资源编号", "工单", "工序号"]).drop(columns="_ord")
        df = df.reset_index(drop=True)
    return df


def occupancy_counts(occ_df: pd.DataFrame) -> dict:
    """占用设备数、占用人员数（各自按资源编号去重）。"""
    out = {"占用设备数": 0, "占用人员数": 0}
    if occ_df is None or len(occ_df) == 0:
        return out
    for kind, col in (("设备", "占用设备数"), ("人员", "占用人员数")):
        ids = {_txt(v) for v in occ_df.loc[occ_df["资源类型"] == kind, "资源编号"].tolist()}
        out[col] = len({v for v in ids if v})
    return out


def job_progress(all_df: pd.DataFrame) -> pd.DataFrame:
    """工单进度：每单一行，报工完成率 = 已报完工工序数 ÷ 该工单全部工序数。"""
    rows = []
    if all_df is None or len(all_df) == 0:
        return pd.DataFrame(rows, columns=JOB_COLS)
    for job in sorted({str(v) for v in all_df["工单"].tolist()}):
        sub = all_df[all_df["工单"].astype(str) == job]
        total = int(len(sub))
        statuses = [_status_of(r) for _, r in sub.iterrows()]
        done = statuses.count(DONE)
        doing = statuses.count(DOING)
        paused = statuses.count(PAUSED)
        todo = statuses.count(TODO)
        rate = (done / total) if total else 0.0
        todo_states: dict = {}
        for (_, r), s in zip(sub.iterrows(), statuses):
            if s != TODO:
                continue
            ps_ = _txt(r.get("计划状态")) or "—"
            todo_states[ps_] = todo_states.get(ps_, 0) + 1
        ordered = sorted(todo_states.items(), key=lambda kv: (PLAN_STATE_ORDER.get(kv[0], 9), kv[0]))
        todo_text = "、".join(f"{k} {v}" for k, v in ordered) if ordered else "—"
        rows.append({
            "工单": job,
            "报工完成率": float(rate),
            "完成情况": f"{done}/{total}（{_pct(rate)}）",
            "完成道数": int(done),
            "总道数": total,
            "加工中": int(doing),
            "暂停": int(paused),
            "未报工": int(todo),
            "未报工工序计划状态": todo_text,
        })
    return pd.DataFrame(rows, columns=JOB_COLS)


def detail_options(all_df: pd.DataFrame):
    """工序明细的筛选项：(工单选项, 报工状态选项)。"""
    jobs = []
    if all_df is not None and len(all_df) and "工单" in all_df.columns:
        jobs = sorted({_txt(v) for v in all_df["工单"].tolist() if _txt(v)})
    return [FILTER_ALL] + jobs, [FILTER_ALL] + list(STATUS_ORDER)


def monitor_detail(all_df: pd.DataFrame, job=FILTER_ALL, report_status=FILTER_ALL) -> pd.DataFrame:
    """工序明细（按工单 + 报工状态组合筛选后），已整理为展示文本。"""
    rows = []
    if all_df is not None and len(all_df):
        for _, r in all_df.iterrows():
            s = _status_of(r)
            if job != FILTER_ALL and str(r["工单"]) != str(job):
                continue
            if report_status != FILTER_ALL and s != report_status:
                continue
            rows.append({
                "工单": str(r["工单"]),
                "工序号": int(r["工序号"]),
                "计划状态": _txt(r.get("计划状态")),
                "报工状态": s,
                "实际人员": _txt(r.get("实际人员")),
                "实际设备": _txt(r.get("实际设备")),
                "实际开工时间": _txt(r.get("实际开工时间")),
                "实际完工时间": _txt(r.get("实际完工时间")),
                "当前暂停原因": _txt(r.get("当前暂停原因")),
                "累计暂停分钟": _fmt_minutes(r.get("累计暂停时长（分钟）")),
                "完成数量": _qty_text(r.get("完成数量")),
                "合格数量": _qty_text(r.get("合格数量")),
                "不合格数量": _qty_text(r.get("不合格数量")),
            })
    df = pd.DataFrame(rows, columns=DETAIL_COLS)
    if len(df):
        df = df.sort_values(["工单", "工序号"]).reset_index(drop=True)
    return df


# ---------------------------------------------------------------- 工时偏差（10c-2）

def _aware_ts(value):
    """解析带时区的完整时间戳；缺失、不可解析或无时区返回 None。"""
    s = _txt(value)
    if s == "":
        return None
    try:
        dt = datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt


def _plan_minutes(value):
    """计划工时（分钟）：返回 (可展示数值, 是否为正数可用)。缺失或非数时数值为 None。"""
    if value is None:
        return None, False
    s = _txt(value)
    if s == "":
        return None, False
    try:
        num = float(s)
    except (TypeError, ValueError):
        return None, False
    if not math.isfinite(num):
        return None, False
    return num, num > 0


def _minutes_of(seconds: float) -> float:
    """秒换算为分钟，保留至多两位小数；-0.0 归一为 0.0。"""
    v = round(float(seconds) / 60.0, 2)
    return 0.0 if abs(v) < 1e-9 else v


def _pause_secs(plist, nowdt):
    """按原始暂停记录累计秒数：(累计暂停秒, 其中设备故障秒, 是否存在非法时间段)。

    已恢复段算至恢复时刻，尚未恢复的当前段算至统计时刻 nowdt；
    设备故障时间包含在累计暂停内（原因为 workshop_store.FAULT_REASON）。
    """
    total = 0.0
    fault = 0.0
    bad = False
    for p in (plist or []):
        start_dt = _aware_ts(p.get("paused_at"))
        end_txt = _txt(p.get("resumed_at"))
        end_dt = _aware_ts(end_txt) if end_txt else nowdt
        if start_dt is None or end_dt is None:
            bad = True
            continue
        sec = (end_dt - start_dt).total_seconds()
        if sec < 0:
            bad = True
            continue
        total += sec
        if _txt(p.get("reason")) == wst.FAULT_REASON:
            fault += sec
    return total, fault, bad


def worktime_analysis(all_df: pd.DataFrame, pauses, now=None,
                      job=FILTER_ALL, report_status=FILTER_ALL) -> pd.DataFrame:
    """工时偏差分析的数值结果（纯函数，now 可注入；不改入参）。

    关联键 (版本ID, 工单, 工序号)：all_df 取计划工时与报工起止时间，pauses 取原始暂停记录。
    - 已完工：实际终点 = 实际完工时间，按规则给出净加工时间、净加工工时偏差、
      净加工偏差率与总耗时偏差；
    - 加工中 / 已暂停：实际终点 = 统计时刻 now，给出经过、暂停、故障与净加工时间，
      最终偏差与偏差率留空；
    - 未报工：保留计划工时，实绩与偏差留空；
    - 计划工时缺失或非正数：提示“计划工时待核”，保留有效实绩，偏差与偏差率留空；
    - 实绩时间缺失/非法、终点早于起点或累计暂停超过经过时间：提示“报工时间待核”，
      受影响结果留空，其他工序照常展示。
    全部先按秒计算，返回时换算为分钟并保留至多两位小数；无法计算的值以 None 表示。
    """
    nowdt = _now_dt(now)
    rows = []
    if all_df is None or len(all_df) == 0:
        return pd.DataFrame(rows, columns=WORKTIME_COLS)

    # 暂停记录按 (版本ID, 工单, 工序号) 建索引；未带版本字段的记录仅按 (工单, 工序号) 匹配
    pmap_v: dict = {}
    pmap_any: dict = {}
    for p in (pauses or []):
        key2 = (str(p.get("job", "")), int(p.get("seq", 0)))
        if p.get("version_id") is not None:
            pmap_v.setdefault((int(p["version_id"]),) + key2, []).append(p)
        else:
            pmap_any.setdefault(key2, []).append(p)

    for _, r in all_df.iterrows():
        s = _status_of(r)
        job_s = str(r["工单"])
        if job != FILTER_ALL and job_s != str(job):
            continue
        if report_status != FILTER_ALL and s != report_status:
            continue
        seq_i = int(r["工序号"])
        vid = int(r["版本ID"]) if "版本ID" in r.index and _txt(r["版本ID"]) != "" else None
        plist = list(pmap_v.get((vid, job_s, seq_i), [])) + list(pmap_any.get((job_s, seq_i), []))

        plan_num, plan_ok = _plan_minutes(r.get("计划工时（分钟）"))
        hints = []
        if not plan_ok:
            hints.append(PLAN_HINT)

        out = {c: None for c in WORKTIME_COLS}
        out["工单"] = job_s
        out["工序号"] = seq_i
        out["报工状态"] = s
        out["计划工时（分钟）"] = plan_num

        if s not in (DOING, PAUSED, DONE):
            # 未报工：保留计划工时，实绩与偏差留空
            out["提示"] = "；".join(hints)
            rows.append(out)
            continue

        start_dt = _aware_ts(r.get("实际开工时间"))
        end_dt = _aware_ts(r.get("实际完工时间")) if s == DONE else nowdt
        if start_dt is None or end_dt is None:
            out["提示"] = "；".join([TIME_HINT] + hints)
            rows.append(out)
            continue
        elapsed_sec = (end_dt - start_dt).total_seconds()
        if elapsed_sec < 0:
            out["提示"] = "；".join([TIME_HINT] + hints)
            rows.append(out)
            continue

        total_sec, fault_sec, pause_bad = _pause_secs(plist, nowdt)
        out["实际经过时间（分钟）"] = _minutes_of(elapsed_sec)
        if pause_bad or total_sec > elapsed_sec + 1e-6:
            out["提示"] = "；".join([TIME_HINT] + hints)
            rows.append(out)
            continue

        net_sec = elapsed_sec - total_sec
        out["累计暂停时间（分钟）"] = _minutes_of(total_sec)
        out["其中设备故障时间（分钟）"] = _minutes_of(fault_sec)
        out["净加工时间（分钟）"] = _minutes_of(net_sec)

        if s == DONE and plan_ok:
            plan_sec = plan_num * 60.0
            dev_sec = net_sec - plan_sec
            out["净加工工时偏差（分钟）"] = _minutes_of(dev_sec)
            out["净加工偏差率（%）"] = 0.0 if abs(dev_sec) < 1e-9 else round(dev_sec / plan_sec * 100.0, 2)
            out["总耗时偏差（分钟）"] = _minutes_of(elapsed_sec - plan_sec)
        out["提示"] = "；".join(hints)
        rows.append(out)

    df = pd.DataFrame(rows, columns=WORKTIME_COLS)
    if len(df):
        df = df.sort_values(["工单", "工序号"], kind="mergesort").reset_index(drop=True)
    return df


def _signed_text(v, suffix: str = "") -> str:
    """偏差带符号显示：正数 +，负数 -，零显示 0；空值留空。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    try:
        num = float(v)
    except (TypeError, ValueError):
        return ""
    if abs(num) < 1e-9:
        return "0" + suffix
    sign = "+" if num > 0 else "-"
    return sign + _fmt_minutes(abs(num)) + suffix


def format_worktime(df: pd.DataFrame) -> pd.DataFrame:
    """把工时偏差数值结果整理成展示表：分钟至多两位小数，偏差带正负号，偏差率带 %。"""
    out = df.copy()
    for col in (
        "计划工时（分钟）", "实际经过时间（分钟）", "累计暂停时间（分钟）",
        "其中设备故障时间（分钟）", "净加工时间（分钟）",
    ):
        out[col] = out[col].map(_fmt_minutes)
    for col in ("净加工工时偏差（分钟）", "总耗时偏差（分钟）"):
        out[col] = out[col].map(lambda v: _signed_text(v))
    out["净加工偏差率（%）"] = out["净加工偏差率（%）"].map(lambda v: _signed_text(v, "%"))
    return out[list(WORKTIME_COLS)]


# ---------------------------------------------------------------- 页面

def _select(label, key, options, ss, saved_key=None):
    if saved_key is not None:
        # 本次运行里控件已有值（含用户刚改动）优先；否则用逻辑值恢复
        widget_val = ss.get(key)
        if widget_val in options:
            cur = widget_val
        else:
            cur = ss.get(saved_key, FILTER_ALL)
            if cur not in options:
                cur = FILTER_ALL
            ss[key] = cur
        ss[saved_key] = cur
    else:
        cur = ss.get(key, FILTER_ALL)
        if cur not in options:
            if key in ss:
                del ss[key]
            cur = FILTER_ALL
    val = st.selectbox(label, options, index=options.index(cur), key=key)
    if saved_key is not None:
        ss[saved_key] = val
    return val


def render(ss, *, version_id, version, meta, all_df, pauses, nowdt) -> None:
    """进度监控视图（只读）：接收与报工视图同一份全版任务表、暂停记录与刷新时刻。"""
    now_dt = _now_dt(nowdt)
    st.caption("进度监控仅供查看；签收、开工、完工、暂停与恢复均在“报工操作”中办理。")

    # 1) 全版概览
    counts = status_counts(all_df)
    st.markdown("##### 全版概览")
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("工序总数", counts["工序总数"])
    c2.metric(TODO, counts[TODO])
    c3.metric(DOING, counts[DOING])
    c4.metric(PAUSED, counts[PAUSED])
    c5.metric(DONE, counts[DONE])
    st.caption(
        "口径：按 (版本ID, 工单, 工序号) 唯一识别，按报工状态互斥计数；"
        "“已开工”在监控页显示为“加工中”，后四项合计等于工序总数。"
        "未报工表示尚无实际开工记录——即使计划状态为“已完成/进行中”，没有开工记录也归入未报工。"
    )

    # 2) 当前暂停工序（设备故障排最前）
    st.markdown("##### 当前暂停工序")
    pnow = paused_now(all_df, pauses, now_dt)
    if len(pnow) == 0:
        st.info("当前没有暂停中的工序。")
    else:
        disp = pnow.copy()
        disp["本次持续分钟"] = disp["本次持续分钟"].map(_fmt_minutes)
        st.dataframe(disp.reset_index(drop=True), width="stretch", hide_index=True)

    # 3) 当前故障设备与占用
    fdev = fault_devices(pnow)
    occ = occupancy(all_df)
    counts_occ = occupancy_counts(occ)
    m1, m2, m3 = st.columns(3)
    m1.metric("当前故障设备数", len(fdev))
    m2.metric("占用设备数", counts_occ["占用设备数"])
    m3.metric("占用人员数", counts_occ["占用人员数"])
    if fdev:
        st.caption("当前故障设备（尚未恢复且原因为“设备故障”，按实际设备去重）：" + "、".join(fdev))
    else:
        st.caption("当前没有尚未恢复的设备故障（只统计原因为“设备故障”且未恢复的实际设备，按设备去重）。")
    if len(occ) == 0:
        st.info("当前没有占用设备或人员的工序（“已开工”“已暂停”的实际人机均为空）。")
    else:
        st.dataframe(occ, width="stretch", hide_index=True)
    st.caption(
        "占用来自“已开工”“已暂停”行的实际设备与实际人员，分别去重；"
        "恢复后解除暂停但仍继续占用，完工后退出占用；统计范围限当前版本有报工记录的资源。"
        "上表“本次持续分钟”为当前暂停持续时长，“本次暂停时累计已做件数”未知留空、0 如实显示。"
    )

    # 4) 工单进度（工序道数口径 + 条形进度列）
    st.markdown("##### 工单进度（按工序道数计）")
    jp = job_progress(all_df)
    if len(jp) == 0:
        st.info("该发布版没有工序任务，暂无工单进度。")
    else:
        st.dataframe(
            jp.reset_index(drop=True), width="stretch", hide_index=True,
            column_config={
                "报工完成率": st.column_config.ProgressColumn(
                    "报工完成率", format="percent", min_value=0.0, max_value=1.0,
                ),
            },
        )
    st.caption(
        "口径：工序报工完成率 = 已报完工工序数 ÷ 该工单全部工序数（分母含冻结工序）；"
        "“完成情况”写成 已完工道数/总道数（百分比）。"
        "缺少报工的工序仍显示计划状态供核对（见“未报工工序计划状态”列）；"
        "件数进度与交付结论留待后续结合完工数量与交期数据判断，本页不据此下结论。"
    )

    # 5) 工序明细（独立筛选，仅影响明细）
    st.markdown("##### 工序明细")
    job_opts, status_opts = detail_options(all_df)
    f1, f2 = st.columns(2)
    with f1:
        job = _select("工单（仅筛选明细）", KEY_MON_JOB, job_opts, ss, saved_key=SS_MON_JOB)
    with f2:
        rep = _select("报工状态（仅筛选明细）", KEY_MON_STATUS, status_opts, ss,
                      saved_key=SS_MON_STATUS)
    st.caption("筛选只影响下方工序明细与工时偏差分析表，不影响上方全版概览、当前暂停与占用、工单进度。")
    detail = monitor_detail(all_df, job, rep)
    if len(detail) == 0:
        st.info("当前筛选条件下没有工序明细，请调整工单或报工状态。")
    else:
        st.dataframe(detail, width="stretch", hide_index=True)
    st.caption(
        "“累计暂停分钟”沿用 10b-3 各暂停段合计（未恢复的一段计至本次刷新时刻，含已恢复段与进行中段），"
        "与上表“本次持续分钟”（只算当前这次暂停）不同；"
        "件数取自完工记录，空值留空、0 如实显示；实际人机与起止时间取自开工/完工记录。"
    )

    # 6) 工时偏差分析（与工序明细共用工单与报工状态筛选；只读，不求解）
    st.markdown("##### 工时偏差分析")
    wt = worktime_analysis(all_df, pauses, now_dt, job, rep)
    if len(wt) == 0:
        st.info("当前筛选条件下没有工时偏差记录，请调整工单或报工状态。")
    else:
        st.dataframe(format_worktime(wt), width="stretch", hide_index=True)
    st.caption(
        "口径：计划工时取“计划工时（分钟）”；实际经过时间 = 统计终点 − 实际开工时间"
        "（已完工取实际完工时间，加工中/已暂停取本次刷新时刻；按带时区的完整时间戳计算，可跨日，只比较持续时长）。"
        "净加工时间 = 实际经过时间 − 累计暂停时间，按报工推算，只扣除已记录的暂停"
        "（设备故障时间已包含在累计暂停时间内）。净加工工时偏差 = 净加工时间 − 计划工时，"
        "总耗时偏差 = 实际经过时间 − 计划工时，正值为超过计划、负值为少于计划；"
        "净加工偏差率 = 净加工工时偏差 ÷ 计划工时 × 100%。"
        "未报工行只保留计划工时；加工中/已暂停行显示截至刷新时刻的经过、暂停、故障与净加工时间，最终偏差与偏差率留空；"
        "计划工时缺失或非正数提示“计划工时待核”，保留有效实绩并留空偏差与偏差率；"
        "实绩时间缺失/非法、终点早于起点或累计暂停超过经过时间时提示“报工时间待核”，受影响结果留空，其他工序照常展示。"
    )
