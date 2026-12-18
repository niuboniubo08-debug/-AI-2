# -*- coding: utf-8 -*-
"""第 09f-2 步回归：人员调配与交期对比工作台（合成案例 · 人员调配，匿名）。

覆盖：纯函数基准（时段选项、11 窗/12 窗对比、负荷对照、说明句、冻结句、状态文案）、
AppTest 首屏不求解、直接切“人员调配”首次点击 build_plan 调用 2 次、
11 窗对比表逐格、换时段清旧结果且不求解、12 窗 0 变动/负荷 0.00%/到岗未分配、
换回 11 窗复用基准（+1 次调用）、切设备场景一键排产（设备 420）不干扰人员结果、
切回人员保留结果不重算、候选不可用/异常保留有效基准并重试、
新会话基准异常/基准不可用停止后续求解并可重试、匿名检查。
"""
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")

from streamlit.testing.v1 import AppTest

import machine_trial as mt
import plan_compare as pc
import resource_data as rd
import run_step08a as a08
import run_step08b as b08
import sched_core as sc
import worker_trial as wt

# ---------------------------------------------------------------- A. 纯函数（不计入 AppTest 次数）
cat = wt.window_catalog()
assert [c[0] for c in cat] == ["W3 11:00–12:00 支援", "W3 12:00–13:00 支援"], cat
assert [c[1] for c in cat] == [[[180, 240]], [[240, 300]]], cat
assert wt.find_window("W3 11:00–12:00 支援") == [[180, 240]]
assert wt.find_window("不存在") is None

snap0 = b08.snapshot_base()
machines_ok, workers_ok = sc.eligible(snap0, "钻")
assert machines_ok == ["M3", "M4"], machines_ok
assert workers_ok == ["W1", "W3"], workers_ok
assert "W3" not in snap0["availability"]["workers"]
assert snap0["workers"]["W3"] == ["钻"]
assert sc.hhmm(snap0, 150) == "10:30" and sc.hhmm(snap0, 240) == "12:00"
assert sc.hhmm(snap0, 330) == "13:30"

frozen = a08.frozen_rows(snap0)
base = pc.build_plan(snap0, frozen, "无支援", **b08.LOAD)
assert base["state"]["usable"] and base["state"]["optimal_proven"]
m_b = base["metrics"]
assert m_b["on_time"] == "0/2" and m_b["weighted_tardiness"] == 240 and m_b["makespan_hhmm"] == "14:30"
assert (m_b["per_job"]["J1"]["end_hhmm"], m_b["per_job"]["J1"]["tardiness"]) == ("13:00", 60)
assert (m_b["per_job"]["J2"]["end_hhmm"], m_b["per_job"]["J2"]["tardiness"]) == ("14:30", 60)


def cand_of(wins, label):
    trial = copy.deepcopy(base["snapshot"])
    trial["availability"]["workers"]["W3"] = copy.deepcopy(wins)
    plan = pc.build_plan(trial, frozen, label, change_basis=base["rows"], **b08.LOAD)
    return plan, pc.compare(base, plan)


c11, cmp11 = cand_of([[180, 240]], "W3 11:00–12:00 支援")
c12, cmp12 = cand_of([[240, 300]], "W3 12:00–13:00 支援")
for c in (c11, c12):
    assert c["state"]["usable"] and c["state"]["optimal_proven"]
assert c11["metrics"]["on_time"] == "2/2" and c11["metrics"]["weighted_tardiness"] == 0
assert c11["metrics"]["makespan_hhmm"] == "13:30"
assert (c11["metrics"]["per_job"]["J1"]["end_hhmm"], c11["metrics"]["per_job"]["J1"]["tardiness"]) == ("12:00", 0)
assert (c11["metrics"]["per_job"]["J2"]["end_hhmm"], c11["metrics"]["per_job"]["J2"]["tardiness"]) == ("13:30", 0)
assert cmp11["summary"]["changed_ops"] == 2
assert c12["metrics"]["on_time"] == "0/2" and c12["metrics"]["weighted_tardiness"] == 240
assert c12["metrics"]["makespan_hhmm"] == "14:30"
assert cmp12["summary"]["changed_ops"] == 0

# 基准表
_dfsum = mt.summary_table(cmp11)
assert list(_dfsum.columns) == mt.SUMMARY_COLS == ["指标", "调配前（基准）", "试算后（候选）"]
rowsum = _dfsum.set_index("指标")
assert rowsum.loc["按时单数"].tolist() == ["0/2", "2/2"]
assert str(rowsum.loc["总加权延期（分钟）", "调配前（基准）"]) == "240"
assert rowsum.loc["最晚完工"].tolist() == ["14:30", "13:30"]
assert rowsum.loc["变动工序数（道）"].tolist() == ["—", "2"]

# 变动工序
chg = mt.changes_table(cmp11, c11["snapshot"]).to_dict("records")
assert len(chg) == 2
assert [(r["工单"], int(r["工序号"])) for r in chg] == [("J1", 20), ("J2", 20)]
assert chg[0]["人员（前→后）"] == "W1 → W3"
assert chg[1]["人员（前→后）"] == "W1 → W1"
assert mt.changes_table(cmp12, c12["snapshot"]).empty

# 人员负荷表（11 窗）
wl11 = wt.worker_load_table(cmp11).set_index("资源")
assert list(wt.worker_load_table(cmp11).columns) == wt.LOAD_COLS_W
assert wl11.loc["W1"].tolist() == ["360 → 360", "270 → 210", "90 → 150", "75.00% → 58.33%",
                                   "已承担 3 道工序：J1 #10、J1 #20、J2 #20 → 已承担 2 道工序：J1 #10、J2 #20"]
assert wl11.loc["W2"].tolist() == ["480 → 480", "180 → 180", "300 → 300", "37.50% → 37.50%",
                                   "已承担 1 道工序：J2 #10 → 已承担 1 道工序：J2 #10"]
assert wl11.loc["W3"].tolist() == ["0 → 60", "0 → 60", "0 → 0", "无可用时段 → 100.00%",
                                   "未到岗 → 已承担 1 道工序：J1 #20"]
ml11 = wt.machine_load_table(cmp11).set_index("设备")
assert list(wt.machine_load_table(cmp11).columns) == wt.LOAD_COLS_M
assert ml11.loc["M3"].tolist() == ["300 → 300", "150 → 150", "150 → 150", "50.00% → 50.00%",
                                   "已开放 → 已开放"]

# 人员负荷表（12 窗）
wl12 = wt.worker_load_table(cmp12).set_index("资源")
assert wl12.loc["W1"].tolist() == ["360 → 360", "270 → 270", "90 → 90", "75.00% → 75.00%",
                                   "已承担 3 道工序：J1 #10、J1 #20、J2 #20 → 已承担 3 道工序：J1 #10、J1 #20、J2 #20"]
assert wl12.loc["W3"].tolist() == ["0 → 60", "0 → 0", "0 → 60", "无可用时段 → 0.00%",
                                   "未到岗 → 到岗未分配任务"]
ml12 = wt.machine_load_table(cmp12).set_index("设备")
assert ml12.loc["M3", "负荷率（前→后）"] == "50.00% → 50.00%"

# 说明句
lines11 = wt.explanation_lines(base, c11, cmp11)
assert lines11[0] == "W1 在岗时段：08:00–10:00、12:00–16:00；不在岗时段：10:00–12:00（不在岗时不参与排程）。", lines11[0]
assert lines11[1] == "W3 支援窗口：11:00–12:00（共 60 分钟）；无支援基准中 W3 未列日历（未到岗）。", lines11[1]
assert any("W3 到岗后承担 J1 #20（11:00–12:00，M3）" in s and "提前 60 分钟" in s for s in lines11), lines11
assert any("W1 于 12:00 接续 J2 #20（12:00–13:30，M3）" in s and "首尾相接" in s for s in lines11), lines11
lines12 = wt.explanation_lines(base, c12, cmp12)
assert any("W3 到岗但未获分配任务：支援窗口 12:00–13:00 与 M3 上的 J1 #20（W1，12:00–13:00）重合" in s
           and "M4 未开放" in s for s in lines12), lines12
assert lines12[-1] == "与无支援基准相比，各工序的设备、人员与起止时刻没有变化（变动工序 0 道），交期指标相同。", lines12[-1]
assert not any("提前" in s for s in lines12)

# 冻结句与结论句、状态文案
assert wt.frozen_text(c11) == "冻结工序保持：J1 #10（M1/W1，08:00–10:00）、J2 #10（M2/W2，08:00–11:00）。"
assert wt.frozen_text(c12) == wt.frozen_text(c11)
assert mt.conclusion_text(cmp11) == "与调配前相比：J1 提前 60 分钟、J2 提前 60 分钟。"
assert mt.conclusion_text(cmp12) == "与调配前相比：各工单完工时刻不变，交期没有改善。"
assert mt.state_texts(c11["state"]) == ("OPTIMAL · 已证明最优", "通过（0 个问题）")
assert wt.base_summary_table(base).to_dict("records")[0] == {"指标": "按时单数", "无支援（基准）": "0/2"}

# 匿名：页面文案与表头不出现真实姓名
_people, _ = rd.read_personnel(ROOT / "数据" / "现有人员技能等级划分.xlsx")
_names = [p.name for p in _people if p.name]
assert len(_names) >= 30, len(_names)
_page = "\n".join(wt.explanation_lines(base, c11, cmp11) + wt.explanation_lines(base, c12, cmp12)
                  + [wt.frozen_text(c11), mt.conclusion_text(cmp11),
                     wt.worker_load_table(cmp11).to_string(), wt.machine_load_table(cmp11).to_string(),
                     wt.worker_load_table(cmp12).to_string(), wt.machine_load_table(cmp12).to_string()])
assert not [n for n in _names if n in _page], [n for n in _names if n in _page]
print("A 纯函数：时段、基准/11 窗/12 窗对比、负荷表、说明句、冻结句、匿名 [PASS]")

# ---------------------------------------------------------------- AppTest 计数与注入
orig_build = pc.build_plan
calls = {"n": 0}
FAIL = {"mode": None}


def counted_build(*a, **k):
    calls["n"] += 1
    mode = FAIL["mode"]
    if mode == "raise":
        FAIL["mode"] = None
        raise RuntimeError("模拟求解异常")
    if mode == "unusable":
        FAIL["mode"] = None
        return {"label": "模拟不可用", "snapshot": copy.deepcopy(a[0]) if a else {},
                "result": {}, "state": {"usable": False, "status": "INFEASIBLE",
                                        "status_zh": "无可行解", "optimal_proven": False,
                                        "problems": [], "reason": "合成测试：模拟不可用"},
                "rows": [], "metrics": None, "load": None, "rows_brief": []}
    return orig_build(*a, **k)


pc.build_plan = counted_build


def make_at():
    app = AppTest.from_file(str(HERE / "app.py"), default_timeout=600)
    app.run()
    return app


def no_exc(at, tag):
    assert not at.exception, f"{tag} 异常: {[e.value for e in at.exception]}"


def sched_of(at):
    return at.tabs[-1]


def tables_of(at):
    return sched_of(at).table


def table_with(at, *cols):
    hits = [t.value.to_dict("records") for t in tables_of(at)
            if list(t.value.columns) == list(cols)]
    assert len(hits) == 1, ([list(t.value.columns) for t in tables_of(at)], cols)
    return hits[0]


def tables_by(at, col):
    return [t.value.to_dict("records") for t in tables_of(at) if col in list(t.value.columns)]


def md_of(at):
    return "\n".join(m.value for m in sched_of(at).markdown)


def cap_of(at):
    return "\n".join(c.value for c in sched_of(at).caption)


def info_of(at):
    return "\n".join(i.value for i in sched_of(at).info)


def err_of(at):
    return "\n".join(e.value for e in sched_of(at).error)


def warn_of(at):
    return "\n".join(w.value for w in sched_of(at).warning)


def btn_of(at, key):
    return next(b for b in at.button if b.key == key)


def sel_of(at):
    return next(s for s in at.selectbox if s.key == wt.SS_WIN)


def radio_of(at, key):
    return next(r for r in at.radio if r.key == key)


def click_at(at, key):
    btn_of(at, key).click()
    at.run()


WIN11, WIN12 = "W3 11:00–12:00 支援", "W3 12:00–13:00 支援"

# ---------------------------------------------------------------- B. 新会话首屏 → 直接进人员案例
at = make_at()
no_exc(at, "首屏")
assert len(at.tabs) == 3
assert radio_of(at, "source").label == "数据来源"
sc_radio = radio_of(at, "sch_scene")
assert sc_radio.value == "备用设备调配" and sc_radio.options == ["备用设备调配", "人员调配", "方案对比", "已发布计划", "车间任务"]
assert not at.selectbox, [(s.key, s.value) for s in at.selectbox]
assert calls["n"] == 0, calls
assert not tables_of(at)
assert not err_of(at)

radio_of(at, "sch_scene").set_value("人员调配").run()
no_exc(at, "切人员场景")
assert calls["n"] == 0
assert not any(b.key == "sch_run_btn" for b in at.button)
assert btn_of(at, wt.BTN_KEY).label == "试算人员调配"
s = sel_of(at)
assert s.value == WIN11 and list(s.options) == [WIN11, WIN12], (s.value, s.options)
assert "合成案例 · 人员调配" in md_of(at)
title_cap = cap_of(at)
for frag in ["演示时刻 10:30", "钻床 M3 于 11:00 开放", "备用钻床 M4 未开放", "W1 在 10:00–12:00 离岗",
             "W2 仅能铣", "W3 具备钻工技能", "J1 交期 12:00", "J2 交期 13:30"]:
    assert frag in title_cap, (frag, title_cap)
assert "可支援人选：W3（钻工）；技能核对（钻）：通过，可承担钻工序。界面只显示代号与工种。" in cap_of(at)
assert "尚未试算" in info_of(at) and "首次点击先生成无支援基准" in info_of(at)
assert not tables_of(at)
assert not err_of(at)
print("B 新会话：默认备用设备；切人员调配不求解、选项/说明/技能核对正确 [PASS]")

# ---------------------------------------------------------------- C. 首次点击试算人员调配：+2 次调用
before = calls["n"]
click_at(at, wt.BTN_KEY)
no_exc(at, "首次试算")
assert calls["n"] == before + 2, calls
assert btn_of(at, wt.BTN_KEY).label == "试算人员调配"
ss = at.session_state
assert ss["sch_worker_error"] == ""
b_plan, c_plan, cmp_ = ss["sch_worker_base"], ss["sch_worker_cand"], ss["sch_worker_compare"]
assert b_plan["state"]["usable"] and c_plan["state"]["usable"] and cmp_ is not None
assert b_plan["metrics"]["weighted_tardiness"] == 240 and b_plan["metrics"]["on_time"] == "0/2"
assert c_plan["metrics"]["weighted_tardiness"] == 0 and c_plan["metrics"]["on_time"] == "2/2"
assert ss["sch_worker_for"] == WIN11

summ = table_with(at, *mt.SUMMARY_COLS)
assert [(r["指标"], r["调配前（基准）"], r["试算后（候选）"]) for r in summ] == [
    ("按时单数", "0/2", "2/2"), ("总加权延期（分钟）", "240", "0"),
    ("最晚完工", "14:30", "13:30"), ("变动工序数（道）", "—", "2")], summ

jobs = table_with(at, "工单", "要求交期", "调配前完工", "试算后完工", "调配前延期分钟",
                  "试算后延期分钟", "调配前按时状态", "试算后按时状态", "提前分钟")
assert [(r["工单"], r["调配前完工"], r["试算后完工"], str(r["调配前延期分钟"]), str(r["试算后延期分钟"]),
         r["调配前按时状态"], r["试算后按时状态"]) for r in jobs] == [
    ("J1", "13:00", "12:00", "60", "0", "延期", "按时"), ("J2", "14:30", "13:30", "60", "0", "延期", "按时")], jobs
assert "60（提前）" in str(jobs[0]["提前分钟"]) and "60（提前）" in str(jobs[1]["提前分钟"])

chg_rows = table_with(at, "工单", "工序号", "变动项", "设备（前→后）", "人员（前→后）",
                      "开始（前→后）", "结束（前→后）")
assert len(chg_rows) == 2
assert chg_rows[0]["人员（前→后）"] == "W1 → W3"
assert chg_rows[0]["开始（前→后）"] == "12:00 → 11:00" and chg_rows[0]["结束（前→后）"] == "13:00 → 12:00"
assert chg_rows[1]["开始（前→后）"] == "13:00 → 12:00" and chg_rows[1]["结束（前→后）"] == "14:30 → 13:30"

wl = table_with(at, *wt.LOAD_COLS_W)
assert [r["资源"] for r in wl] == ["W1", "W2", "W3"]
assert wl[0]["已占分钟（前→后）"] == "270 → 210" and wl[0]["负荷率（前→后）"] == "75.00% → 58.33%"
assert wl[2]["可用分钟（前→后）"] == "0 → 60" and wl[2]["已占分钟（前→后）"] == "0 → 60"
assert wl[2]["负荷率（前→后）"] == "无可用时段 → 100.00%"
assert wl[2]["到岗与承担（前→后）"] == "未到岗 → 已承担 1 道工序：J1 #20"
ml = table_with(at, *wt.LOAD_COLS_M)
assert ml[0]["设备"] == "M3" and ml[0]["已占分钟（前→后）"] == "150 → 150"
assert ml[0]["负荷率（前→后）"] == "50.00% → 50.00%"

caps = cap_of(at)
assert caps.count("OPTIMAL · 已证明最优") >= 2, caps
assert caps.count("通过（0 个问题）") >= 2, caps
assert "等待" not in md_of(at)
md = md_of(at)
assert "人员调配对比（无支援 → 支援后）" in md
assert "一句话结论：** 与调配前相比：J1 提前 60 分钟、J2 提前 60 分钟。" in md, md
for frag in ["W1 在岗时段：08:00–10:00、12:00–16:00；不在岗时段：10:00–12:00",
             "W3 支援窗口：11:00–12:00（共 60 分钟）",
             "W3 到岗后承担 J1 #20（11:00–12:00，M3）",
             "提前 60 分钟",
             "W1 于 12:00 接续 J2 #20（12:00–13:30，M3）：与 W3 支援结束时刻首尾相接。"]:
    assert frag in md, (frag, md)
assert "冻结工序保持：J1 #10（M1/W1，08:00–10:00）、J2 #10（M2/W2，08:00–11:00）。" in caps
assert not err_of(at) and not warn_of(at)
assert len(tables_of(at)) == 5, [list(t.value.columns) for t in tables_of(at)]
# 匿名：整页文本没有真实姓名
all_text = md + "\n" + caps + "\n" + info_of(at) + "\n" + "\n".join(
    t.value.to_string() for t in tables_of(at))
assert not [n for n in _names if n in all_text], [n for n in _names if n in all_text]
print("C 首次点击：+2 次调用、2/2、0、13:30、两张对照表、负荷与说明、匿名 [PASS]")

# ---------------------------------------------------------------- D. 换 12 窗：清旧结果且不求解
before = calls["n"]
sel_of(at).set_value(WIN12).run()
no_exc(at, "换 12 窗")
assert calls["n"] == before, calls
assert "已更换支援时段：旧试算结果与提示已清除" in info_of(at), info_of(at)
ss = at.session_state
assert ss["sch_worker_cand"] is None and ss["sch_worker_compare"] is None and ss["sch_worker_error"] == ""
assert ss["sch_worker_for"] is None
assert ss["sch_worker_base"] is not None and ss["sch_worker_base"]["state"]["usable"]
assert sel_of(at).value == WIN12
assert not err_of(at) and not warn_of(at)
assert len(tables_of(at)) == 2, [list(t.value.columns) for t in tables_of(at)]
assert not [t for t in tables_of(at) if list(t.value.columns) == mt.SUMMARY_COLS]
base_summ = table_with(at, *wt.SUMMARY_COLS_BASE)
assert [(r["指标"], r["无支援（基准）"]) for r in base_summ] == [
    ("按时单数", "0/2"), ("总加权延期（分钟）", "240"), ("最晚完工", "14:30")], base_summ
assert "尚未生成候选" in info_of(at) and "无支援基准已保留" in info_of(at)
assert "WOULD-NOT" not in md_of(at)

# 点击：只重解候选（+1），12 窗 0 变动、0/2、240
before = calls["n"]
click_at(at, wt.BTN_KEY)
no_exc(at, "试算 12 窗")
assert calls["n"] == before + 1, calls
ss = at.session_state
assert ss["sch_worker_for"] == WIN12 and ss["sch_worker_error"] == ""
assert ss["sch_worker_cand"]["metrics"]["on_time"] == "0/2"
assert ss["sch_worker_cand"]["metrics"]["weighted_tardiness"] == 240
assert ss["sch_worker_cand"]["metrics"]["makespan_hhmm"] == "14:30"
assert ss["sch_worker_compare"]["summary"]["changed_ops"] == 0
summ12 = table_with(at, *mt.SUMMARY_COLS)
assert [(r["指标"], r["调配前（基准）"], r["试算后（候选）"]) for r in summ12] == [
    ("按时单数", "0/2", "0/2"), ("总加权延期（分钟）", "240", "240"),
    ("最晚完工", "14:30", "14:30"), ("变动工序数（道）", "—", "0")], summ12
assert "变动工序 0 道" in info_of(at), info_of(at)
assert not [t for t in tables_of(at) if "变动项" in list(t.value.columns)]
wl12 = table_with(at, *wt.LOAD_COLS_W)
assert wl12[2]["可用分钟（前→后）"] == "0 → 60" and wl12[2]["已占分钟（前→后）"] == "0 → 0"
assert wl12[2]["空闲分钟（前→后）"] == "0 → 60" and wl12[2]["负荷率（前→后）"] == "无可用时段 → 0.00%"
assert wl12[2]["到岗与承担（前→后）"] == "未到岗 → 到岗未分配任务"
assert wl12[0]["已占分钟（前→后）"] == "270 → 270" and wl12[0]["负荷率（前→后）"] == "75.00% → 75.00%"
assert table_with(at, *wt.LOAD_COLS_M)[0]["负荷率（前→后）"] == "50.00% → 50.00%"
md12 = md_of(at)
assert "W3 到岗但未获分配任务：支援窗口 12:00–13:00 与 M3 上的 J1 #20（W1，12:00–13:00）重合" in md12, md12
assert "M4 未开放" in md12
assert "与无支援基准相比，各工序的设备、人员与起止时刻没有变化（变动工序 0 道），交期指标相同。" in md12
assert "提前 60 分钟" not in md12
c_12 = ss["sch_worker_cand"]
op12 = {(r["job"], int(r["seq"])): (r["worker"], r["start_hhmm"], r["end_hhmm"]) for r in c_12["rows"]}
assert op12[("J1", 20)] == ("W1", "12:00", "13:00") and op12[("J2", 20)] == ("W1", "13:00", "14:30"), op12
print("D 12 窗：换时段不求解且清旧候选、+1 重解候选、0/2/240/0 变动、W3 到岗未分配、说明与行一致 [PASS]")

# ---------------------------------------------------------------- E. 换回 11 窗并重算
before = calls["n"]
sel_of(at).set_value(WIN11).run()
assert calls["n"] == before
assert "已更换支援时段" in info_of(at)
before = calls["n"]
click_at(at, wt.BTN_KEY)
no_exc(at, "换回 11 窗")
assert calls["n"] == before + 1, calls
assert table_with(at, *mt.SUMMARY_COLS)[0]["试算后（候选）"] == "2/2"
assert at.session_state["sch_worker_compare"]["summary"]["changed_ops"] == 2
print("E 换回 11 窗：复用基准（+1 次调用）、结果恢复 2/2 [PASS]")

# ---------------------------------------------------------------- F. 切设备场景：一键排产（设备 420），互不干扰；切回人员不重算
before = calls["n"]
radio_of(at, "sch_scene").set_value("备用设备调配").run()
no_exc(at, "切设备场景")
assert calls["n"] == before, calls
assert not any(s.key == wt.SS_WIN for s in at.selectbox)
assert btn_of(at, "sch_run_btn").label == "一键排产"
before = calls["n"]
click_at(at, "sch_run_btn")
no_exc(at, "设备一键排产")
assert calls["n"] == before + 1, calls  # 设备“一键排产”一次点击只调用一次 build_plan
assert "设备甘特图" in md_of(at)
dev_plan = at.session_state["schedule_plan"]
assert dev_plan["metrics"]["weighted_tardiness"] == 420 and dev_plan["metrics"]["makespan_hhmm"] == "15:30"
w_ss = at.session_state
assert w_ss["sch_worker_base"]["label"] == "无支援"
assert w_ss["sch_worker_cand"]["metrics"]["weighted_tardiness"] == 0
assert w_ss["sch_worker_cand"]["metrics"]["on_time"] == "2/2"
assert w_ss["sch_worker_for"] == WIN11 and w_ss["sch_worker_error"] == ""

before = calls["n"]
radio_of(at, "sch_scene").set_value("人员调配").run()
no_exc(at, "切回人员")
assert calls["n"] == before, calls
assert sel_of(at).value == WIN11
assert table_with(at, *mt.SUMMARY_COLS)[0]["调配前（基准）"] == "0/2"
assert table_with(at, *mt.SUMMARY_COLS)[0]["试算后（候选）"] == "2/2"
assert table_with(at, *wt.LOAD_COLS_W)[2]["负荷率（前→后）"] == "无可用时段 → 100.00%"
assert "人员调配对比（无支援 → 支援后）" in md_of(at)
print("F 切设备场景/一键排产 420/切回人员：不重算、时段与结果一致、人员基准 240 未被改写 [PASS]")

# ---------------------------------------------------------------- G. 候选不可用 / 候选异常：保留有效基准并重试
before = calls["n"]
FAIL["mode"] = "unusable"
click_at(at, wt.BTN_KEY)
no_exc(at, "候选不可用")
assert calls["n"] == before + 1, calls
ss = at.session_state
assert "候选方案不可用" in ss["sch_worker_error"] and ss["sch_worker_error"] != ""
assert ss["sch_worker_base"] is not None and ss["sch_worker_base"]["state"]["usable"]
_c_un = ss["sch_worker_cand"]
assert ss["sch_worker_compare"] is None
assert _c_un is None or not _c_un["state"]["usable"]
assert "INFEASIBLE" in cap_of(at)  # 候选状态说明来自 state_texts
assert "候选方案不可用" in err_of(at), err_of(at)
assert "旧对比表已清除" in cap_of(at)
assert len(tables_of(at)) == 2, [list(t.value.columns) for t in tables_of(at)]
assert not [t for t in tables_of(at) if list(t.value.columns) == mt.SUMMARY_COLS]
assert "预警" not in err_of(at)
# 重试：复用基准，只重解候选
before = calls["n"]
click_at(at, wt.BTN_KEY)
no_exc(at, "候选不可用后重试")
assert calls["n"] == before + 1, calls
assert at.session_state["sch_worker_error"] == ""
assert at.session_state["sch_worker_cand"]["metrics"]["on_time"] == "2/2"
assert not err_of(at)
assert len(tables_of(at)) == 5

before = calls["n"]
FAIL["mode"] = "raise"
click_at(at, wt.BTN_KEY)
no_exc(at, "候选异常")
assert calls["n"] == before + 1, calls
ss = at.session_state
assert ss["sch_worker_error"].startswith("试算异常（RuntimeError）"), ss["sch_worker_error"]
assert "人员基准保持不变，旧对比已清除" in ss["sch_worker_error"]
assert ss["sch_worker_base"] is not None and ss["sch_worker_base"]["state"]["usable"]
assert ss["sch_worker_cand"] is None and ss["sch_worker_compare"] is None
assert "试算异常（RuntimeError）" in err_of(at)
assert len(tables_of(at)) == 2
before = calls["n"]
click_at(at, wt.BTN_KEY)
no_exc(at, "候选异常后重试")
assert calls["n"] == before + 1, calls
assert at.session_state["sch_worker_error"] == ""
assert table_with(at, *mt.SUMMARY_COLS)[0]["试算后（候选）"] == "2/2"
assert len(tables_of(at)) == 5
print("G 候选不可用/异常：保留有效基准(+1)、清旧对比、提示原因、重试成功(+1) [PASS]")

# ---------------------------------------------------------------- H. 新会话：基准异常 / 基准不可用，不继续求解候选
at2 = make_at()
no_exc(at2, "新会话2")
_before2 = calls["n"]
radio_of(at2, "sch_scene").set_value("人员调配").run()
no_exc(at2, "新会话2切人员")
assert calls["n"] == _before2  # 新会话首屏与切场景都不求解
before = calls["n"]
FAIL["mode"] = "raise"
click_at(at2, wt.BTN_KEY)
no_exc(at2, "基准异常")
assert calls["n"] == before + 1, calls  # 只尝试基准
ss2 = at2.session_state
assert ss2["sch_worker_error"].startswith("人员调配基准求解异常（RuntimeError）"), ss2["sch_worker_error"]
assert "未保留任何旧结果" in ss2["sch_worker_error"]
assert ss2["sch_worker_base"] is None and ss2["sch_worker_cand"] is None and ss2["sch_worker_compare"] is None
assert "人员调配基准求解异常（RuntimeError）" in err_of(at2)
assert "未继续求解候选" in cap_of(at2)
assert len(tables_of(at2)) == 0
# 重试：基准 + 候选各一次
before = calls["n"]
click_at(at2, wt.BTN_KEY)
no_exc(at2, "基准异常后重试")
assert calls["n"] == before + 2, calls
ss2 = at2.session_state
assert ss2["sch_worker_error"] == ""
assert ss2["sch_worker_base"]["state"]["usable"] and ss2["sch_worker_cand"]["metrics"]["on_time"] == "2/2"
assert table_with(at2, *mt.SUMMARY_COLS)[0]["调配前（基准）"] == "0/2"
assert len(tables_of(at2)) == 5
# 确认设备会话键未被人员案例写入
assert at2.session_state["schedule_plan"] is None if "schedule_plan" in at2.session_state else True

at3 = make_at()
no_exc(at3, "新会话3")
radio_of(at3, "sch_scene").set_value("人员调配").run()
before = calls["n"]
FAIL["mode"] = "unusable"
click_at(at3, wt.BTN_KEY)
no_exc(at3, "基准不可用")
assert calls["n"] == before + 1, calls
ss3 = at3.session_state
assert ss3["sch_worker_error"].startswith("基准方案不可用："), ss3["sch_worker_error"]
assert ss3["sch_worker_cand"] is None and ss3["sch_worker_compare"] is None
assert ss3["sch_worker_base"] is not None and not ss3["sch_worker_base"]["state"]["usable"]
assert "基准方案不可用" in err_of(at3)
assert "未继续求解候选" in cap_of(at3)
assert len(tables_of(at3)) == 0
before = calls["n"]
click_at(at3, wt.BTN_KEY)
no_exc(at3, "基准不可用后重试")
assert calls["n"] == before + 2, calls
ss3 = at3.session_state
assert ss3["sch_worker_base"]["state"]["usable"] and ss3["sch_worker_error"] == ""
assert table_with(at3, *mt.SUMMARY_COLS)[0]["试算后（候选）"] == "2/2"
assert len(tables_of(at3)) == 5
print("H 新会话：基准异常/不可用只尝试基准(+1)、提示原因、不继续候选；重试基准+候选(+2)成功 [PASS]")

# ---------------------------------------------------------------- I. 跨场景隔离：新会话直接进人员案例，首次点击 +2；之后设备 +2 不影响人员
at4 = make_at()
no_exc(at4, "新会话4")
radio_of(at4, "sch_scene").set_value("人员调配").run()
before = calls["n"]
click_at(at4, wt.BTN_KEY)
no_exc(at4, "新会话4首次试算")
assert calls["n"] == before + 2, calls  # 新会话人员案例首次点击：基准 + 候选
w_base_label = at4.session_state["sch_worker_base"]["label"]
w_rows = [dict(r) for r in at4.session_state["sch_worker_cand"]["rows"]]
radio_of(at4, "sch_scene").set_value("备用设备调配").run()
click_at(at4, "sch_run_btn")
no_exc(at4, "新会话4设备一键排产")
d_plan = at4.session_state["schedule_plan"]
assert d_plan["metrics"]["weighted_tardiness"] == 420
assert d_plan["snapshot"]["orders"]["J2"]["due"] == 390  # 设备案例 J2 交期 13:00 前基准（390=14:30）
assert "M3" in d_plan["snapshot"]["availability"]["machines"]
assert at4.session_state["sch_worker_base"]["label"] == w_base_label == "无支援"
assert at4.session_state["sch_worker_cand"]["rows"] == w_rows
assert at4.session_state["sch_worker_cand"]["metrics"]["weighted_tardiness"] == 0
# 设备基准用到的 J1/J2 交期与人员基准不同（240/390 vs 240/330），候选快照未被改写
assert at4.session_state["sch_worker_base"]["snapshot"]["orders"]["J2"]["due"] == 330
radio_of(at4, "sch_scene").set_value("人员调配").run()
no_exc(at4, "新会话4切回人员")
assert table_with(at4, *mt.SUMMARY_COLS)[0]["调配前（基准）"] == "0/2"
assert table_with(at4, *mt.SUMMARY_COLS)[0]["试算后（候选）"] == "2/2"
assert at4.session_state["sch_worker_cand"]["metrics"]["weighted_tardiness"] == 0
print("I 跨场景隔离：新会话直接人员首次点击 +2；设备 420 与人员 240/0 各自保留 [PASS]")

print("ALL PASS (09f-2)")
