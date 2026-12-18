# -*- coding: utf-8 -*-
"""第 09d-1 步 AppTest 回归：一键排产 / 对照值 / 会话保留 / 失败恢复（内存构造，不改文件）。"""
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")

from streamlit.testing.v1 import AppTest

import plan_compare as pc
import run_step08a
import schedule_page as sp

DELAY = 0.4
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


def mdict(tab):
    return {m.label: m.value for m in tab.metric}


def btn(key):
    return next(b for b in at.button if b.key == key)


def texts(tab):
    return "\n".join([m.value for m in tab.markdown] + [c.value for c in tab.caption]
                     + [i.value for i in tab.info] + [w.value for w in tab.warning]
                     + [e.value for e in tab.error])


# ============ A. 首屏
no_exc("首屏")
assert len(at.tabs) == 3, len(at.tabs)
assert at.tabs[0].info and "尚未载入数据" in at.tabs[0].info[0].value
tab_labels = [t for t in at.tabs]
sch0 = sched()
assert btn("sch_run_btn").label == "一键排产"
assert not sch0.metric and not sch0.dataframe
txt = texts(sch0)
for needle in ("合成案例 · 设备调配前", "10:30", "13:00", "M4 尚未开放", "工艺路线", "工时", "资源授权", "可用时段"):
    assert needle in txt, needle
assert calls["n"] == 0, "进入页面不应求解"
print("A 首屏：3 个一级标签、默认在制、排程页标明合成案例与缺口、未点击不求解  [PASS]")

# ============ B. 一键排产
btn("sch_run_btn").click().run()
no_exc("一键排产")
assert calls["n"] == 1, calls
sch = sched()
m = mdict(sch)
print("  metrics:", m)
assert "OPTIMAL" in m["求解状态"] and "已证明最优" in m["求解状态"], m["求解状态"]
assert m["独立校验"] == "通过（0 个问题）", m["独立校验"]
assert m["按时工单数"] == "0/2" and m["总加权延期"] == "420" and m["最晚完工"] == "15:30"
assert btn("sch_run_btn").label == "重新排产"
assert len(sch.dataframe) == 2
job = sch.dataframe[0].value
op = sch.dataframe[1].value
jobs = job.to_dict("records")
assert jobs == [
    {"工单": "J1", "权重": 3, "要求交期": "12:00", "预计完工": "14:00", "延期分钟": 120, "按时状态": "延期"},
    {"工单": "J2", "权重": 1, "要求交期": "14:30", "预计完工": "15:30", "延期分钟": 60, "按时状态": "延期"},
], jobs
ops = op.to_dict("records")
for r in ops:
    for k in ("权重",):
        r.pop(k, None)
assert ops == [
    {"工单": "J1", "工序号": 10, "工种": "铣", "设备": "M1", "人员": "W1", "开始": "08:00", "结束": "10:00",
     "工时分钟": 120, "开始分钟": 0, "结束分钟": 120, "状态": "已完成", "冻结": "冻结"},
    {"工单": "J2", "工序号": 10, "工种": "铣", "设备": "M2", "人员": "W2", "开始": "08:00", "结束": "11:00",
     "工时分钟": 180, "开始分钟": 0, "结束分钟": 180, "状态": "进行中", "冻结": "冻结"},
    {"工单": "J1", "工序号": 20, "工种": "钻", "设备": "M3", "人员": "W1", "开始": "13:00", "结束": "14:00",
     "工时分钟": 60, "开始分钟": 300, "结束分钟": 360, "状态": "待开工", "冻结": ""},
    {"工单": "J2", "工序号": 20, "工种": "钻", "设备": "M3", "人员": "W1", "开始": "14:00", "结束": "15:30",
     "工时分钟": 90, "开始分钟": 360, "结束分钟": 450, "状态": "待开工", "冻结": ""},
], ops
assert any("总加权延期 = Σ" in c.value for c in sch.caption), [c.value for c in sch.caption]
assert any(w.value.startswith("延期工单：") for w in sch.warning), [w.value for w in sch.warning]
plan_obj = at.session_state["schedule_plan"]
assert plan_obj["state"]["usable"] and len(plan_obj["rows"]) == 4
assert len(at.session_state["schedule_frozen"]) == 2
print("B 一键排产：2 单 4 工序 2 冻结、OPTIMAL 已证明最优、校验 0 问题、0/2 按时、420、15:30、表格逐格一致  [PASS]")

# ============ C. 会话保留 + 资源/在制操作不触发求解
btn("btn_sample").click().run()
no_exc("载入样表")
btn("res_load_btn").click().run()
no_exc("读取资源")
assert calls["n"] == 1, "载入样表/读取资源不应求解"
assert mdict(sched())["总加权延期"] == "420"
# 切页后仍在；重新排产
btn("sch_run_btn").click().run()
no_exc("重新排产")
assert calls["n"] == 2, calls
assert at.session_state["schedule_plan"] is not plan_obj
assert len(sched().dataframe[1].value) == 4

# 在制 405、设备 34 台、人员 32 人
t0 = at.tabs[0]
m0 = {x.label: x.value for x in t0.metric[:4]}
assert m0 == {"待跟产": "405 条", "计划晚于要求": "175 条", "日期不可比": "218 条", "另待复核": "35 条"}, m0
res_tab = at.tabs[-2]
mres = {x.label: x.value for x in res_tab.metric}
assert mres.get("数量合计") == "34 台" and mres.get("设备记录数") == "30 条", mres
assert mres.get("当前人数") == "32 人", mres

# 筛选资源（车铣车间 / 精工车间 / 高级），排程结果不动也不重求解
next(s for s in at.selectbox if s.key == "res_f_eq_workshop").set_value("车铣车间").run()
no_exc("资源设备筛选")
next(s for s in at.selectbox if s.key == "res_f_pe_dept").set_value("精工车间").run()
no_exc("资源人员筛选")
next(s for s in at.selectbox if s.key == "res_f_pe_grade").set_value("高级").run()
no_exc("资源等级筛选")
assert calls["n"] == 2, f"筛选触发了求解: {calls}"
sch = sched()
assert len(sch.dataframe) == 2 and len(sch.dataframe[1].value) == 4
assert mdict(sch)["总加权延期"] == "420"
assert at.session_state["schedule_plan"] is not None
print("C 会话保留：样表 405、资源 34 台/32 人、资源筛选后仍 4 工序 420，切页与筛选求解次数保持 2  [PASS]")

# ============ D. 失败恢复：内存中去掉 availability.machines 的 M3，M4 仍不登记
orig_snap = run_step08a.base_snapshot


def snap_no_m3():
    s = orig_snap()
    s["availability"]["machines"].pop("M3", None)
    assert "M4" not in s["availability"]["machines"]
    return s


run_step08a.base_snapshot = snap_no_m3
btn("sch_run_btn").click().run()
no_exc("M3 移除后排产")
assert calls["n"] == 3, calls
sch = sched()
assert not sch.dataframe, "不可用时旧结果表未隐藏"
assert not sch.metric, "不可用时旧指标未隐藏"
txt = texts(sch)
assert "方案不可用" in txt and "INFEASIBLE" in txt, txt[:400]
assert "有可行解" not in txt and "已证明最优" not in txt
stored = at.session_state["schedule_plan"]
assert stored["state"]["usable"] is False and stored["state"]["status"] == "INFEASIBLE"
assert stored["metrics"] is None and stored["rows"] == []
print("D1 M3 移除 → INFEASIBLE：旧指标与结果表隐藏，显示状态与原因，重试可用  [PASS]")

# 恢复快照后重试成功
run_step08a.base_snapshot = orig_snap
btn("sch_run_btn").click().run()
no_exc("恢复后排产")
assert calls["n"] == 4, calls
sch = sched()
m = mdict(sch)
assert m["按时工单数"] == "0/2" and m["总加权延期"] == "420" and m["最晚完工"] == "15:30", m
assert len(sch.dataframe[1].value) == 4
assert "已证明最优" in m["求解状态"]
print("D2 恢复原快照 → 重试成功：420、15:30、4 道工序、已证明最优  [PASS]")

# ============ E. 异常提示与重试（可选加固）
def boom():
    raise RuntimeError("synthetic failure")


run_step08a.base_snapshot = boom
btn("sch_run_btn").click().run()
no_exc("异常场景")
sch = sched()
assert not sch.dataframe and not sch.metric
assert any("排产计算异常" in e.value for e in sch.error), [e.value for e in sch.error]
assert at.session_state["schedule_plan"] is None and at.session_state["schedule_frozen"] is None
run_step08a.base_snapshot = orig_snap
btn("sch_run_btn").click().run()
no_exc("异常后重试")
assert mdict(sched())["总加权延期"] == "420" and len(sched().dataframe[1].value) == 4
pc.build_plan = orig_build
print("E 异常场景 → 提示并清空结果，重试恢复  [PASS]")

print("ALL PASS")
