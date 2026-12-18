# -*- coding: utf-8 -*-
"""第 09f-3 步回归：调配方案汇总与辅助决策（合成案例 · 方案对比，匿名）。

覆盖：纯函数（两工况快照隔离、run_compare 三次求解、六组基准数字、汇总表逐格、
冻结行一致、候选只改一项日历、推荐与并列规则、空档解释句）、AppTest（场景选项与
默认值、切到方案对比不求解、工况 A 一键对比恰 3 次求解 + 建议/汇总/折叠明细表、
切工况 B 清旧结果不求解、工况 B 一键对比 + 建议、场景往返保留结果、再次点击重算、
单候选异常 / 单候选不可用、两候选全失败保留基准、基准异常 / 不可用停止且不试算
候选、重试恢复）、匿名检查。
"""
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")

from streamlit.testing.v1 import AppTest

import decision_panel as dp
import machine_trial as mt
import plan_compare as pc
import worker_trial as wt

CASE_A, CASE_B = dp.CASE_A, dp.CASE_B
optim_txt = "OPTIMAL · 已证明最优；通过（0 个问题）"

# ---------------------------------------------------------------- 计数与故障注入包装
orig_build = pc.build_plan
calls = {"n": 0}
FAIL = {"label": None, "mode": None, "all_cand": False}


def counted_build(*a, **k):
    calls["n"] += 1
    label = a[2] if len(a) > 2 else k.get("label")
    if FAIL.get("all_cand") and str(label).startswith("仅借"):
        raise RuntimeError("模拟求解异常")
    if FAIL["mode"] and FAIL["label"] == label:
        mode = FAIL["mode"]
        FAIL["mode"] = None
        FAIL["label"] = None
        if mode == "raise":
            raise RuntimeError("模拟求解异常")
        if mode == "unusable":
            return {"label": label, "snapshot": copy.deepcopy(a[0]) if a else {},
                    "result": {}, "state": {"usable": False, "status": "INFEASIBLE",
                                            "status_zh": "无可行解", "optimal_proven": False,
                                            "problems": [], "reason": "合成测试：模拟不可用"},
                    "rows": [], "metrics": None, "load": None, "rows_brief": []}
    return orig_build(*a, **k)


pc.build_plan = counted_build

# ================================================================ A. 纯函数
# A1 快照隔离与技能/日历
sa1 = dp.snapshot_for(CASE_A)
sa2 = dp.snapshot_for(CASE_A)
assert sa1 is not sa2
sa1["availability"]["machines"]["M4"] = [[180, 240]]
assert "M4" not in sa2["availability"]["machines"]
assert "W3" not in sa2["availability"]["workers"]
assert sa2["workers"]["W3"] == ["钻"]
sb = dp.snapshot_for(CASE_B)
assert sb["workers"]["W3"] == ["钻"]
assert "W3" not in sb["availability"]["workers"] and "M4" not in sb["availability"]["machines"]
assert sb["orders"]["J1"]["due"] == 240 and sb["orders"]["J2"]["due"] == 390
assert sa2["orders"]["J1"]["due"] == 240 and sa2["orders"]["J2"]["due"] == 330

# A2 两工况各求解三次
calls["n"] = 0
outA = dp.run_compare(CASE_A)
assert calls["n"] == 3 and not outA["error"], outA["error"]
outB = dp.run_compare(CASE_B)
assert calls["n"] == 6 and not outB["error"], outB["error"]
rowsA = {r["label"]: r for r in outA["rows"]}
rowsB = {r["label"]: r for r in outB["rows"]}
assert list(rowsA) == ["仅借设备", "仅借人员"] and list(rowsB) == ["仅借设备", "仅借人员"]

# A3 六组基准数字
def summ(out):
    df = dp.summary_table(out["base"], out["rows"])
    assert list(df.columns) == dp.SUMMARY_COLS
    return df.set_index("方案")


sa = summ(outA)
assert list(sa.index) == ["原计划", "仅借设备", "仅借人员"]
assert sa.loc["原计划"].tolist() == [optim_txt, "0/2", "240", "14:30", "0", "未开放", "未到岗"]
assert sa.loc["仅借设备"].tolist() == [optim_txt, "0/2", "240", "14:30", "0", "0/60", "未到岗"]
assert sa.loc["仅借人员"].tolist() == [optim_txt, "2/2", "0", "13:30", "2", "未开放", "60/60"]
sb2 = summ(outB)
assert sb2.loc["原计划"].tolist() == [optim_txt, "0/2", "420", "15:30", "0", "未开放", "未到岗"]
assert sb2.loc["仅借设备"].tolist() == [optim_txt, "2/2", "0", "14:30", "2", "60/60", "未到岗"]
assert sb2.loc["仅借人员"].tolist() == [optim_txt, "0/2", "420", "15:30", "0", "未开放", "0/60"]

for out in (outA, outB):
    base = out["base"]
    rows = {r["label"]: r for r in out["rows"]}
    # 原计划与候选的逐单完工
    if out is outA:
        assert (base["metrics"]["per_job"]["J1"]["end_hhmm"], base["metrics"]["per_job"]["J1"]["tardiness"]) == ("13:00", 60)
        assert (base["metrics"]["per_job"]["J2"]["end_hhmm"], base["metrics"]["per_job"]["J2"]["tardiness"]) == ("14:30", 60)
        w = rows["仅借人员"]["plan"]["metrics"]["per_job"]
        assert (w["J1"]["end_hhmm"], w["J1"]["tardiness"]) == ("12:00", 0)
        assert (w["J2"]["end_hhmm"], w["J2"]["tardiness"]) == ("13:30", 0)
        assert rows["仅借设备"]["plan"]["metrics"]["per_job"] == base["metrics"]["per_job"]
    else:
        assert (base["metrics"]["per_job"]["J1"]["end_hhmm"], base["metrics"]["per_job"]["J1"]["tardiness"]) == ("14:00", 120)
        assert (base["metrics"]["per_job"]["J2"]["end_hhmm"], base["metrics"]["per_job"]["J2"]["tardiness"]) == ("15:30", 60)
        d = rows["仅借设备"]["plan"]["metrics"]["per_job"]
        assert (d["J1"]["end_hhmm"], d["J1"]["tardiness"]) == ("12:00", 0)
        assert (d["J2"]["end_hhmm"], d["J2"]["tardiness"]) == ("14:30", 0)
        assert rows["仅借人员"]["plan"]["metrics"] == base["metrics"]

# A4 六组冻结行完全一致
for out in (outA, outB):
    for plan in [out["base"]] + [r["plan"] for r in out["rows"]]:
        fr = {(row["job"], int(row["seq"])): row for row in plan["rows"] if row.get("frozen")}
        assert set(fr) == {("J1", 10), ("J2", 10)}, set(fr)
        j1, j2 = fr[("J1", 10)], fr[("J2", 10)]
        assert (j1["machine"], j1["worker"], int(j1["start"]), int(j1["end"])) == ("M1", "W1", 0, 120)
        assert (j2["machine"], j2["worker"], int(j2["start"]), int(j2["end"])) == ("M2", "W2", 0, 180)
        assert len(plan["rows"]) == 4

# A5 候选相对原计划只改一项日历
def avail_diff(base_plan, cand_plan):
    ba = base_plan["snapshot"]["availability"]
    ca = cand_plan["snapshot"]["availability"]
    diffs = []
    for side in ("machines", "workers"):
        for k in sorted(set(ba[side]) | set(ca[side])):
            if ba[side].get(k) != ca[side].get(k):
                diffs.append((side, k, ba[side].get(k), ca[side].get(k)))
    return diffs


expected_A = {
    "仅借设备": [("machines", "M4", None, [[180, 240]])],
    "仅借人员": [("workers", "W3", None, [[180, 240]])],
}
expected_B = {
    "仅借设备": [("machines", "M4", None, [[180, 240]])],
    "仅借人员": [("workers", "W3", None, [[180, 240]])],
}
for out, exp in ((outA, expected_A), (outB, expected_B)):
    for label, r in ((r["label"], r) for r in out["rows"]):
        assert avail_diff(out["base"], r["plan"]) == exp[label], (label, avail_diff(out["base"], r["plan"]))
assert outA["base"]["snapshot"]["availability"]["machines"].get("M4") is None
assert outB["base"]["snapshot"]["availability"]["workers"].get("W3") is None

# A6 推荐与并列规则
assert [r["label"] for r in dp.best_rows(outA["base"], outA["rows"])] == ["仅借人员"]
assert dp.recommendation_text(outA["base"], dp.best_rows(outA["base"], outA["rows"])) == (
    "推荐：借入钻工 W3（11:00–12:00）：按时工单 0/2 → 2/2，总加权延期 240 → 0 加权分钟，改动 2 道工序。")
assert [r["label"] for r in dp.best_rows(outB["base"], outB["rows"])] == ["仅借设备"]
assert dp.recommendation_text(outB["base"], dp.best_rows(outB["base"], outB["rows"])) == (
    "推荐：借入备用钻床 M4（11:00–12:00）：按时工单 0/2 → 2/2，总加权延期 420 → 0 加权分钟，改动 2 道工序。")

r_dev = copy.deepcopy(rowsA["仅借人员"])
r_dev["label"], r_dev["kind"] = "仅借设备", "device"
r_wrk = copy.deepcopy(rowsA["仅借人员"])
r_wrk["label"], r_wrk["kind"] = "仅借人员", "worker"
tied = dp.best_rows(outA["base"], [r_dev, r_wrk])
assert [r["label"] for r in tied] == ["仅借设备", "仅借人员"]
txt = dp.recommendation_text(outA["base"], tied)
assert txt.startswith("两项调配并列更优，可任选其一："), txt
assert "借入备用钻床 M4（11:00–12:00）" in txt and "借入钻工 W3（11:00–12:00）" in txt

r_eq = {"label": "仅借设备", "kind": "device", "usable": True, "metrics": outA["base"]["metrics"],
        "changed_ops": 0, "state": outA["base"]["state"], "plan": outA["base"], "cmp": None, "reason": ""}
tied = dp.best_rows(outA["base"], [r_eq])
assert [r["kind"] for r in tied] == ["base", "device"]
assert dp.recommendation_text(outA["base"], tied) == (
    "建议保留原计划（仅借设备 与基准并列）：按时工单 0/2（不变），总加权延期 240 加权分钟（不变），"
    "不需要借设备或借人员。")

# A7 空档解释句
gapA = dp.gap_text(rowsA["仅借设备"]["plan"])
assert "没有在岗的合格钻工" in gapA
assert "W1 在 11:00–12:00 不在岗，在岗时段 08:00–10:00、12:00–16:00" in gapA
assert "W3 未到岗" in gapA and "窗口内没有实际加工占用" in gapA, gapA
gapB = dp.gap_text(rowsB["仅借人员"]["plan"])
assert "没有开放的合格钻床" in gapB
assert "M3 首班 13:00–16:00 开放、11:00–12:00 不在开放时段" in gapB
assert "M4 未开放" in gapB and "窗口内没有实际加工占用" in gapB, gapB

# A8 详情表与纯函数表格一致（供 AppTest 对照）
exp_A_jobs = {lbl: mt.jobs_table(rowsA[lbl]["cmp"]).to_dict("records") for lbl in rowsA}
exp_A_chg = mt.changes_table(rowsA["仅借人员"]["cmp"], outA["base"]["snapshot"]).to_dict("records")
assert len(exp_A_chg) == 2
assert [r["人员（前→后）"] for r in exp_A_chg] == ["W1 → W3", "W1 → W1"]
assert [r["开始（前→后）"] for r in exp_A_chg] == ["12:00 → 11:00", "13:00 → 12:00"]
assert [r["结束（前→后）"] for r in exp_A_chg] == ["13:00 → 12:00", "14:30 → 13:30"]

calls["n"] = 0

# ================================================================ B. AppTest
def make_at():
    app = AppTest.from_file(str(HERE / "app.py"), default_timeout=600)
    app.run()
    return app


def no_exc(at, tag):
    assert not at.exception, f"{tag} 异常: {[e.value for e in at.exception]}"


def sched_of(at):
    return at.tabs[-1]


def radio_of(at, key):
    return next(r for r in at.radio if r.key == key)


def btn_of(at, key):
    return next(b for b in at.button if b.key == key)


def click_at(at, key):
    btn_of(at, key).click()
    at.run()


def tables_of(at):
    return sched_of(at).table


def table_recs(at, cols):
    return [t.value.to_dict("records") for t in tables_of(at)
            if list(t.value.columns) == list(cols)]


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


def success_of(at):
    return "\n".join(s.value for s in sched_of(at).success)


def canon(recs):
    out = []
    for r in recs:
        d = {}
        for k, v in r.items():
            if isinstance(v, float) and v != v:
                v = None
            d[str(k)] = v
        out.append(d)
    return sorted(out, key=lambda d: repr(sorted(d.items())))


def tables_canon(at, cols):
    return sorted(repr(canon(recs)) for recs in table_recs(at, cols))


REC_A = "推荐：借入钻工 W3（11:00–12:00）：按时工单 0/2 → 2/2，总加权延期 240 → 0 加权分钟，改动 2 道工序。"
REC_B = "推荐：借入备用钻床 M4（11:00–12:00）：按时工单 0/2 → 2/2，总加权延期 420 → 0 加权分钟，改动 2 道工序。"

# B1 首屏与场景选项
at = make_at()
no_exc(at, "首屏")
r = radio_of(at, "sch_scene")
assert r.value == "备用设备调配" and r.options == ["备用设备调配", "人员调配", "方案对比", "已发布计划", "车间任务"], (r.value, r.options)
assert calls["n"] == 0
assert not any(b.key == "sch_decision_btn" for b in at.button)

r.set_value("方案对比")
at.run()
no_exc(at, "切到方案对比")
assert calls["n"] == 0
assert "合成案例 · 方案对比" in md_of(at)
cr = radio_of(at, "sch_decision_case")
assert cr.options == [CASE_A, CASE_B] and cr.value == CASE_A
cap = cap_of(at)
assert "交期：J1 交期 12:00，J2 交期 13:30" in cap, cap
assert "M3 开放：11:00–16:00" in cap and "W1 在岗：08:00–10:00、12:00–16:00" in cap, cap
assert "支援时段：11:00–12:00（借一台钻床或一名钻工，二者取其一）" in cap, cap
assert "尚未对比" in info_of(at)
assert not tables_of(at) and not success_of(at) and not sched_of(at).expander
assert btn_of(at, "sch_decision_btn").label == "一键对比"

# B2 工况 A 一键对比
before = calls["n"]
click_at(at, "sch_decision_btn")
no_exc(at, "工况A对比")
assert calls["n"] - before == 3, calls["n"] - before
assert success_of(at) == REC_A, success_of(at)
assert not err_of(at) and not warn_of(at)
md = md_of(at)
assert "• 仅借设备为什么没有起效" in md and "没有在岗的合格钻工" in md, md
assert "• 仅借人员：与调配前相比：J1 提前 60 分钟、J2 提前 60 分钟。" in md, md
assert any("变动工序 0 道" in i.value for i in sched_of(at).info)
st = table_recs(at, dp.SUMMARY_COLS)
assert len(st) == 1 and canon(st[0]) == canon(dp.summary_table(outA["base"], outA["rows"]).to_dict("records"))
ex = sched_of(at).expander
assert [e.label for e in ex] == [
    "仅借设备 · 相对原计划的逐单交期、变动工序与首班负荷",
    "仅借人员 · 相对原计划的逐单交期、变动工序与首班负荷"]
jt = table_recs(at, mt.JOB_COLS)
assert len(jt) == 2, len(jt)
assert tables_canon(at, mt.JOB_COLS) == sorted(repr(canon(v)) for v in exp_A_jobs.values())
chg = table_recs(at, mt.CHANGE_COLS)
assert len(chg) == 1 and canon(chg[0]) == canon(exp_A_chg)
assert tables_canon(at, mt.LOAD_COLS) == sorted(
    repr(canon(df.to_dict("records"))) for df in
    (mt.load_table(rowsA["仅借设备"]["cmp"]), mt.load_table(rowsA["仅借人员"]["cmp"])))
assert tables_canon(at, wt.LOAD_COLS_W) == sorted(
    repr(canon(df.to_dict("records"))) for df in
    (wt.worker_load_table(rowsA["仅借设备"]["cmp"]), wt.worker_load_table(rowsA["仅借人员"]["cmp"])))

# B3 切工况 B：清旧结果、不求解、展示 B 工况事实
before = calls["n"]
cr = radio_of(at, "sch_decision_case")
cr.set_value(CASE_B)
at.run()
no_exc(at, "切到工况B")
assert calls["n"] == before
assert not tables_of(at) and not success_of(at) and not sched_of(at).expander
assert "已切换工况：旧建议、旧结果与错误已清除" in info_of(at)
assert "尚未对比" in info_of(at)
cap = cap_of(at)
assert "交期：J1 交期 12:00，J2 交期 14:30" in cap, cap
assert "M3 开放：13:00–16:00" in cap and "W1 在岗：08:00–16:00" in cap, cap

# B4 工况 B 一键对比
before = calls["n"]
click_at(at, "sch_decision_btn")
no_exc(at, "工况B对比")
assert calls["n"] - before == 3
assert success_of(at) == REC_B, success_of(at)
assert not err_of(at) and not warn_of(at)
st = table_recs(at, dp.SUMMARY_COLS)
assert len(st) == 1 and canon(st[0]) == canon(dp.summary_table(outB["base"], outB["rows"]).to_dict("records"))
assert len(sched_of(at).expander) == 2
assert len(table_recs(at, mt.CHANGE_COLS)) == 1
md = md_of(at)
assert "• 仅借设备：与调配前相比：J1 提前 120 分钟、J2 提前 60 分钟。" in md, md
assert "• 仅借人员为什么没有起效" in md and "没有开放的合格钻床" in md, md
assert any("变动工序 0 道" in i.value for i in sched_of(at).info)

# B5 切场景再返回：结果保留、不重求解
for scene in ("人员调配", "方案对比", "备用设备调配", "方案对比"):
    before = calls["n"]
    radio_of(at, "sch_scene").set_value(scene)
    at.run()
    no_exc(at, f"切场景 {scene}")
    assert calls["n"] == before, f"切场景 {scene} 触发了求解"
assert radio_of(at, "sch_decision_case").value == CASE_B
assert success_of(at) == REC_B
assert len(table_recs(at, dp.SUMMARY_COLS)) == 1

# B6 同工况再次点击：重新求解一次（3 次 build_plan）
before = calls["n"]
click_at(at, "sch_decision_btn")
no_exc(at, "工况B重算")
assert calls["n"] - before == 3
assert success_of(at) == REC_B

# B7 单候选异常 / 不可用、两候选全失败、重试恢复（新会话，工况 A）
at2 = make_at()
no_exc(at2, "新会话2")
radio_of(at2, "sch_scene").set_value("方案对比")
at2.run()

# 先得到一份正常结果（旧推荐为“借入钻工 W3”）
before = calls["n"]
click_at(at2, "sch_decision_btn")
no_exc(at2, "先正常对比一次")
assert calls["n"] - before == 3 and success_of(at2) == REC_A

# 仅借人员不可用：旧推荐被清除，换成与基准并列的建议；仅借设备有效结果仍可查
FAIL["label"], FAIL["mode"] = "仅借人员", "unusable"
before = calls["n"]
click_at(at2, "sch_decision_btn")
no_exc(at2, "单候选不可用")
assert calls["n"] - before == 3
succ = success_of(at2)
assert succ.startswith("建议保留原计划（仅借设备 与基准并列）"), succ
assert REC_A not in succ and "不需要借设备或借人员" in succ
assert "仅借人员：合成测试：模拟不可用" in err_of(at2), err_of(at2)
md = md_of(at2)
assert "• 仅借设备为什么没有起效" in md and "没有在岗的合格钻工" in md
assert "比较范围：仅借设备 可用并参与推荐；仅借人员 未参与推荐（原因见上）。" in cap_of(at2), cap_of(at2)
bad_row = [r for r in table_recs(at2, dp.SUMMARY_COLS)[0] if r["方案"] == "仅借人员"][0]
assert bad_row["求解与校验状态"] == "合成测试：模拟不可用", bad_row
assert len(sched_of(at2).expander) == 1 and len(table_recs(at2, mt.JOB_COLS)) == 1

# 重试恢复：旧建议被清除后重新得到正常推荐
before = calls["n"]
click_at(at2, "sch_decision_btn")
no_exc(at2, "单候选失败后重试恢复")
assert calls["n"] - before == 3
assert success_of(at2) == REC_A and not err_of(at2) and len(sched_of(at2).expander) == 2

FAIL["label"], FAIL["mode"] = "仅借设备", "raise"
before = calls["n"]
click_at(at2, "sch_decision_btn")
no_exc(at2, "单候选异常")
assert calls["n"] - before == 3
assert "仅借设备：计算异常（RuntimeError）" in err_of(at2), err_of(at2)
assert success_of(at2) == REC_A, success_of(at2)
assert "比较范围：仅借人员 可用并参与推荐；仅借设备 未参与推荐（原因见上）。" in cap_of(at2), cap_of(at2)
dev_row = [r for r in table_recs(at2, dp.SUMMARY_COLS)[0] if r["方案"] == "仅借设备"][0]
assert dev_row["求解与校验状态"] == "计算异常（RuntimeError）", dev_row
assert all(dev_row[c] == "—" for c in ("按时单数", "总加权延期（加权分钟）", "最晚完工",
                                       "变动工序数", "M4 占用/可用分钟", "W3 占用/可用分钟")), dev_row
assert len(sched_of(at2).expander) == 1 and md_of(at2).count("逐单交期（相对原计划）") == 1

FAIL["label"], FAIL["mode"] = "仅借人员", "unusable"
before = calls["n"]
click_at(at2, "sch_decision_btn")
no_exc(at2, "单候选不可用")
assert calls["n"] - before == 3
succ = success_of(at2)
assert succ.startswith("建议保留原计划（仅借设备 与基准并列）"), succ
assert "不需要借设备或借人员" in succ
assert "仅借人员：合成测试：模拟不可用" in err_of(at2), err_of(at2)
md = md_of(at2)
assert "• 仅借设备为什么没有起效" in md and "没有在岗的合格钻工" in md
assert "比较范围：仅借设备 可用并参与推荐；仅借人员 未参与推荐（原因见上）。" in cap_of(at2), cap_of(at2)
bad_row = [r for r in table_recs(at2, dp.SUMMARY_COLS)[0] if r["方案"] == "仅借人员"][0]
assert bad_row["求解与校验状态"] == "合成测试：模拟不可用", bad_row
assert len(sched_of(at2).expander) == 1

FAIL["all_cand"] = True
before = calls["n"]
click_at(at2, "sch_decision_btn")
no_exc(at2, "两候选全失败")
assert calls["n"] - before == 3
er = err_of(at2)
assert "仅借设备：计算异常（RuntimeError）" in er and "仅借人员：计算异常（RuntimeError）" in er, er
assert "两项调配候选均不可用，保留原计划" in warn_of(at2), warn_of(at2)
assert "比较范围：仅原计划可用；两项调配候选均未成功。" in cap_of(at2), cap_of(at2)
assert not success_of(at2) and not sched_of(at2).expander
base_tbl = table_recs(at2, wt.base_jobs_table(outA["base"]).columns)
assert len(base_tbl) == 1 and [r["工单"] for r in base_tbl[0]] == ["J1", "J2"]
assert [r["预计完工"] for r in base_tbl[0]] == ["13:00", "14:30"]

FAIL["all_cand"] = False
before = calls["n"]
click_at(at2, "sch_decision_btn")
no_exc(at2, "重试恢复")
assert calls["n"] - before == 3
assert success_of(at2) == REC_A and not err_of(at2) and len(sched_of(at2).expander) == 2

# B8 基准异常 / 基准不可用：不试算候选、可重试（新会话）
at3 = make_at()
no_exc(at3, "新会话3")
radio_of(at3, "sch_scene").set_value("方案对比")
at3.run()

FAIL["label"], FAIL["mode"] = "原计划", "raise"
before = calls["n"]
click_at(at3, "sch_decision_btn")
no_exc(at3, "基准异常")
assert calls["n"] - before == 1, calls["n"] - before
er = err_of(at3)
assert "原计划计算异常（RuntimeError）" in er and "未继续试算候选" in er, er
assert not tables_of(at3) and not success_of(at3) and not sched_of(at3).expander
assert "尚未对比" not in info_of(at3)

before = calls["n"]
click_at(at3, "sch_decision_btn")
no_exc(at3, "基准异常后重试")
assert calls["n"] - before == 3
assert success_of(at3) == REC_A and not err_of(at3)

FAIL["label"], FAIL["mode"] = "原计划", "unusable"
before = calls["n"]
click_at(at3, "sch_decision_btn")
no_exc(at3, "基准不可用")
assert calls["n"] - before == 1
assert "原计划不可用：合成测试：模拟不可用" in err_of(at3), err_of(at3)
assert "原计划求解与校验：INFEASIBLE · 无可行解" in cap_of(at3), cap_of(at3)
assert not tables_of(at3) and not success_of(at3) and not sched_of(at3).expander

before = calls["n"]
click_at(at3, "sch_decision_btn")
no_exc(at3, "基准不可用后重试")
assert calls["n"] - before == 3
assert success_of(at3) == REC_A and not err_of(at3) and len(sched_of(at3).expander) == 2

# B9 匿名检查：页面不出现真实生产编号/设备编号/资料名
all_text = "\n".join([md_of(at3), cap_of(at3), info_of(at3), success_of(at3),
                      err_of(at3), warn_of(at3)])
for token in ("YM-SC-", "YM25-", "生产总表", "主要设备清单", "现有人员", "计划表参考", "技术工时"):
    assert token not in all_text, f"页面出现不应展示的标识：{token}"

print("[通过] 09f-3 纯函数与 AppTest 回归全部 PASS")
print("calls(总 build_plan 调用次数) =", calls["n"])
print("ALL PASS (09f-3)")
