# -*- coding: utf-8 -*-
"""决赛第 09d-2 步｜排程结果 · 设备甘特图（合成案例，只读当前方案）。

图表的全部输入都来自传入的 plan 与 op_table(plan) 的工序表：
  * 设备行：resource_names(snapshot, "machines") 排序，含未开放的备用机；
  * 时间轴：首班 shift_window(snapshot, 0)，分钟坐标（首日 08:00 = 0）；
  * 背景：浅灰=未开放，浅绿=available_intervals 给出的可用时段（未被色块覆盖即空闲）；
  * 色块：每道工序一个矩形，按工单着色，冻结工序加描边与锁标记，条内短标签区分状态；
  * 等待：按 ops_of 的工艺顺序配对相邻工序，后道开始 − 前道结束。

交互（突出工单）只改变色块与文字的透明度，不求解、不修改 plan。
"""

from __future__ import annotations

import altair as alt
import pandas as pd

import resource_load as rl
import sched_core as sc

ALL_JOBS = "全部"
STATUS_SHORT = {"已完成": "完", "进行中": "进", "待开工": "待"}
AVAILABLE = "可用（未占部分为空闲）"
UNAVAILABLE = "未开放"

# 固定调色板：同一工单在任意筛选/重排后颜色稳定
JOB_COLORS = ["#4C78A8", "#F58518", "#54A24B", "#E45756",
              "#72B7B2", "#B279A2", "#FF9DA6", "#9D755D"]
BAND_COLORS = ["#D9EFD9", "#E3E3E3"]
EVENT_COLOR = "#C0392B"
STROKE_COLOR = "#1B1B1B"

OPS_COLS = ["工单", "工序号", "工种", "设备", "人员", "开始", "结束", "工时分钟",
            "状态", "冻结", "开始分钟", "结束分钟", "中点", "条内标签", "高亮"]


# ---------------------------------------------------------------- 纯函数（便于自测）

def machine_order(snapshot: dict) -> list[str]:
    """设备行顺序：resource_names(snapshot, "machines") 的排序结果（含备用机）。"""
    return sorted(sc.resource_names(snapshot, "machines"))


def _merge(intervals):
    out = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _complement(window, intervals):
    """窗口内、可用区间之外的时段（即未开放）。"""
    lo, hi = window
    out = []
    cur = lo
    for a, b in intervals:
        a, b = max(a, lo), min(b, hi)
        if b <= a:
            continue
        if a > cur:
            out.append((cur, a))
        cur = max(cur, b)
    if cur < hi:
        out.append((cur, hi))
    return out


def build_bands(snapshot: dict, machines=None, lo=None, hi=None) -> pd.DataFrame:
    """每台设备首班内的 可用 / 未开放 时段（来自 available_intervals）。"""
    if lo is None:
        lo, hi = sc.shift_window(snapshot, 0)
    machines = machine_order(snapshot) if machines is None else list(machines)
    recs = []
    for name in machines:
        av = [(max(a, lo), min(b, hi))
              for a, b in rl.available_intervals(snapshot, "machines", name, lo, hi)]
        av = _merge([(a, b) for a, b in av if b > a])
        for a, b in _complement((lo, hi), av):
            recs.append(_band(name, a, b, UNAVAILABLE, snapshot))
        for a, b in av:
            recs.append(_band(name, a, b, AVAILABLE, snapshot))
    recs.sort(key=lambda r: (r["设备"], r["开始分钟"]))
    return pd.DataFrame(recs, columns=["设备", "时段", "开始分钟", "结束分钟", "开始", "结束"])


def _band(name, a, b, kind, snapshot):
    return {"设备": name, "时段": kind, "开始分钟": int(a), "结束分钟": int(b),
            "开始": sc.hhmm(snapshot, a), "结束": sc.hhmm(snapshot, b)}


def prepare_ops(snapshot: dict, ops_df: pd.DataFrame, selected: str = ALL_JOBS,
                lo=None, hi=None) -> pd.DataFrame:
    """把 op_table(plan) 转成绘图数据：裁到首班窗口、加标签 / 高亮标记。

    起止字符串与工时分钟保留原表值；开始/结束分钟为首班窗口内的绘制坐标。
    """
    if lo is None:
        lo, hi = sc.shift_window(snapshot, 0)
    recs = []
    for r in ops_df.to_dict("records"):
        s, e = int(r["开始分钟"]), int(r["结束分钟"])
        if e <= lo or s >= hi:          # 不在首班展示范围
            continue
        a, b = max(s, lo), min(e, hi)
        job = str(r["工单"])
        frozen = r["冻结"] == "冻结"
        short = STATUS_SHORT.get(r["状态"], r["状态"])
        focus = selected == ALL_JOBS or job == selected
        recs.append({
            "工单": job,
            "工序号": int(r["工序号"]),
            "工种": r["工种"],
            "设备": r["设备"],
            "人员": r["人员"],
            "开始": r["开始"],
            "结束": r["结束"],
            "工时分钟": int(r["工时分钟"]),
            "状态": r["状态"],
            "冻结": "冻结" if frozen else "否",
            "开始分钟": a,
            "结束分钟": b,
            "中点": (a + b) / 2.0,
            "条内标签": f"{job} #{int(r['工序号'])}{' 🔒' if frozen else ''}\n{short}",
            "高亮": "是" if focus else "否",
        })
    return pd.DataFrame(recs, columns=OPS_COLS)


def wait_rows(snapshot: dict, ops_df: pd.DataFrame) -> list[dict]:
    """按 ops_of 工艺顺序配对相邻工序：间隔 = 后道开始 − 前道结束。"""
    by_key = {(str(r["工单"]), int(r["工序号"])): r for r in ops_df.to_dict("records")}
    out = []
    for job in sorted((snapshot.get("orders") or {}).keys()):
        seqs = [seq for seq, _, _ in sc.ops_of(snapshot, job)]
        for a_seq, b_seq in zip(seqs, seqs[1:]):
            ra, rb = by_key.get((job, a_seq)), by_key.get((job, b_seq))
            if ra is None or rb is None:
                out.append({"工单": job, "前道": a_seq, "后道": b_seq, "缺失": True})
                continue
            end_a, start_b = int(ra["结束分钟"]), int(rb["开始分钟"])
            out.append({
                "工单": job, "前道": a_seq, "后道": b_seq, "缺失": False,
                "开始分钟": end_a, "结束分钟": start_b,
                "开始": sc.hhmm(snapshot, end_a), "结束": sc.hhmm(snapshot, start_b),
                "分钟": start_b - end_a,
            })
    return out


def wait_lines(snapshot: dict, ops_df: pd.DataFrame, selected: str = ALL_JOBS) -> list[str]:
    """图下等待文字：每单一行，如 “J1：等待 10:00–13:00，180 分钟”，随所选工单联动。"""
    rows = wait_rows(snapshot, ops_df)
    jobs_with_wait = {r["工单"] for r in rows}
    lines = []
    for job in sorted((snapshot.get("orders") or {}).keys()):
        if selected != ALL_JOBS and job != selected:
            continue
        if job not in jobs_with_wait:
            lines.append(f"{job}：仅一道工序，无相邻工序间隔")
            continue
        parts = []
        for r in [x for x in rows if x["工单"] == job]:
            if r.get("缺失"):
                parts.append(f"#{r['前道']}→#{r['后道']} 工序未全，间隔不可计算")
                continue
            gap = int(r["分钟"])
            if gap > 0:
                parts.append(f"等待 {r['开始']}–{r['结束']}，{gap} 分钟")
            elif gap == 0:
                parts.append(f"紧接衔接 {r['开始']}，0 分钟等待")
            else:
                parts.append(f"间隔异常（{gap} 分钟：后道早于前道结束）")
        lines.append(f"{job}：" + "；".join(parts))
    return lines


# ---------------------------------------------------------------- 图表

def _tooltips():
    return [
        alt.Tooltip("工单:N", title="工单"),
        alt.Tooltip("工序号:Q", title="工序号", format="d"),
        alt.Tooltip("工种:N", title="工种"),
        alt.Tooltip("设备:N", title="设备"),
        alt.Tooltip("人员:N", title="人员"),
        alt.Tooltip("开始:N", title="开始"),
        alt.Tooltip("结束:N", title="结束"),
        alt.Tooltip("工时分钟:Q", title="工时分钟", format="d"),
        alt.Tooltip("状态:N", title="状态"),
        alt.Tooltip("冻结:N", title="冻结"),
    ]


def build_chart(plan: dict, ops_df: pd.DataFrame, selected: str = ALL_JOBS):
    """返回 Altair 分层图：未开放/可用背景 → 工序色块 → 条内标签 → 案例时刻线。"""
    snapshot = plan["snapshot"]
    machines = machine_order(snapshot)
    lo, hi = sc.shift_window(snapshot, 0)
    event_at = int(snapshot.get("event_at", lo))

    bands = build_bands(snapshot, machines, lo, hi)
    ops = prepare_ops(snapshot, ops_df, selected, lo, hi)

    jobs = sorted(set((snapshot.get("orders") or {}).keys())
                  | {str(j) for j in ops_df["工单"].tolist()})
    palette = [JOB_COLORS[i % len(JOB_COLORS)] for i in range(len(jobs))]

    # ---- 横轴：分钟坐标 → 班内时刻（首日 08:00 = 0，偏移 480 分钟）
    step = 60 if (hi - lo) <= 720 else 120
    ticks = list(range(int(lo), int(hi) + 1, step))
    base = 480 + int(lo)
    label_expr = (f"format(floor((datum.value + {base}) / 60) % 24, '02d') + ':' + "
                  f"format(floor((datum.value + {base}) % 60), '02d')")

    x_axis = alt.X("开始分钟:Q", title="首班时刻",
                   scale=alt.Scale(domain=[int(lo), int(hi)], nice=False, zero=False),
                   axis=alt.Axis(values=ticks, labelExpr=label_expr, labelAngle=0, grid=True))
    y_ord = alt.Y("设备:N", sort=machines, title=None,
                  axis=alt.Axis(labelAngle=0, ticks=False, domain=False, grid=False))

    # ---- 1) 背景：未开放（浅灰）/ 可用（浅绿）；可用区未被工序覆盖即空闲
    bands_layer = (alt.Chart(bands).mark_rect()
                   .encode(
                       x=x_axis, x2=alt.X2("结束分钟:Q"), y=y_ord,
                       color=alt.Color("时段:N", title="设备时段",
                                       scale=alt.Scale(domain=[AVAILABLE, UNAVAILABLE],
                                                       range=BAND_COLORS)),
                       tooltip=[alt.Tooltip("设备:N", title="设备"),
                                alt.Tooltip("时段:N", title="时段"),
                                alt.Tooltip("开始:N", title="开始"),
                                alt.Tooltip("结束:N", title="结束")]))

    # ---- 2) 工序色块：按工单着色；冻结加描边；突出所选举只改透明度
    ops_layer = (alt.Chart(ops).mark_rect(cornerRadius=2, stroke=STROKE_COLOR)
                 .encode(
                     x=x_axis, x2=alt.X2("结束分钟:Q"), y=alt.Y("设备:N"),
                     color=alt.Color("工单:N", title="工单",
                                     scale=alt.Scale(domain=jobs, range=palette)),
                     opacity=alt.condition(alt.datum["高亮"] == "是",
                                           alt.value(1.0), alt.value(0.25)),
                     strokeWidth=alt.condition(alt.datum["冻结"] == "冻结",
                                               alt.value(2.5), alt.value(0)),
                     tooltip=_tooltips()))

    # ---- 3) 条内标签：工单、工序号、冻结锁标记、状态短标签
    text_df = ops.copy()
    text_df["开始分钟"] = text_df["中点"]
    text_layer = (alt.Chart(text_df)
                  .mark_text(color="white", fontSize=11, fontWeight="bold",
                             baseline="middle", align="center")
                  .encode(
                      x=alt.X("开始分钟:Q"), y=alt.Y("设备:N"),
                      text=alt.Text("条内标签:N"),
                      opacity=alt.condition(alt.datum["高亮"] == "是",
                                            alt.value(1.0), alt.value(0.4)),
                      tooltip=_tooltips()))

    # ---- 4) 案例时刻竖虚线 + 时刻标注（放在第一台设备的顶部一行内，避免裁切）
    ev_df = pd.DataFrame({"开始分钟": [event_at]})
    rule_layer = (alt.Chart(ev_df)
                  .mark_rule(color=EVENT_COLOR, strokeDash=[6, 4], strokeWidth=1.5)
                  .encode(x=alt.X("开始分钟:Q")))
    align = "left" if event_at <= (lo + hi) / 2 else "right"
    ev_text_df = pd.DataFrame({"开始分钟": [event_at], "设备": [machines[0]] if machines else [""]})
    ev_text_layer = (alt.Chart(ev_text_df)
                     .mark_text(text=f"案例时刻 {sc.hhmm(snapshot, event_at)}", align=align,
                                dx=4 if align == "left" else -4, dy=2, baseline="top",
                                color=EVENT_COLOR, fontSize=11, fontWeight="bold")
                     .encode(x=alt.X("开始分钟:Q"), y=alt.Y("设备:N", sort=machines)))

    height = max(160, 46 * max(len(machines), 1))
    chart = (alt.layer(bands_layer, ops_layer, text_layer, rule_layer, ev_text_layer)
             .resolve_scale(color="independent")
             .properties(height=height)
             .configure_view(stroke=None)
             .configure_legend(labelFontSize=11, titleFontSize=11, labelLimit=170))
    return chart
