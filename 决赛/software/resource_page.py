# -*- coding: utf-8 -*-
r"""决赛第 09c 步｜设备与人员资源工作台（只读、匿名汇总）

- 从项目“数据”目录只读读取两份企业资料，复用第 04 步 resource_data 的解析逻辑；
- 页面、终端与报错只接收匿名投影：设备表的车间 / 类别 / 数量 / 缺失字段名，
  人员表的部门 / 工种 / 等级 / 缺失字段名；人员姓名、设备编号、原始备注与完整
  资源对象都不送入页面、日志与报错；
- 只做资源台账、筛选与汇总，不做工序适配、设备授权、排班在岗或产能结论。
- 解析结果只保存在当前会话的独立键中（res_*），与“在制与交期”页状态互不影响。
"""

from __future__ import annotations

import re
import sys
from collections import Counter, OrderedDict
from pathlib import Path

import pandas as pd
import streamlit as st

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]                      # resource_page.py -> software -> 决赛 -> 项目根
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import resource_data as rd                  # noqa: E402

DATA = ROOT / "数据"
EQUIP_PATH = DATA / "主要设备清单-YM2612.xls"
PEOPLE_PATH = DATA / "现有人员技能等级划分.xlsx"

# 当前会话状态键（与在制页的 source/analysis/... 完全分开）
SS_EQ = "res_equipment"
SS_EQ_META = "res_equipment_meta"
SS_PE = "res_people"
SS_PE_META = "res_people_meta"
SS_ERR_EQ = "res_err_equipment"
SS_ERR_PE = "res_err_people"
SS_LOADED = "res_loaded"

# 筛选控件键
KEY_EQ_WS = "res_f_eq_workshop"
KEY_EQ_CAT = "res_f_eq_category"
KEY_PE_DEPT = "res_f_pe_dept"
KEY_PE_TRADE = "res_f_pe_trade"
KEY_PE_GRADE = "res_f_pe_grade"

ALL = "全部"
GRADE_PENDING = "待核"
PENDING_WS = "（未填车间）"
PENDING_CAT = "（未填类别）"
PENDING_DEPT = "（未填部门）"
PENDING_TRADE = "（未填工种）"

ERR_EQ_TEXT = "设备清单读取失败。请确认文件存在、格式正确且未被其他程序占用，然后点击“重新读取”重试。"
ERR_PE_TEXT = "人员技能表读取失败。请确认文件存在、格式正确且未被其他程序占用，然后点击“重新读取”重试。"

NOTE_NOT_PROVIDED = (
    "技能等级只表示企业登记的技能水平，不代表具体设备的操作授权，也不代表某日当班在岗。"
    "设备与工序适配、设备操作授权、人员排班与在岗、停机及可用时段均仍待确认；"
    "本页只做资源台账与筛选汇总，不做排产、产能或人机调配计算。"
)


# ---------------------------------------------------------------- 文本与匿名投影
_WS_RE = re.compile(r"\s+")


def _clean(text) -> str:
    """折叠内部空白/换行并去掉首尾空白，仅用于页面展示。"""
    return _WS_RE.sub(" ", str(text or "")).strip()


def _fmt_num(v) -> str:
    if v is None:
        return "0"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "0"
    if abs(f - round(f)) < 1e-9:
        return str(int(round(f)))
    return f"{f:.2f}".rstrip("0").rstrip(".")


def project_equipment(equip) -> list:
    """把设备对象投影成匿名记录：不含设备编号、品牌、型号、备注原文。"""
    out = []
    for e in equip:
        ws = _clean(getattr(e, "workshop", ""))
        cat = _clean(getattr(e, "category", ""))
        qty = getattr(e, "qty", None)
        out.append({
            "ws_key": rd._str_key(ws),
            "ws_name": ws or PENDING_WS,
            "cat_key": rd._str_key(cat),
            "cat_name": cat or PENDING_CAT,
            "qty": None if qty is None else float(qty),
            "multi": bool(getattr(e, "multi_code", False)),
            "missing": tuple(str(m) for m in getattr(e, "missing", ())),
        })
    return out


def grade_key(grade) -> str:
    """高级/中级/初级原样归类；缺失或其他写法单列“待核”，不推断授权。"""
    k = rd._str_key(str(grade or ""))
    return k if k in rd.GRADE_KEYS else GRADE_PENDING


def project_people(people) -> list:
    """把人员对象投影成匿名记录：不含姓名、从业年限数值，只保留缺失字段名。"""
    out = []
    for p in people:
        dept = getattr(p, "dept", "")
        trade = _clean(getattr(p, "trade", ""))
        dept_disp = rd._str_key(str(dept or ""))        # 部门名整理内部空白与换行
        out.append({
            "dept_key": dept_disp,
            "dept_name": dept_disp or PENDING_DEPT,
            "trade_key": rd._str_key(trade),
            "trade_name": trade or PENDING_TRADE,
            "grade": grade_key(getattr(p, "grade", "")),
            "missing": tuple(str(m) for m in getattr(p, "missing", ())),
        })
    return out


# ---------------------------------------------------------------- 读取
def _load_all(ss) -> None:
    """读取两份资料；某一份失败只清该表旧结果，另一份照常可用。"""
    try:
        equip, emeta = rd.read_equipment(str(EQUIP_PATH))
    except Exception:
        ss[SS_EQ] = None
        ss[SS_EQ_META] = None
        ss[SS_ERR_EQ] = ERR_EQ_TEXT
    else:
        ss[SS_EQ] = project_equipment(equip)
        ss[SS_EQ_META] = {
            "sheet": emeta.get("sheet", ""),
            "header_row": emeta.get("header_row"),
            "records": len(equip),
        }
        ss[SS_ERR_EQ] = ""

    try:
        people, pmeta = rd.read_personnel(str(PEOPLE_PATH))
    except Exception:
        ss[SS_PE] = None
        ss[SS_PE_META] = None
        ss[SS_ERR_PE] = ERR_PE_TEXT
    else:
        ss[SS_PE] = project_people(people)
        ss[SS_PE_META] = {
            "sheet": pmeta.get("sheet", ""),
            "header_row": pmeta.get("header_row"),
            "records": len(people),
            "grade_rules": OrderedDict((str(k), _clean(v)) for k, v in (pmeta.get("grade_rules") or {}).items()),
        }
        ss[SS_ERR_PE] = ""

    ss[SS_LOADED] = True


# ---------------------------------------------------------------- 筛选控件
def _reset(*keys) -> None:
    for k in keys:
        st.session_state[k] = ALL


def _options(rows, key_field: str, name_field: str):
    """按分组键去重生成筛选项；返回 (选项列表[含全部], 显示名→键)。"""
    key_to_name = OrderedDict()
    for r in rows:
        k = r[key_field]
        if k not in key_to_name:
            key_to_name[k] = r[name_field]
    ordered = sorted(key_to_name, key=lambda k: (k == "", key_to_name[k]))
    opts = [ALL] + [key_to_name[k] for k in ordered]
    return opts, {key_to_name[k]: k for k in ordered}


def _select(label: str, key: str, options: list) -> str:
    cur = st.session_state.get(key)
    if cur not in options:
        st.session_state[key] = ALL
        cur = ALL
    return st.selectbox(label, options, index=options.index(cur), key=key)


# ---------------------------------------------------------------- 设备资源
def _render_equipment(ss):
    """渲染设备台账与筛选汇总，返回当前筛选视图（不可用为 None）。"""
    rows = ss.get(SS_EQ)
    st.markdown("#### 设备资源")
    if rows is None:
        st.info("设备清单当前不可用；按上方提示处理后可点击“重新读取”。")
        return None
    if not rows:
        st.info("设备清单中没有记录。")
        return None

    ws_opts, ws_map = _options(rows, "ws_key", "ws_name")
    cat_opts, cat_map = _options(rows, "cat_key", "cat_name")

    c1, c2, c3 = st.columns([2, 2, 1])
    with c1:
        ws = _select("所属车间", KEY_EQ_WS, ws_opts)
    with c2:
        cat = _select("设备类别", KEY_EQ_CAT, cat_opts)
    with c3:
        st.write("")
        st.button("恢复全部", key="res_reset_eq", on_click=_reset,
                  args=(KEY_EQ_WS, KEY_EQ_CAT))

    wk = None if ws == ALL else ws_map.get(ws, "")
    ck = None if cat == ALL else cat_map.get(cat, "")
    view = [r for r in rows
            if (wk is None or r["ws_key"] == wk)
            and (ck is None or r["cat_key"] == ck)]

    qty_known = [r["qty"] for r in view if r["qty"] is not None]
    qty_pending = len(view) - len(qty_known)
    qty_sum = float(sum(qty_known))
    cat_count = len({r["cat_key"] for r in view})
    multi_n = sum(1 for r in view if r["multi"])

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("设备记录数", f"{len(view)} 条", help="按原表记录行计，不拆多编号行")
    m2.metric("数量合计", f"{_fmt_num(qty_sum)} 台",
              help="按原行“数量”求和；含多个编号的记录按原行数量计一次、不拆分；不含数量待核记录")
    m3.metric("设备类别数", f"{cat_count} 类", help="当前筛选范围内出现的设备类别数")
    m4.metric("数量待核", f"{qty_pending} 条", help="原表数量为空或不是数值；单列待核，不计入数量合计")
    st.caption(f"当前筛选含多个设备编号的记录 {multi_n} 条，按原行数量计一次，未拆分编号。")

    if not view:
        st.info("当前筛选条件下没有设备记录。可调整车间/类别筛选或点击“恢复全部”。")
        return []

    # 各车间台数（按原行数量求和）
    ws_stat = OrderedDict()
    for r in view:
        d = ws_stat.setdefault(r["ws_key"], {"name": r["ws_name"], "qty": 0.0, "pending": 0})
        if r["qty"] is None:
            d["pending"] += 1
        else:
            d["qty"] += r["qty"]
    st.markdown("**各车间台数**")
    chart_rows = [{"车间": d["name"], "台数": round(d["qty"], 4)}
                  for d in sorted(ws_stat.values(), key=lambda d: d["name"])]
    st.bar_chart(pd.DataFrame(chart_rows), x="车间", y="台数")
    pend_ws = [d["name"] for d in ws_stat.values() if d["pending"]]
    if pend_ws:
        st.caption(f"数量待核的车间：{'、'.join(pend_ws)}；其待核记录未计入图中台数。")

    # 车间 × 类别汇总
    grp = OrderedDict()
    for r in view:
        k = (r["ws_key"], r["cat_key"])
        g = grp.setdefault(k, {"ws": r["ws_name"], "cat": r["cat_name"], "n": 0, "qty": 0.0})
        g["n"] += 1
        if r["qty"] is not None:
            g["qty"] += r["qty"]
    table = [{"车间": g["ws"], "设备类别": g["cat"], "记录数": g["n"], "台数": round(g["qty"], 4)}
             for g in sorted(grp.values(), key=lambda g: (g["ws"], g["cat"]))]
    st.markdown("**车间 × 设备类别汇总**")
    st.dataframe(
        pd.DataFrame(table, columns=["车间", "设备类别", "记录数", "台数"]),
        width="stretch", hide_index=True,
    )
    return view


# ---------------------------------------------------------------- 人员资源
def _render_people(ss):
    """渲染人员台账与筛选汇总，返回当前筛选视图（不可用为 None）。"""
    rows = ss.get(SS_PE)
    st.markdown("#### 人员资源")
    if rows is None:
        st.info("人员技能表当前不可用；按上方提示处理后可点击“重新读取”。")
        return None
    if not rows:
        st.info("人员技能表中没有记录。")
        return None

    dept_opts, dept_map = _options(rows, "dept_key", "dept_name")
    trade_opts, trade_map = _options(rows, "trade_key", "trade_name")
    has_pending = any(r["grade"] == GRADE_PENDING for r in rows)
    grade_opts = [ALL] + list(rd.GRADE_KEYS) + ([GRADE_PENDING] if has_pending else [])

    d1, d2, d3, d4 = st.columns([2, 2, 2, 1])
    with d1:
        dept = _select("所属部门", KEY_PE_DEPT, dept_opts)
    with d2:
        trade = _select("工种", KEY_PE_TRADE, trade_opts)
    with d3:
        grade = _select("技能等级", KEY_PE_GRADE, grade_opts)
    with d4:
        st.write("")
        st.button("恢复全部", key="res_reset_pe", on_click=_reset,
                  args=(KEY_PE_DEPT, KEY_PE_TRADE, KEY_PE_GRADE))

    dk = None if dept == ALL else dept_map.get(dept, "")
    tk = None if trade == ALL else trade_map.get(trade, "")
    gk = None if grade == ALL else grade
    view = [r for r in rows
            if (dk is None or r["dept_key"] == dk)
            and (tk is None or r["trade_key"] == tk)
            and (gk is None or r["grade"] == gk)]

    cnt = Counter(r["grade"] for r in view)
    m = st.columns(5)
    m[0].metric("当前人数", f"{len(view)} 人")
    for i, g in enumerate(rd.GRADE_KEYS, start=1):
        m[i].metric(g, f"{cnt.get(g, 0)} 人", help="按企业登记的技能等级原样归类，不代表设备操作授权")
    m[4].metric(GRADE_PENDING, f"{cnt.get(GRADE_PENDING, 0)} 人",
                help="技能等级为空或不属于高级/中级/初级；单列待核，不计入三个等级")
    st.caption("部门取自合并单元格、名称中的空白与换行已整理；技能等级只作登记信息保存。")

    if not view:
        st.info("当前筛选条件下没有人员记录。可调整部门/工种/等级筛选或点击“恢复全部”。")
        return []

    grp = OrderedDict()
    for r in view:
        k = (r["dept_key"], r["trade_key"])
        g = grp.setdefault(k, {
            "dept": r["dept_name"], "trade": r["trade_name"], "n": 0,
            "高级": 0, "中级": 0, "初级": 0, GRADE_PENDING: 0,
        })
        g["n"] += 1
        g[r["grade"]] += 1
    table = [{
        "部门": g["dept"], "工种": g["trade"],
        "高级": g["高级"], "中级": g["中级"], "初级": g["初级"],
        "合计": g["n"],
    } for g in sorted(grp.values(), key=lambda g: (g["dept"], g["trade"]))]
    st.markdown("**部门 × 工种构成**")
    st.dataframe(
        pd.DataFrame(table, columns=["部门", "工种", "高级", "中级", "初级", "合计"]),
        width="stretch", hide_index=True,
    )
    if cnt.get(GRADE_PENDING):
        st.caption(f"等级待核 {cnt[GRADE_PENDING]} 人已计入“合计”，未计入高级/中级/初级。")
    return view


# ---------------------------------------------------------------- 资料缺口
def _missing_lines(view, label: str) -> list:
    if view is None:
        return [f"{label}：当前不可用。"]
    c = Counter()
    for r in view:
        for f in r["missing"]:
            c[f] += 1
    if not view:
        return [f"{label}：当前筛选范围内没有记录。"]
    if not c:
        return [f"{label}：当前筛选范围内未发现字段缺失。"]
    parts = [f"{name} {c[name]} 条" for name in sorted(c, key=lambda n: (-c[n], n))]
    return [f"{label}：" + "；".join(parts)]


def _render_gaps(ss, eq_view, pe_view) -> None:
    with st.expander("资料缺口与未提供信息", expanded=False):
        st.markdown("**当前筛选范围内缺失字段条数**")
        for item in _missing_lines(eq_view, "设备表"):
            st.markdown(f"- {item}")
        for item in _missing_lines(pe_view, "人员表"):
            st.markdown(f"- {item}")
        st.caption("缺失字段按第 04 步规则保留为空并在此单列，不补造数值、能力或授权；筛选为“全部”时即整表口径。")
        st.markdown("**当前资料尚未提供**")
        for item in rd.NOT_PROVIDED:
            st.markdown(f"- {item}")
        st.markdown("**依据说明**")
        st.markdown(f"- {NOTE_NOT_PROVIDED}")
        rules = (ss.get(SS_PE_META) or {}).get("grade_rules") or {}
        if rules:
            st.markdown("**技能等级说明（企业原表原样，不作授权用）**")
            for lab, text in rules.items():
                st.markdown(f"- {lab}：{text}")


# ---------------------------------------------------------------- 入口
def render(ss) -> None:
    """在“设备与人员”标签页内渲染资源工作台；不触碰在制页状态。"""
    st.markdown("### 设备与人员资源")
    st.caption("只读读取项目“数据”目录的设备清单与人员技能表；页面只展示匿名汇总，"
               "车间/部门、工种与等级按原表名称，缺失字段单列待核。")

    left, right = st.columns([1, 4])
    with left:
        label = "重新读取" if ss.get(SS_LOADED) else "读取资源资料"
        clicked = st.button(label, key="res_load_btn", type="primary", width="stretch")
    if clicked:
        _load_all(ss)

    if not ss.get(SS_LOADED):
        with right:
            st.caption("尚未读取；点击左侧按钮开始。当前会话内只读读取，不影响“在制与交期”页。")
        st.info("设备与人员资料尚未读取。点击“读取资源资料”从企业资料生成本页汇总。")
        return

    with right:
        st.caption("来源：设备清单与人员技能等级表（只读）；解析结果仅保存在当前会话，"
                   "切换标签页或刷新资源不会清除“在制与交期”页已导入的结果。")

    if ss.get(SS_ERR_EQ):
        st.error(ss[SS_ERR_EQ])
    if ss.get(SS_ERR_PE):
        st.error(ss[SS_ERR_PE])

    eq_view = _render_equipment(ss)
    pe_view = _render_people(ss)
    _render_gaps(ss, eq_view, pe_view)
