# -*- coding: utf-8 -*-
"""决赛第 09e 步｜排程结果 · 资源负荷与瓶颈分析（合成案例，只读当前方案）。

本模块只读当前 plan、冻结行与工序表，不重新求解、不读历史结果：
  * report = resource_load.load_report(snap, rows, frozen_rows=frozen,
                                       status=state["status"], include=全部资源)
  * 班次负荷：report["shifts"] 生成班次选项（默认首班），设备 / 人员两组各自按
    报告给出的负荷率降序展示；零可用时段显示灰色“无可用时段”，不参与排名。
  * 瓶颈线索：分别取本班有加工占用的最高负荷设备与人员（并列全列）；对最高
    负荷设备，用 gantt_chart.wait_rows() 找后道分配给该设备的正等待，再把等待
    区间裁到所选班次，按半开区间拆成 未开放 / 被工序占用 / 可用空闲 三部分。
  * 甘特图的“突出工单”只影响甘特图与图下等待文字；本分析区始终统计所选班次
    全部已排工单。
"""

from __future__ import annotations

from collections import OrderedDict

import pandas as pd
import streamlit as st

import gantt_chart as gc
import resource_load as rl
import sched_core as sc

SS_LOAD_SHIFT = "sch_load_shift"     # 分析班次选择（控件键，只影响本分析区）

LOAD_COLS = ["资源", "可用分钟", "已占分钟", "空闲分钟", "负荷率", "占用工单与工序号", "连续空档"]
NO_CAP = rl.NO_CAPACITY

# 统一 0–100% 负荷色阶（浅绿 → 浅黄 → 浅橙 → 橙红）
_LOAD_STOPS = [(0.0, (232, 245, 233)), (0.25, (255, 243, 205)), (0.5, (255, 224, 178)),
               (0.75, (255, 179, 153)), (1.0, (239, 154, 154))]
_GREY_BG = "#E0E0E0"
_GREY_FG = "#555555"


# ---------------------------------------------------------------- 纯函数（便于自测）

def build_report(plan: dict, frozen) -> dict:
    """按 09e 口径调用 load_report：显式列出全部设备与人员（含备用机、未分配人员）。"""
    snap = plan.get("snapshot") or {}
    state = plan.get("state") or {}
    include = {side: sc.resource_names(snap, side) for side in ("machines", "workers")}
    return rl.load_report(snap, plan.get("rows") or [], frozen_rows=frozen,
                          status=state.get("status"), include=include)


def shift_options(report: dict) -> list[str]:
    return [str(s.get("label", "")) for s in (report.get("shifts") or [])]


def pick_shift(report: dict, current: str | None):
    """返回当前班次块：当前选择有效则用它，否则回到首班。"""
    shifts = report.get("shifts") or []
    if not shifts:
        return None
    for s in shifts:
        if s.get("label") == current:
            return s
    return shifts[0]


def load_color(rate) -> str:
    """load_rate（0–1）→ 统一色阶 hex；None（零可用）为灰色。"""
    if rate is None:
        return _GREY_BG
    r = max(0.0, min(1.0, float(rate)))
    for (r0, c0), (r1, c1) in zip(_LOAD_STOPS, _LOAD_STOPS[1:]):
        if r <= r1:
            t = 0.0 if r1 == r0 else (r - r0) / (r1 - r0)
            rgb = tuple(int(round(a + (b - a) * t)) for a, b in zip(c0, c1))
            return "#%02x%02x%02x" % rgb
    return "#ef9a9a"


def ops_text(block: dict) -> str:
    """占用工单与工序号（含起止），如 "J1 #20（13:00–14:00）、J2 #20（14:00–15:30）"。"""
    ops = block.get("ops") or []
    if not ops:
        return "—"
    return "、".join(f"{o['job']} #{int(o['seq'])}（{o['start_hhmm']}–{o['end_hhmm']}）" for o in ops)


def gaps_text(block: dict) -> str:
    if block.get("load_rate") is None:
        return "—"
    gaps = block.get("gaps") or []
    if not gaps:
        return "无"
    return "、".join(f"{g['start_hhmm']}–{g['end_hhmm']}" for g in gaps)


def resource_table(blocks) -> tuple[pd.DataFrame, list]:
    """report 中的资源块 → 展示表（保持报告给出的顺序）+ 每行 load_rate。"""
    rows, rates = [], []
    for b in blocks:
        no_cap = b.get("load_rate") is None
        rows.append(OrderedDict([
            ("资源", b.get("resource", "")),
            ("可用分钟", int(b.get("capacity_min", 0))),
            ("已占分钟", int(b.get("used_min", 0))),
            ("空闲分钟", int(b.get("free_min", 0))),
            ("负荷率", NO_CAP if no_cap else b.get("load_pct", "")),
            ("占用工单与工序号", "—" if no_cap else ops_text(b)),
            ("连续空档", "—" if no_cap else gaps_text(b)),
        ]))
        rates.append(None if no_cap else b.get("load_rate"))
    return pd.DataFrame(rows, columns=LOAD_COLS), rates


def style_table(df: pd.DataFrame, rates: list):
    """st.table 用的 Styler：零可用整行灰色，其余行仅负荷率单元格按统一色阶着色。"""
    def row_bg(row):
        i = int(row.name)
        if rates[i] is None:
            return [f"background-color: {_GREY_BG}; color: {_GREY_FG};"] * len(row.index)
        return ["" for _ in row.index]

    def rate_bg(_col):
        out = []
        for r in rates:
            if r is None:
                out.append(f"background-color: {_GREY_BG}; color: {_GREY_FG};")
            else:
                out.append(f"background-color: {load_color(r)};")
        return out

    sty = (df.style
           .apply(row_bg, axis=1)
           .apply(rate_bg, subset=["负荷率"], axis=0)
           .set_properties(subset=["资源"], **{"font-weight": "bold"})
           .hide(axis="index"))
    return sty


# ---------------------------------------------------------------- 瓶颈线索

def ranking(blocks) -> list[dict]:
    """本班有加工占用（used_min>0 且负荷可用）的最高负荷资源，并列全部返回。"""
    cands = [b for b in blocks
             if b.get("load_rate") is not None and int(b.get("used_min", 0)) > 0]
    if not cands:
        return []
    top = max(b["load_rate"] for b in cands)
    return [b for b in cands if b["load_rate"] == top]


def top_line(side_zh: str, blocks) -> str:
    tops = ranking(blocks)
    if not tops:
        if any(b.get("load_rate") is not None for b in blocks):
            return f"本班无{side_zh}加工占用，不作最高负荷排名。"
        return f"本班{side_zh}均无可用时段，不作最高负荷排名。"
    head = f"最高负荷{side_zh}" + ("（并列）" if len(tops) > 1 else "")
    body = "；".join(
        f"{b['resource']}（{b['load_pct']}；已占 {int(b['used_min'])} / 可用 "
        f"{int(b['capacity_min'])} 分钟，空闲 {int(b['free_min'])} 分钟）"
        for b in tops)
    return f"{head}：{body}"


def _merge(ivs):
    out = []
    for a, b in sorted(ivs):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _len(ivs) -> int:
    return sum(b - a for a, b in ivs)


def machine_wait_checks(snapshot: dict, df_op: pd.DataFrame, machine_block: dict,
                        shift: dict, per_job: dict | None = None) -> list[dict]:
    """对一台最高负荷设备：找后道分配给它的正等待，拆等待期间设备状态（半开区间）。

    * 等待区间先按 ops_of 相邻工序（gantt_chart.wait_rows）求得，再裁到所选班次；
    * 拆成 被工序占用 / 可用空闲 / 未开放 三段，三者之和等于班内等待分钟；
    * 占用优先：若某工序落在日历可用区之外，也计为占用，保证三段互斥且求和成立。
    """
    lo, hi = [int(x) for x in shift["window"]]
    machine = machine_block["resource"]
    op_ivs = []
    for op in machine_block.get("ops") or []:
        a, b = max(int(op["start"]), lo), min(int(op["end"]), hi)
        if b > a:
            op_ivs.append((a, b, op))
    occ_union = _merge([(a, b) for a, b, _ in op_ivs])
    avail = _merge(rl.available_intervals(snapshot, "machines", machine, lo, hi))

    by_key = {(str(r["工单"]), int(r["工序号"])): r for r in df_op.to_dict("records")}
    checks = []
    for w in gc.wait_rows(snapshot, df_op):
        if w.get("缺失"):
            continue                              # 缺失的工序对直接跳过
        gap = int(w.get("分钟", 0))
        if gap <= 0:
            continue                              # 只统计正等待
        nxt = by_key.get((str(w["工单"]), int(w["后道"])))
        if nxt is None or nxt.get("设备") != machine:
            continue                              # 后道未分配给该设备
        w0, w1 = int(w["开始分钟"]), int(w["结束分钟"])
        a, b = max(w0, lo), min(w1, hi)
        if b <= a:
            continue                              # 等待不在所选班次内

        pieces = []
        for s, e, op in op_ivs:
            x, y = max(a, s), min(b, e)
            if y > x:
                pieces.append({
                    "job": str(op["job"]), "seq": int(op["seq"]),
                    "start": x, "end": y, "min": y - x,
                    "start_hhmm": sc.hhmm(snapshot, x), "end_hhmm": sc.hhmm(snapshot, y),
                })
        occ_min = _len(_merge([(o["start"], o["end"]) for o in pieces]))
        rest = rl._subtract([(a, b)], _merge([(o["start"], o["end"]) for o in pieces]))
        idle_ivs = []
        for ra, rb in rest:                       # 剩余时段 ∩ 设备可用 = 可用空闲
            for c, d in avail:
                x, y = max(ra, c), min(rb, d)
                if y > x:
                    idle_ivs.append((x, y))
        idle_min = _len(_merge(idle_ivs))
        unavail_min = (b - a) - occ_min - idle_min

        info = (per_job or {}).get(str(w["工单"]), {}) or {}
        tard = info.get("tardiness")
        checks.append({
            "machine": machine, "job": str(w["工单"]), "seq": int(w["后道"]),
            "wait_start": w0, "wait_end": w1, "start": a, "end": b,
            "wait_min": b - a, "full_wait_min": gap,
            "tardiness": None if tard is None else int(tard),
            "unavail_min": int(unavail_min), "occupied_min": int(occ_min),
            "idle_min": int(idle_min), "occupied": pieces,
        })
    return checks


def wait_check_lines(snapshot: dict, checks: list[dict]) -> list[str]:
    """等待核对文字行：工单、等待起止与分钟、该单预计延期、设备三态分钟明细。"""
    lines = []
    for c in checks:
        prefix = ""
        if (c["start"], c["end"]) != (c["wait_start"], c["wait_end"]):
            prefix = (f"原等待 {sc.hhmm(snapshot, c['wait_start'])}–"
                      f"{sc.hhmm(snapshot, c['wait_end'])}，")
        tard = c.get("tardiness")
        tard_txt = "延期不可判断" if tard is None else f"预计延期 {int(tard)} 分钟"
        parts = [f"{c['machine']} 未开放 {c['unavail_min']} 分钟",
                 f"被工序占用 {c['occupied_min']} 分钟"]
        if c["occupied"]:
            occ_txt = "、".join(f"{o['start_hhmm']}–{o['end_hhmm']} 由 {o['job']} #{o['seq']} 占用"
                               for o in c["occupied"])
            parts[1] += f"（{occ_txt}）"
        parts.append(f"可用空闲 {c['idle_min']} 分钟")
        lines.append(
            f"{c['job']} #{c['seq']} 等待 {sc.hhmm(snapshot, c['start'])}–{sc.hhmm(snapshot, c['end'])}"
            f"（{prefix}班内 {c['wait_min']} 分钟；{c['job']} {tard_txt}）："
            + "、".join(parts) + "。")
    return lines


# ---------------------------------------------------------------- 页面

def render_analysis(plan: dict, df_op: pd.DataFrame, frozen) -> None:
    """在工序排程表下方展示“资源负荷与瓶颈分析”（只读当前方案）。"""
    st.markdown("#### 资源负荷与瓶颈分析")
    report = build_report(plan, frozen)
    if not report.get("ok"):
        st.warning(f"负荷分析未执行：{report.get('reason') or '未给出原因'}")
        return

    snap = plan.get("snapshot") or {}
    st.caption(
        "合成案例，仅计已排工序；企业缺少工艺路线、工时、人员授权或日历的在制单未计入负荷。"
        "空闲分钟按整班统计（含案例时刻前的空档）；能否接单还需核对人机共同空档。"
    )

    options = shift_options(report)
    if not options:
        st.info("本次方案没有可分析的班次。")
        return

    cur = st.session_state.get(SS_LOAD_SHIFT, options[0])
    if cur not in options:
        # 重新排产后旧班次选项失效：丢弃旧选择，回到首班
        del st.session_state[SS_LOAD_SHIFT]
        cur = options[0]
    label = st.selectbox("分析班次（只更新本分析区，甘特图仍为首班）", options,
                         index=options.index(cur), key=SS_LOAD_SHIFT)
    shift = pick_shift(report, label) or (report["shifts"][0])
    lo, hi = [int(x) for x in shift["window"]]
    st.caption(
        f"当前分析班次：{shift['label']}（{sc.hhmm(snap, lo)}–{sc.hhmm(snap, hi)}，共 {hi - lo} 分钟）。"
        "色阶：0% 浅绿 → 100% 橙红；灰色“无可用时段”不参与排名。"
        "两组均沿用报告的负荷率降序。"
    )

    st.markdown("##### 设备负荷（按负荷率降序）")
    df_m, rates_m = resource_table(shift["machines"])
    st.table(style_table(df_m, rates_m))

    st.markdown("##### 人员负荷（按负荷率降序）")
    df_w, rates_w = resource_table(shift["workers"])
    st.table(style_table(df_w, rates_w))

    st.markdown("##### 瓶颈线索")
    top_m = ranking(shift["machines"])
    top_w = ranking(shift["workers"])
    st.markdown(f"• {top_line('设备', shift['machines'])}")
    st.markdown(f"• {top_line('人员', shift['workers'])}")

    if not top_m and not top_w:
        st.info("本班各资源均无加工占用（或均无可用时段），不输出等待核对与瓶颈结论。")
        return

    per_job = (plan.get("metrics") or {}).get("per_job") or {}
    for mb in top_m:
        checks = machine_wait_checks(snap, df_op, mb, shift, per_job)
        if not checks:
            st.markdown(f"• {mb['resource']}：本班没有“后道分配给该设备且等待为正”的相邻工序对。")
            continue
        for line in wait_check_lines(snap, checks):
            st.markdown(f"• {line}")
    st.caption("以上只是等待期间设备状态的重叠线索，供排查参考；设备负荷最高或等待期间被占用，不直接等同于延期的原因。")
