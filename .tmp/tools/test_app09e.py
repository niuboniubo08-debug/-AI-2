# -*- coding: utf-8 -*-
"""第 09e 步回归：资源负荷与瓶颈分析（合成案例 · 设备调配前）。

覆盖：负荷表数字与降序、色阶与“无可用时段”、瓶颈线索与等待区间拆分、
       突出工单不影响分析、班次切换只更新分析区、旧班次失效回到首班、
       无解时隐藏分析区与旧提示、恢复后重试、报告 ok=False 只显示 reason。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")

from streamlit.testing.v1 import AppTest

import gantt_chart as gc
import load_panel as lp
import plan_compare as pc
import resource_load as rl
import run_step08a
import schedule_page as sp

# ============================================================ A. 纯函数
snap = run_step08a.base_snapshot()
frozen = run_step08a.frozen_rows(snap)
plan = pc.build_plan(snap, frozen, "设备调配前")
assert plan["state"]["usable"]
report = lp.build_report(plan, frozen)
assert report["ok"] is True
assert lp.shift_options(report) == ["第1班 08:00–16:00", "第2班 次日 08:00–次日 16:00"]

s1, s2 = report["shifts"]
m1 = {b["resource"]: b for b in s1["machines"]}
w1 = {b["resource"]: b for b in s1["workers"]}
assert [b["resource"] for b in s1["machines"]] == ["M3", "M2", "M1", "M4"]
assert [b["resource"] for b in s1["workers"]] == ["W1", "W2"]
assert (m1["M3"]["capacity_min"], m1["M3"]["used_min"], m1["M3"]["free_min"], m1["M3"]["load_pct"]) == (180, 150, 30, "83.33%")
assert (m1["M2"]["capacity_min"], m1["M2"]["used_min"], m1["M2"]["free_min"], m1["M2"]["load_pct"]) == (480, 180, 300, "37.50%")
assert (m1["M1"]["capacity_min"], m1["M1"]["used_min"], m1["M1"]["free_min"], m1["M1"]["load_pct"]) == (480, 120, 360, "25.00%")
assert (m1["M4"]["capacity_min"], m1["M4"]["used_min"], m1["M4"]["load_pct"], m1["M4"]["load_rate"]) == (0, 0, "无可用时段", None)
assert (w1["W1"]["capacity_min"], w1["W1"]["used_min"], w1["W1"]["free_min"], w1["W1"]["load_pct"]) == (480, 270, 210, "56.25%")
assert (w1["W2"]["used_min"], w1["W2"]["load_pct"]) == (180, "37.50%")
assert s1["machine_used_min"] == 450 and s1["worker_used_min"] == 450

df_m, rm = lp.resource_table(s1["machines"])
assert list(df_m.columns) == lp.LOAD_COLS
df_m_rec = df_m.to_dict("records")
assert df_m_rec[0] == {"资源": "M3", "可用分钟": 180, "已占分钟": 150, "空闲分钟": 30, "负荷率": "83.33%",
                       "占用工单与工序号": "J1 #20（13:00–14:00）、J2 #20（14:00–15:30）", "连续空档": "15:30–16:00"}
assert df_m_rec[1]["连续空档"] == "11:00–16:00" and df_m_rec[2]["连续空档"] == "10:00–16:00"
assert df_m_rec[3]["负荷率"] == "无可用时段" and df_m_rec[3]["占用工单与工序号"] == "—" and df_m_rec[3]["连续空档"] == "—"
assert rm == [m1["M3"]["load_rate"], m1["M2"]["load_rate"], m1["M1"]["load_rate"], None]
df_w, rw = lp.resource_table(s1["workers"])
assert df_w.to_dict("records")[0]["连续空档"] == "10:00–13:00、15:30–16:00"
assert df_w.to_dict("records")[1]["连续空档"] == "11:00–16:00"
assert rw == [w1["W1"]["load_rate"], w1["W2"]["load_rate"]]
# 色阶：同口径 0–100%，0 最浅、1 最深，None 灰
assert lp.load_color(None) == "#E0E0E0"
assert lp.load_color(0.0) == "#e8f5e9" and lp.load_color(1.0) == "#ef9a9a"
assert lp.load_color(0.25) != lp.load_color(0.5) != lp.load_color(0.75)

# 排名：并列全列、零可用排除、无占用说明
assert [b["resource"] for b in lp.ranking(s1["machines"])] == ["M3"]
assert [b["resource"] for b in lp.ranking(s1["workers"])] == ["W1"]
assert "最高负荷设备：M3（83.33%；已占 150 / 可用 180 分钟，空闲 30 分钟）" in lp.top_line("设备", s1["machines"])
assert "最高负荷人员：W1（56.25%；已占 270 / 可用 480 分钟，空闲 210 分钟）" in lp.top_line("人员", s1["workers"])
assert "均无可用时段，不作最高负荷排名" in lp.top_line("设备", s2["machines"])
assert not lp.ranking(s2["machines"]) and not lp.ranking(s2["workers"])
assert all(b["load_pct"] == "无可用时段" for b in s2["machines"] + s2["workers"])
assert len(s2["machines"] + s2["workers"]) == 6

# 瓶颈核对（按所选班次全部工单，不随突出工单变化）
df_op = sp.op_table(plan)
per_job = plan["metrics"]["per_job"]
checks = lp.machine_wait_checks(snap, df_op, m1["M3"], s1, per_job)
assert [(c["job"], c["seq"], c["start"], c["end"], c["wait_min"]) for c in checks] == [
    ("J1", 20, 120, 300, 180), ("J2", 20, 180, 360, 180)], checks
c1, c2 = checks
assert (c1["unavail_min"], c1["occupied_min"], c1["idle_min"], c1["tardiness"]) == (180, 0, 0, 120)
assert (c2["unavail_min"], c2["occupied_min"], c2["idle_min"], c2["tardiness"]) == (120, 60, 0, 60)
assert c1["occupied"] == [] and [(o["job"], o["seq"], o["start"], o["end"]) for o in c2["occupied"]] == [("J1", 20, 300, 360)]
for c in checks:
    assert c["unavail_min"] + c["occupied_min"] + c["idle_min"] == c["wait_min"] == 180
lines = lp.wait_check_lines(snap, checks)
assert lines[0] == ("J1 #20 等待 10:00–13:00（班内 180 分钟；J1 预计延期 120 分钟）："
                    "M3 未开放 180 分钟、被工序占用 0 分钟、可用空闲 0 分钟。"), lines[0]
assert lines[1] == ("J2 #20 等待 11:00–14:00（班内 180 分钟；J2 预计延期 60 分钟）："
                    "M3 未开放 120 分钟、被工序占用 60 分钟（13:00–14:00 由 J1 #20 占用）、可用空闲 0 分钟。"), lines[1]
assert not lp.machine_wait_checks(snap, df_op, m1["M3"], s2, per_job)  # 次班无等待结论
# 缺失相邻工序对：跳过不能配对的工单，其余工单照常计算
partial = df_op[~((df_op["工单"] == "J1") & (df_op["工序号"] == 10))]
partial_checks = lp.machine_wait_checks(snap, partial, m1["M3"], s1, per_job)
assert [(c["job"], c["seq"]) for c in partial_checks] == [("J2", 20)], partial_checks
# 并列取全列；全无占用据实说明
tie_blocks = [
    {"resource": "A", "load_rate": 0.5, "load_pct": "50.00%", "capacity_min": 100, "used_min": 50, "free_min": 50},
    {"resource": "B", "load_rate": 0.5, "load_pct": "50.00%", "capacity_min": 200, "used_min": 100, "free_min": 100},
    {"resource": "C", "load_rate": 0.4, "load_pct": "40.00%", "capacity_min": 100, "used_min": 40, "free_min": 60},
]
assert [b["resource"] for b in lp.ranking(tie_blocks)] == ["A", "B"]
assert "最高负荷设备（并列）：A" in lp.top_line("设备", tie_blocks) and "B（50.00%" in lp.top_line("设备", tie_blocks)
zero_used = [dict(b, used_min=0, load_rate=0.0, load_pct="0.00%", free_min=b["capacity_min"]) for b in tie_blocks]
assert lp.ranking(zero_used) == []
assert "无设备加工占用，不作最高负荷排名" in lp.top_line("设备", zero_used)
no_cap = [{"resource": "X", "load_rate": None, "load_pct": "无可用时段", "capacity_min": 0, "used_min": 0, "free_min": 0}]
assert lp.ranking(no_cap) == [] and "均无可用时段，不作最高负荷排名" in lp.top_line("设备", no_cap)
print("A 纯函数：降序负荷/无可用时段/色阶/450/450、M3 83.33% + W1 56.25%、等待 180/180 拆分与延期 120/60  [PASS]")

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


def tables():
    return sched().table


def md_text():
    return "\n".join(m.value for m in sched().markdown)


def wait_md():
    return [m.value for m in sched().markdown if m.value.startswith("- ")]


def chart():
    return [c for c in sched().get("vega_lite_chart") if "layer" in c.proto.spec]


def shift_sel():
    return next(s for s in at.selectbox if s.key == "sch_load_shift")


def gantt_sel():
    return next(s for s in at.selectbox if s.key == "sch_gantt_job")


DEV_EXPECT = [
    {"资源": "M3", "可用分钟": 180, "已占分钟": 150, "空闲分钟": 30, "负荷率": "83.33%",
     "占用工单与工序号": "J1 #20（13:00–14:00）、J2 #20（14:00–15:30）", "连续空档": "15:30–16:00"},
    {"资源": "M2", "可用分钟": 480, "已占分钟": 180, "空闲分钟": 300, "负荷率": "37.50%",
     "占用工单与工序号": "J2 #10（08:00–11:00）", "连续空档": "11:00–16:00"},
    {"资源": "M1", "可用分钟": 480, "已占分钟": 120, "空闲分钟": 360, "负荷率": "25.00%",
     "占用工单与工序号": "J1 #10（08:00–10:00）", "连续空档": "10:00–16:00"},
    {"资源": "M4", "可用分钟": 0, "已占分钟": 0, "空闲分钟": 0, "负荷率": "无可用时段",
     "占用工单与工序号": "—", "连续空档": "—"},
]
PEOPLE_EXPECT = [
    {"资源": "W1", "可用分钟": 480, "已占分钟": 270, "空闲分钟": 210, "负荷率": "56.25%",
     "占用工单与工序号": "J1 #10（08:00–10:00）、J1 #20（13:00–14:00）、J2 #20（14:00–15:30）",
     "连续空档": "10:00–13:00、15:30–16:00"},
    {"资源": "W2", "可用分钟": 480, "已占分钟": 180, "空闲分钟": 300, "负荷率": "37.50%",
     "占用工单与工序号": "J2 #10（08:00–11:00）", "连续空档": "11:00–16:00"},
]

no_exc("首屏")
assert not tables(), "未排产时不应显示负荷表"
assert "资源负荷与瓶颈分析" not in md_text()
assert not chart() and not at.selectbox
assert calls["n"] == 0

next(b for b in at.button if b.key == "sch_run_btn").click().run()
no_exc("一键排产")
assert calls["n"] == 1
assert len(tables()) == 2, len(tables())
assert tables()[0].value.to_dict("records") == DEV_EXPECT, tables()[0].value.to_dict("records")
assert tables()[1].value.to_dict("records") == PEOPLE_EXPECT, tables()[1].value.to_dict("records")
assert len(chart()) == 1 and len(sched().dataframe) == 2, "原有甘特图与两张 dataframe 应保留"
txt = md_text()
for needle in ("资源负荷与瓶颈分析", "设备负荷（按负荷率降序）", "人员负荷（按负荷率降序）", "瓶颈线索",
               "最高负荷设备：M3", "最高负荷人员：W1", lines[0], lines[1]):
    assert needle in txt, needle
cap = "\n".join(c.value for c in sched().caption)
for needle in ("合成案例，仅计已排工序", "含案例时刻前的空档", "人机共同空档", "不直接等同于延期的原因"):
    assert needle in cap, needle
m0 = {m.label: m.value for m in sched().metric}
assert m0["总加权延期"] == "420" and m0["最晚完工"] == "15:30"
t0 = (tables()[0].value.to_dict("records"), tables()[1].value.to_dict("records"))
print("B 一键排产：两张负荷表与基准一致（M3 83.33% / W1 56.25% / M4 无可用）、瓶颈与等待两行、420 不变  [PASS]")

# 突出工单只影响甘特图等待文字；负荷与瓶颈仍覆盖全部工单
gantt_sel().set_value("J2").run()
no_exc("突出 J2")
assert calls["n"] == 1
assert (tables()[0].value.to_dict("records"), tables()[1].value.to_dict("records")) == t0
txt_j2 = md_text()
for needle in ("最高负荷设备：M3", "最高负荷人员：W1", lines[0], lines[1]):
    assert needle in txt_j2, needle
assert wait_md() == ["- J2：等待 11:00–14:00，180 分钟"], wait_md()
print("C 突出 J2：分析区仍含 J1 与 J2（最高 M3/W1 不变），甘特图等待只列 J2  [PASS]")

# 切到次班：只更新分析区，甘特图与指标不变
spec0 = chart()[0].proto.spec
shift_sel().set_value("第2班 次日 08:00–次日 16:00").run()
no_exc("切次班")
assert calls["n"] == 1
assert len(tables()) == 2
for t in tables():
    recs = t.value.to_dict("records")
    assert len(recs) == len(t.value) and all(r["负荷率"] == "无可用时段" for r in recs), recs
    assert all(r["可用分钟"] == 0 and r["已占分钟"] == 0 and r["空闲分钟"] == 0 for r in recs)
txt2 = md_text()
assert "最高负荷设备：" not in txt2 and "最高负荷人员：" not in txt2
assert lines[0] not in txt2 and lines[1] not in txt2
assert "均无可用时段，不作最高负荷排名" in txt2
assert {m.label: m.value for m in sched().metric}["总加权延期"] == "420"
assert chart()[0].proto.spec == spec0, "切换分析班次不应改动甘特图"
assert gantt_sel().value == "J2"
print("D 切次班：6 项资源均无可用时段、首班排名与等待结论消失、甘特图与 420 不变  [PASS]")

# 切回首班：恢复基准表
shift_sel().set_value("第1班 08:00–16:00").run()
no_exc("切回首班")
assert calls["n"] == 1
assert (tables()[0].value.to_dict("records"), tables()[1].value.to_dict("records")) == t0
txt3 = md_text()
for needle in ("最高负荷设备：M3", "最高负荷人员：W1", lines[0], lines[1]):
    assert needle in txt3, needle
print("E 切回首班：负荷表与瓶颈提示恢复、求解次数仍为 1  [PASS]")

# 重新排产后旧班次失效：模拟新方案只有 1 个班次（day=1）→ 回到首班
shift_sel().set_value("第2班 次日 08:00–次日 16:00").run()
no_exc("切次班待重排")
assert shift_sel().value == "第2班 次日 08:00–次日 16:00"
orig_opts = lp.shift_options
lp.shift_options = lambda report: ["第1班 08:00–16:00"]
next(b for b in at.button if b.key == "sch_run_btn").click().run()
no_exc("旧班次失效后重排")
lp.shift_options = orig_opts
assert calls["n"] == 2
assert shift_sel().options == ["第1班 08:00–16:00"] and shift_sel().value == "第1班 08:00–16:00"
assert (tables()[0].value.to_dict("records"), tables()[1].value.to_dict("records")) == t0
print("F 旧班次失效：重新排产后选项只剩首班，选择回到首班并显示首班负荷  [PASS]")

# 无解：旧负荷与瓶颈提示全部隐藏
orig_snap = run_step08a.base_snapshot
orig_frozen_fn = run_step08a.frozen_rows


def snap_no_m3():
    s = orig_snap()
    s["availability"]["machines"].pop("M3", None)
    return s


run_step08a.base_snapshot = snap_no_m3
next(b for b in at.button if b.key == "sch_run_btn").click().run()
no_exc("M3 移除")
assert calls["n"] == 3
assert not tables(), "无解时旧负荷表未隐藏"
assert "资源负荷与瓶颈分析" not in md_text() and not wait_md()
assert not any(s.key == "sch_load_shift" for s in at.selectbox)
assert not chart() and not sched().dataframe and not sched().metric
assert "方案不可用" in "\n".join(e.value for e in sched().error)
print("G 无解：旧负荷表/瓶颈提示/班次选择全部隐藏，页面仅不可用说明  [PASS]")

run_step08a.base_snapshot = orig_snap
next(b for b in at.button if b.key == "sch_run_btn").click().run()
no_exc("恢复后重试")
assert calls["n"] == 4
assert len(tables()) == 2
assert (tables()[0].value.to_dict("records"), tables()[1].value.to_dict("records")) == t0
txt4 = md_text()
for needle in ("资源负荷与瓶颈分析", "最高负荷设备：M3", "最高负荷人员：W1", lines[0], lines[1]):
    assert needle in txt4, needle
assert shift_sel().value == "第1班 08:00–16:00"
assert {m.label: m.value for m in sched().metric}["总加权延期"] == "420"
print("H 恢复后重试：负荷表/瓶颈/等待恢复，班次回首班，420 不变  [PASS]")

# 报告 ok=False：仅显示 reason，保留排程与甘特图
orig_lr = rl.load_report
rl.load_report = lambda *a, **k: {"ok": False, "reason": "单班排程未通过校验（合成测试）", "shifts": []}
next(b for b in at.button if b.key == "sch_run_btn").click().run()
no_exc("报告 ok=False")
assert calls["n"] == 5
assert not tables() and "资源负荷与瓶颈分析" in md_text()
assert "单班排程未通过校验（合成测试）" in "\n".join(w.value for w in sched().warning)
assert len(chart()) == 1 and len(sched().dataframe) == 2 and sched().metric
assert {m.label: m.value for m in sched().metric}["总加权延期"] == "420"
rl.load_report = orig_lr
next(b for b in at.button if b.key == "sch_run_btn").click().run()
no_exc("ok=False 后恢复")
assert calls["n"] == 6 and len(tables()) == 2
print("I 报告不可用：只显示 reason 并保留甘特图/两张表/指标，重试后恢复负荷表  [PASS]")

pc.build_plan = orig_build
print("ALL PASS")
