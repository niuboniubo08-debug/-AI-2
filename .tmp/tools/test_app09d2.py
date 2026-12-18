# -*- coding: utf-8 -*-
"""第 09d-2 步回归：设备甘特图数据 / 规格 / 突出工单 / 等待联动 / 不重求解 / 失败隐藏与恢复。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")

import altair as alt
from streamlit.testing.v1 import AppTest

import gantt_chart as gc
import plan_compare as pc
import run_step08a
import schedule_page as sp
import sched_core as sc

# ============================================================ A. 纯函数
snap = run_step08a.base_snapshot()
frozen = run_step08a.frozen_rows(snap)
plan = pc.build_plan(snap, frozen, "设备调配前")
assert plan["state"]["usable"]
df = sp.op_table(plan)
lo, hi = sc.shift_window(snap, 0)
assert (lo, hi) == (0, 480), (lo, hi)
machines = gc.machine_order(snap)
assert machines == ["M1", "M2", "M3", "M4"], machines

bands = gc.build_bands(snap).to_dict("records")
expect_bands = [
    ("M1", gc.AVAILABLE, 0, 480), ("M2", gc.AVAILABLE, 0, 480),
    ("M3", gc.UNAVAILABLE, 0, 300), ("M3", gc.AVAILABLE, 300, 480),
    ("M4", gc.UNAVAILABLE, 0, 480),
]
assert [(r["设备"], r["时段"], r["开始分钟"], r["结束分钟"]) for r in bands] == expect_bands, bands
assert [(r["开始"], r["结束"]) for r in bands if r["设备"] == "M3"] == [("08:00", "13:00"), ("13:00", "16:00")]

ops_all = gc.prepare_ops(snap, df, gc.ALL_JOBS)
assert len(ops_all) == 4
assert [(r["工单"], r["工序号"], r["设备"], r["开始分钟"], r["结束分钟"]) for r in ops_all.to_dict("records")] == [
    ("J1", 10, "M1", 0, 120), ("J2", 10, "M2", 0, 180),
    ("J1", 20, "M3", 300, 360), ("J2", 20, "M3", 360, 450)]
rec = { (r["工单"], r["工序号"]): r for r in ops_all.to_dict("records") }
assert rec[("J1", 10)]["冻结"] == "冻结" and rec[("J2", 10)]["冻结"] == "冻结"
assert rec[("J1", 20)]["冻结"] == "否" and rec[("J2", 20)]["冻结"] == "否"
assert "🔒" in rec[("J1", 10)]["条内标签"] and "完" in rec[("J1", 10)]["条内标签"]
assert "进" in rec[("J2", 10)]["条内标签"] and "🔒" not in rec[("J1", 20)]["条内标签"]
assert "待" in rec[("J1", 20)]["条内标签"] and "待" in rec[("J2", 20)]["条内标签"]
assert all(r["高亮"] == "是" for r in rec.values())
ops_j2 = gc.prepare_ops(snap, df, "J2").to_dict("records")
assert {(r["工单"], r["高亮"]) for r in ops_j2} == {("J1", "否"), ("J2", "是")}, ops_j2

lines_all = gc.wait_lines(snap, df, gc.ALL_JOBS)
assert lines_all == ["J1：等待 10:00–13:00，180 分钟", "J2：等待 11:00–14:00，180 分钟"], lines_all
assert gc.wait_lines(snap, df, "J2") == ["J2：等待 11:00–14:00，180 分钟"], gc.wait_lines(snap, df, "J2")
assert gc.wait_lines(snap, df, "J1") == ["J1：等待 10:00–13:00，180 分钟"]

chart = gc.build_chart(plan, df, gc.ALL_JOBS)
spec = chart.to_dict()
assert len(spec["layer"]) == 5, len(spec["layer"])
assert spec["layer"][0]["mark"]["type"] == "rect" and spec["layer"][1]["mark"]["type"] == "rect"
assert spec["layer"][2]["mark"]["type"] == "text" and spec["layer"][3]["mark"]["type"] == "rule"
assert spec["layer"][4]["mark"]["type"] == "text"
x0 = spec["layer"][0]["encoding"]["x"]
assert x0["scale"]["domain"] == [0, 480], x0
assert len(x0["axis"]["values"]) == 9 and x0["axis"]["labelExpr"].count("datum.value") == 2
assert spec["layer"][0]["encoding"]["color"]["scale"]["domain"] == [gc.AVAILABLE, gc.UNAVAILABLE]
assert spec["layer"][1]["encoding"]["color"]["scale"]["domain"] == ["J1", "J2"]
cond = spec["layer"][1]["encoding"]["opacity"]["condition"]
assert "高亮" in json.dumps(cond, ensure_ascii=False) and spec["layer"][1]["encoding"]["opacity"]["value"] == 0.25
sw = spec["layer"][1]["encoding"]["strokeWidth"]["condition"]
assert "冻结" in json.dumps(sw, ensure_ascii=False)
tool_fields = [t["field"] for t in spec["layer"][1]["encoding"]["tooltip"]]
for f in ("工单", "工序号", "工种", "设备", "人员", "开始", "结束", "工时分钟", "状态", "冻结"):
    assert f in tool_fields, (f, tool_fields)
rule_vals = spec["layer"][3]["data"].get("values") if isinstance(spec["layer"][3].get("data"), dict) else None
assert rule_vals is None or rule_vals == [{"开始分钟": 150}], rule_vals
ev_text = spec["layer"][4]["mark"]
assert "10:30" in ev_text["text"], ev_text
# 规格对 Vega-Lite v6 schema 校验
try:
    import jsonschema
    schema = json.loads((Path(alt.__file__).parent / "vegalite" / "v6" / "schema" / "vega-lite-schema.json")
                        .read_text(encoding="utf-8"))
    errs = list(jsonschema.Draft7Validator(schema).iter_errors(spec))
    assert not errs, [e.message for e in errs[:3]]
except ImportError:
    pass
print("A 纯函数：4 行设备、未开放/可用时段、4 色块2冻结、状态短标签、等待 180/180、规格 5 层与 schema 校验  [PASS]")

# ============================================================ B. AppTest
orig_build = pc.build_plan
calls = {"n": 0}


def counted_build(*a, **k):
    calls["n"] += 1
    return orig_build(*a, **k)


pc.build_plan = counted_build
at = AppTest.from_file(str(HERE / "app.py"), default_timeout=300)
at.run()


def no_exc(tag):
    assert not at.exception, f"{tag} 异常: {[e.value for e in at.exception]}"


def sched():
    return at.tabs[-1]


def charts():
    """排程结果页内的分层甘特图（资源页的 st.bar_chart 也是 vega_lite_chart 元素，按 layer 区分）。"""
    return [c for c in sched().get("vega_lite_chart") if "layer" in c.proto.spec]


def sel():
    return next(s for s in at.selectbox if s.key == "sch_gantt_job")


def wait_md(tab):
    return [m.value for m in tab.markdown if m.value.startswith("- ")]


no_exc("首屏")
assert not charts() and not at.selectbox, "未排产时不应出现图表与突出工单选择"
assert calls["n"] == 0
next(b for b in at.button if b.key == "sch_run_btn").click().run()
no_exc("一键排产")
assert calls["n"] == 1
assert len(charts()) == 1, len(charts())
assert sel().options == ["全部", "J1", "J2"] and sel().value == "全部", (sel().options, sel().value)
assert wait_md(sched()) == ["- J1：等待 10:00–13:00，180 分钟", "- J2：等待 11:00–14:00，180 分钟"], wait_md(sched())
m0 = {m.label: m.value for m in sched().metric}
assert m0["总加权延期"] == "420" and m0["最晚完工"] == "15:30"
spec0 = charts()[0].proto.spec
ops0 = sched().dataframe[1].value.to_dict("records")
job0 = sched().dataframe[0].value.to_dict("records")
txt = "\n".join(m.value for m in sched().markdown) + "\n" + "\n".join(c.value for c in sched().caption)
for needle in ("设备甘特图", "首班 08:00–16:00", "相邻工序等待", "冻结工序", "悬停"):
    assert needle in txt, needle
print("B 一键排产：1 张甘特图、突出工单选项[全部,J1,J2]、等待两行、指标420/15:30  [PASS]")

# 选择 J2：只改显示，指标/原表/求解次数不变，图规格更新，等待只列 J2
sel().set_value("J2").run()
no_exc("突出 J2")
assert calls["n"] == 1, "选择工单不应触发求解"
assert len(charts()) == 1
assert sel().value == "J2"
assert sched().dataframe[0].value.to_dict("records") == job0
assert sched().dataframe[1].value.to_dict("records") == ops0
assert {m.label: m.value for m in sched().metric} == m0
assert wait_md(sched()) == ["- J2：等待 11:00–14:00，180 分钟"], wait_md(sched())
spec1 = charts()[0].proto.spec
assert spec1 != spec0, "切换工单后图表规格应有变化（数据/透明度）"
d1 = json.loads(spec1)
assert d1["layer"][0]["encoding"]["x"]["scale"]["domain"] == [0, 480]
assert len(d1["layer"]) == 5
ops_j2 = gc.prepare_ops(plan["snapshot"], df, "J2").to_dict("records")
assert {r["高亮"] for r in ops_j2 if r["工单"] == "J1"} == {"否"}
assert {r["高亮"] for r in ops_j2 if r["工单"] == "J2"} == {"是"}
print("C 突出 J2：M1/M3 仍显示 J1 占用但淡化（高亮=否）、等待仅 J2 180 分钟、420 不变、求解次数 1  [PASS]")

# 其他页面操作（读取资源）触发重跑：选择保留、图表与表不变、不重求解
next(b for b in at.button if b.key == "res_load_btn").click().run()
no_exc("读取资源")
assert calls["n"] == 1 and len(charts()) == 1 and sel().value == "J2"
assert sched().dataframe[1].value.to_dict("records") == ops0
assert {m.label: m.value for m in sched().metric} == m0
print("D 跨页操作：选择 J2 保留、图表与两张表一致、求解次数 1  [PASS]")

# 重新排产后旧选项失效：先选 J1，再让新方案只剩 J2 → 旧选择 J1 不在新选项内，应恢复“全部”
sel().set_value("J1").run()
no_exc("选择 J1")
assert sel().value == "J1" and calls["n"] == 1
assert wait_md(sched()) == ["- J1：等待 10:00–13:00，180 分钟"]

orig_snap = run_step08a.base_snapshot
orig_frozen_fn = run_step08a.frozen_rows


def snap_only_j2():
    s = orig_snap()
    s["orders"].pop("J1", None)
    return s


def only_j2_frozen(snap):
    return [r for r in orig_frozen_fn(snap) if r["job"] != "J1"]


run_step08a.base_snapshot = snap_only_j2
run_step08a.frozen_rows = only_j2_frozen
next(b for b in at.button if b.key == "sch_run_btn").click().run()
no_exc("旧选项失效后排产")
assert calls["n"] == 2, calls
assert sel().options == ["全部", "J2"], sel().options
assert sel().value == "全部", sel().value
assert wait_md(sched()) == ["- J2：等待 11:00–13:00，120 分钟"], wait_md(sched())
assert len(charts()) == 1
print("E 旧选项失效：新方案不含 J1 后选项为[全部,J2]、选择恢复“全部”、等待仅 J2（11:00–13:00 120 分钟）  [PASS]")

# 失败恢复：移除 M3 → INFEASIBLE，旧图消失；恢复后重试仅一张本次图表
run_step08a.frozen_rows = orig_frozen_fn


def snap_no_m3():
    s = orig_snap()
    s["availability"]["machines"].pop("M3", None)
    return s


run_step08a.base_snapshot = snap_no_m3
next(b for b in at.button if b.key == "sch_run_btn").click().run()
no_exc("M3 移除")
assert calls["n"] == 3
assert not charts(), "不可行时旧图未隐藏"
assert not any(s.key == "sch_gantt_job" for s in at.selectbox), "不可行时仍显示突出工单"
assert not wait_md(sched()), wait_md(sched())
assert "方案不可用" in "\n".join(e.value for e in sched().error)
assert not sched().dataframe and not sched().metric

run_step08a.base_snapshot = orig_snap
next(b for b in at.button if b.key == "sch_run_btn").click().run()
no_exc("恢复后重试")
assert calls["n"] == 4
assert len(charts()) == 1, len(charts())
assert sel().value == "全部"
assert {m.label: m.value for m in sched().metric}["总加权延期"] == "420"
assert sched().dataframe[1].value.to_dict("records") == ops0
assert wait_md(sched()) == ["- J1：等待 10:00–13:00，180 分钟", "- J2：等待 11:00–14:00，180 分钟"]
print("F 失败恢复：INFEASIBLE 时旧图/选择/等待全隐藏，恢复后重试仅一张本次图表  [PASS]")

pc.build_plan = orig_build
print("ALL PASS")
