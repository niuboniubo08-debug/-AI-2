# -*- coding: utf-8 -*-
"""第 09f-1 步 AppTest 回归：备用设备调配试算（合成案例，匿名）。

覆盖：纯函数基准、首屏不求解、基准与试算调用次数、60/50 分钟窗口对比表、
换窗口清旧结果、突出工单/切班不重算、基准重排清旧候选、候选不可用/异常清旧对比并重试、
基准不可用隐藏试算区、恢复后重试。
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
import run_step08a as s8

# ------------------------------------------------------------ A. 纯函数探针（不计入 AppTest 次数）
snap = s8.base_snapshot()
frozen = s8.frozen_rows(snap)
base_plan = pc.build_plan(snap, frozen, "设备调配前")
assert base_plan["state"]["usable"] and base_plan["metrics"]["on_time"] == "0/2"
cat = mt.window_catalog()
assert [c[0] for c in cat] == ["M4 开放 11:00–12:00", "M4 开放 11:00–11:50"], cat
assert [mt.continuous_minutes(w) for _, w in cat] == [60, 50], cat
assert mt.span_text(snap, cat[0][1]) == "11:00–12:00"
assert mt.span_text(snap, cat[1][1]) == "11:00–11:50"
assert mt.merge_windows([[10, 20], [20, 30], [40, 50]]) == [(10, 30), (40, 50)]
assert mt.continuous_minutes([[10, 20], [20, 30], [40, 50]]) == 20
assert mt.conclusion_text({"jobs": {}}) == "与调配前相比：各工单完工时刻不变，交期没有改善。"
assert mt.conclusion_text({"jobs": {"J1": {"advance_min": -30}}}) == "与调配前相比：J1 推迟 30 分钟。交期没有改善。"
assert mt.conclusion_text({"jobs": {"J1": {"advance_min": 120}, "J2": {"advance_min": -30}}}) == (
    "与调配前相比：J1 提前 120 分钟；J2 推迟 30 分钟。")
win60 = [list(w) for w in cat[0][1]]
win50 = [list(w) for w in cat[1][1]]
s2 = copy.deepcopy(snap)
s2["availability"]["machines"][s8.SPARE] = [list(w) for w in win60]
cand60 = pc.build_plan(s2, frozen, "试算后 · M4 开放 11:00–12:00", change_basis=base_plan["rows"])
assert cand60["state"]["usable"] and cand60["state"]["optimal_proven"]
cmp60 = pc.compare(base_plan, cand60)
assert mt.conclusion_text(cmp60) == "与调配前相比：J1 提前 120 分钟、J2 提前 60 分钟。"
s3 = copy.deepcopy(snap)
s3["availability"]["machines"][s8.SPARE] = [list(w) for w in win50]
cand50 = pc.build_plan(s3, frozen, "试算后 · M4 开放 11:00–11:50", change_basis=base_plan["rows"])
cmp50 = pc.compare(base_plan, cand50)
assert mt.conclusion_text(cmp50) == "与调配前相比：各工单完工时刻不变，交期没有改善。"
assert mt.explanation_lines(base_plan, cand50, cmp50)[0] == (
    "M4 已开放但未获分配：基准中 M4 可加工的未冻结工序最短需 60 分钟，所选窗口最长连续可用 50 分钟，差 10 分钟。")
assert mt.explanation_lines(base_plan, cand60, cmp60)[0] == (
    "M4 本次开放并承担了 1 道工序：J1 #20（11:00–12:00）。")
print("A 纯函数：窗口 60/50 分钟、区间合并、结论句、最短待钻 60 vs 50 差 10 分钟  [PASS]")

# ------------------------------------------------------------ AppTest 计数
orig_build = pc.build_plan
calls = {"n": 0}
FAIL = {"mode": None}


def counted_build(*a, **k):
    calls["n"] += 1
    mode = FAIL["mode"]
    if mode == "raise":
        FAIL["mode"] = None
        raise RuntimeError("模拟候选求解异常")
    if mode == "unusable":
        FAIL["mode"] = None
        return {"label": "试算后 · 模拟", "snapshot": copy.deepcopy(a[0]) if a else {},
                "result": {}, "state": {"usable": False, "status": "INFEASIBLE",
                                        "status_zh": "无可行解", "optimal_proven": False,
                                        "problems": [], "reason": "合成测试：候选不可用"},
                "rows": [], "metrics": None, "load": None, "rows_brief": []}
    return orig_build(*a, **k)


pc.build_plan = counted_build
at = AppTest.from_file(str(HERE / "app.py"), default_timeout=300)
at.run()


def no_exc(tag):
    assert not at.exception, f"{tag} 异常: {[e.value for e in at.exception]}"


def sched():
    return at.tabs[-1]


def tables():
    return sched().table


def table_by(col):
    hits = [t for t in tables() if col in t.value.columns]
    assert len(hits) == 1, (col, [list(t.value.columns) for t in tables()])
    return hits[0].value.to_dict("records")


def btn(key):
    return next(b for b in at.button if b.key == key)


def has_sel(key):
    return any(s.key == key for s in at.selectbox)


def sel(key):
    return next(s for s in at.selectbox if s.key == key)


def md_text():
    return "\n".join(m.value for m in sched().markdown)


def cap_text():
    return "\n".join(c.value for c in sched().caption)


def err_text():
    return "\n".join(e.value for e in sched().error)


def info_text():
    return "\n".join(i.value for i in sched().info)


def warn_text():
    return "\n".join(w.value for w in sched().warning)


def wait_md():
    return [m.value for m in sched().markdown if m.value.startswith("- ")]


SUMMARY_60 = [
    {"指标": "按时单数", "调配前（基准）": "0/2", "试算后（候选）": "2/2"},
    {"指标": "总加权延期（分钟）", "调配前（基准）": "420", "试算后（候选）": "0"},
    {"指标": "最晚完工", "调配前（基准）": "15:30", "试算后（候选）": "14:30"},
    {"指标": "变动工序数（道）", "调配前（基准）": "—", "试算后（候选）": "2"},
]
JOBS_60 = [
    {"工单": "J1", "要求交期": "12:00", "调配前完工": "14:00", "试算后完工": "12:00",
     "调配前延期分钟": "120", "试算后延期分钟": "0", "调配前按时状态": "延期",
     "试算后按时状态": "按时", "提前分钟": "120（提前）"},
    {"工单": "J2", "要求交期": "14:30", "调配前完工": "15:30", "试算后完工": "14:30",
     "调配前延期分钟": "60", "试算后延期分钟": "0", "调配前按时状态": "延期",
     "试算后按时状态": "按时", "提前分钟": "60（提前）"},
]
CHG_60 = [
    {"工单": "J1", "工序号": 20, "变动项": "设备、开始、结束", "设备（前→后）": "M3 → M4",
     "人员（前→后）": "W1 → W1", "开始（前→后）": "13:00 → 11:00", "结束（前→后）": "14:00 → 12:00"},
    {"工单": "J2", "工序号": 20, "变动项": "开始、结束", "设备（前→后）": "M3 → M3",
     "人员（前→后）": "W1 → W1", "开始（前→后）": "14:00 → 13:00", "结束（前→后）": "15:30 → 14:30"},
]
LOAD_60 = [
    {"设备": "M3", "可用分钟（前→后）": "180 → 180", "已占分钟（前→后）": "150 → 90",
     "空闲分钟（前→后）": "30 → 90", "负荷率（前→后）": "83.33% → 50.00%",
     "开放状态（前→后）": "已开放 → 已开放"},
    {"设备": "M4", "可用分钟（前→后）": "0 → 60", "已占分钟（前→后）": "0 → 60",
     "空闲分钟（前→后）": "0 → 0", "负荷率（前→后）": "无可用时段 → 100.00%",
     "开放状态（前→后）": "未开放 → 已开放"},
]
SUMMARY_50 = [
    {"指标": "按时单数", "调配前（基准）": "0/2", "试算后（候选）": "0/2"},
    {"指标": "总加权延期（分钟）", "调配前（基准）": "420", "试算后（候选）": "420"},
    {"指标": "最晚完工", "调配前（基准）": "15:30", "试算后（候选）": "15:30"},
    {"指标": "变动工序数（道）", "调配前（基准）": "—", "试算后（候选）": "0"},
]
JOBS_50 = [
    {"工单": "J1", "要求交期": "12:00", "调配前完工": "14:00", "试算后完工": "14:00",
     "调配前延期分钟": "120", "试算后延期分钟": "120", "调配前按时状态": "延期",
     "试算后按时状态": "延期", "提前分钟": "0（不变）"},
    {"工单": "J2", "要求交期": "14:30", "调配前完工": "15:30", "试算后完工": "15:30",
     "调配前延期分钟": "60", "试算后延期分钟": "60", "调配前按时状态": "延期",
     "试算后按时状态": "延期", "提前分钟": "0（不变）"},
]
LOAD_50 = [
    {"设备": "M3", "可用分钟（前→后）": "180 → 180", "已占分钟（前→后）": "150 → 150",
     "空闲分钟（前→后）": "30 → 30", "负荷率（前→后）": "83.33% → 83.33%",
     "开放状态（前→后）": "已开放 → 已开放"},
    {"设备": "M4", "可用分钟（前→后）": "0 → 50", "已占分钟（前→后）": "0 → 0",
     "空闲分钟（前→后）": "0 → 50", "负荷率（前→后）": "无可用时段 → 0.00%",
     "开放状态（前→后）": "未开放 → 已开放、占用为零"},
]

# ============ A'. 首屏
no_exc("首屏")
assert len(at.tabs) == 3
assert calls["n"] == 0
assert not tables() and not has_sel("sch_trial_window")
assert not any(b.key == "sch_trial_btn" for b in at.button)
assert "备用设备调配试算" not in md_text()
print("A' 首屏：3 个一级标签、未点击不求解、无试算控件  [PASS]")

# ============ B. 一键排产（基准）；试算区出现但未自动试算
btn("sch_run_btn").click().run()
no_exc("一键排产")
assert calls["n"] == 1, calls
m = {x.label: x.value for x in sched().metric}
assert m["总加权延期"] == "420" and m["最晚完工"] == "15:30", m
assert len(tables()) == 2, "未点击试算时只应有两张负荷表"
assert len(sched().dataframe) == 2
assert "合成案例 · 备用设备调配试算" in md_text()
wsel = sel("sch_trial_window")
assert wsel.options == ["M4 开放 11:00–12:00", "M4 开放 11:00–11:50"], wsel.options
assert wsel.value == "M4 开放 11:00–12:00"
assert btn("sch_trial_btn").label == "试算调配"
assert "所选时段：M4 开放 11:00–12:00；M4 可连续开放 11:00–12:00（60 分钟）" in cap_text()
assert "尚未试算" in info_text()
assert "一句话结论" not in md_text() and not any("指标" in list(t.value.columns) for t in tables())
print("B 一键排产：420/15:30、基准两表保留；试算区出现但未自动试算  [PASS]")

# ============ C. 60 分钟窗口试算
btn("sch_trial_btn").click().run()
no_exc("60 分钟窗口试算")
assert calls["n"] == 2, calls
assert len(tables()) == 6, ("应为止表 2 + 对比 4", len(tables()))
assert table_by("指标") == SUMMARY_60, table_by("指标")
assert table_by("提前分钟") == JOBS_60, table_by("提前分钟")
assert table_by("变动项") == CHG_60, table_by("变动项")
assert table_by("开放状态（前→后）") == LOAD_60, table_by("开放状态（前→后）")
txt_cap = cap_text()
assert "试算后（候选）求解状态：OPTIMAL · 已证明最优　｜　独立校验：通过（0 个问题）" in txt_cap, txt_cap
txt = md_text()
for needle in ("一句话结论", "J1 提前 120 分钟、J2 提前 60 分钟",
               "调配对比（调配前 → 试算后）", "M4 本次开放并承担了 1 道工序：J1 #20（11:00–12:00）。"):
    assert needle in txt, (needle, txt)
sum_cols = next(list(t.value.columns) for t in tables() if "指标" in list(t.value.columns))
assert sum_cols == ["指标", "调配前（基准）", "试算后（候选）"], sum_cols
assert {x.label: x.value for x in sched().metric}["总加权延期"] == "420"
assert len([c for c in sched().get("vega_lite_chart") if "layer" in c.proto.spec]) == 1
print("C 60 分钟窗口：J1 12:00/0、J2 14:30/0、2/2、0、变动 2 道、M3 50.00%、M4 100.00%  [PASS]")

# ============ D. 换到 50 分钟窗口：旧试算与提示清除，等待再次点击
sel("sch_trial_window").set_value("M4 开放 11:00–11:50").run()
no_exc("换窗口")
assert calls["n"] == 2, "换窗口不应重算"
assert len(tables()) == 2, ("旧对比应已清除", len(tables()))
assert "一句话结论" not in md_text()
assert not any("指标" in list(t.value.columns) for t in tables())
assert "已更换试算时段" in info_text() and "尚未试算" in info_text(), info_text()
assert "50 分钟" in cap_text()
print("D 换 50 分钟窗口：旧对比清除、提示重新点击、调用次数仍为 2  [PASS]")

# ============ E. 50 分钟窗口试算
btn("sch_trial_btn").click().run()
no_exc("50 分钟窗口试算")
assert calls["n"] == 3, calls
assert len(tables()) == 5, ("基准 2 + 对比 3（变动 0 无表）", len(tables()))
assert table_by("指标") == SUMMARY_50, table_by("指标")
assert table_by("提前分钟") == JOBS_50, table_by("提前分钟")
assert not any("变动项" in list(t.value.columns) for t in tables())
assert table_by("开放状态（前→后）") == LOAD_50, table_by("开放状态（前→后）")
txt = md_text()
for needle in ("各工单完工时刻不变，交期没有改善", "变动工序 0 道",
               "最短需 60 分钟，所选窗口最长连续可用 50 分钟，差 10 分钟"):
    assert needle in txt, (needle, txt)
assert "已开放、占用为零" in str(LOAD_50)
print("E 50 分钟窗口：0/2、420、15:30、变动 0 道、M4 开放却未占用、差 10 分钟  [PASS]")

# ============ F. 突出工单 / 切分析班次：复用试算结果，不重算
sel("sch_gantt_job").set_value("J2").run()
no_exc("突出 J2")
assert calls["n"] == 3
assert table_by("指标") == SUMMARY_50 and table_by("提前分钟") == JOBS_50
assert wait_md() == ["- J2：等待 11:00–14:00，180 分钟"], wait_md()
sel("sch_load_shift").set_value("第2班 次日 08:00–次日 16:00").run()
no_exc("切次班")
assert calls["n"] == 3
assert table_by("开放状态（前→后）") == LOAD_50, "试算负荷对照始终是首班 M3/M4"
assert table_by("指标") == SUMMARY_50
assert {x.label: x.value for x in sched().metric}["总加权延期"] == "420"
assert len([c for c in sched().get("vega_lite_chart") if "layer" in c.proto.spec]) == 1
sel("sch_load_shift").set_value("第1班 08:00–16:00").run()
sel("sch_gantt_job").set_value("全部").run()
no_exc("切回首班与全部")
assert calls["n"] == 3
assert table_by("指标") == SUMMARY_50
print("F 突出 J2 / 切次班 / 切回：试算表不变、420 不变、调用仍为 3  [PASS]")

# ============ G. 基准重新排产：清掉旧试算，不自动试算
btn("sch_run_btn").click().run()
no_exc("基准重新排产")
assert calls["n"] == 4, calls
assert len(tables()) == 2, ("重排后旧试算应清空", len(tables()))
assert "尚未试算" in info_text()
assert "一句话结论" not in md_text()
assert sel("sch_trial_window").value == "M4 开放 11:00–11:50"  # 控件值保留
sel("sch_trial_window").set_value("M4 开放 11:00–12:00").run()
no_exc("换回 60 分钟窗口")
assert calls["n"] == 4
print("G 基准重新排产：旧候选清空、420 保持；换回 60 分钟不重算  [PASS]")

# ============ H. 60 分钟窗口重试成功 → 候选不可用清旧对比 → 重试恢复 → 候选异常清旧对比 → 重试恢复
btn("sch_trial_btn").click().run()
no_exc("60 分钟重试")
assert calls["n"] == 5
assert table_by("指标") == SUMMARY_60
FAIL["mode"] = "unusable"
btn("sch_trial_btn").click().run()
no_exc("候选不可用")
assert calls["n"] == 6
assert len(tables()) == 2, ("候选不可用应清旧对比表", len(tables()))
assert "候选方案不可用：合成测试：候选不可用" in err_text(), err_text()
assert "INFEASIBLE · 无可行解" in cap_text(), cap_text()
assert "旧对比表已清除" in cap_text()
assert "一句话结论" not in md_text()
assert {x.label: x.value for x in sched().metric}["总加权延期"] == "420", "基准保持可查看"
btn("sch_trial_btn").click().run()
no_exc("候选不可用后重试")
assert calls["n"] == 7
assert table_by("指标") == SUMMARY_60 and table_by("提前分钟") == JOBS_60
FAIL["mode"] = "raise"
btn("sch_trial_btn").click().run()
no_exc("候选异常")
assert calls["n"] == 8
assert len(tables()) == 2
assert "试算异常（RuntimeError）" in err_text(), err_text()
assert "一句话结论" not in md_text()
assert {x.label: x.value for x in sched().metric}["总加权延期"] == "420"
btn("sch_trial_btn").click().run()
no_exc("候选异常后重试")
assert calls["n"] == 9
assert table_by("指标") == SUMMARY_60 and table_by("提前分钟") == JOBS_60
assert table_by("开放状态（前→后）") == LOAD_60
print("H 不可用 / 异常：旧对比清除、原因显示、基准保留、重试恢复  [PASS]")

# ============ I. 基准不可用：试算区连同旧图旧表隐藏；恢复重试后无旧试算
orig_snap = s8.base_snapshot


def snap_no_m3():
    s = orig_snap()
    s["availability"]["machines"].pop("M3", None)
    return s


s8.base_snapshot = snap_no_m3
btn("sch_run_btn").click().run()
no_exc("基准不可用")
assert calls["n"] == 10
assert not tables() and not sched().metric
assert "备用设备调配试算" not in md_text()
assert not has_sel("sch_trial_window") and not any(b.key == "sch_trial_btn" for b in at.button)
assert "方案不可用" in err_text()
s8.base_snapshot = orig_snap
btn("sch_run_btn").click().run()
no_exc("基准恢复重试")
assert calls["n"] == 11
assert len(tables()) == 2
assert "合成案例 · 备用设备调配试算" in md_text()
assert "尚未试算" in info_text() and "一句话结论" not in md_text()
assert {x.label: x.value for x in sched().metric}["总加权延期"] == "420"
assert table_by  # noqa
print("I 基准不可用：试算区隐藏、旧图旧表清空；恢复重试后试算区回来且需再次点击  [PASS]")

# ============ J. 最后再试一次（确保恢复路径可用）
btn("sch_trial_btn").click().run()
no_exc("恢复后试算")
assert calls["n"] == 12
assert len(tables()) == 6
assert table_by("指标") == SUMMARY_60 and table_by("提前分钟") == JOBS_60
print("J 恢复后试算：与基准对比表一致  [PASS]")

pc.build_plan = orig_build
s8.base_snapshot = orig_snap
print("ALL PASS")
