# -*- coding: utf-8 -*-
"""第 10c-2 步回归：计划与实际工时偏差分析。

A. 纯函数（真实报工接口 + 固定时刻）：发布后尚无报工、故障暂停/恢复、其他暂停/恢复、
   完工、负偏差、跨日零偏差、计划 0/缺失、时间倒序、暂停超过经过、版本隔离、筛选。
B. AppTest：进度监控内“工时偏差分析”表、完工偏差、筛选共用、视图往返、新版隔离、
   暂停中（按页面统计截至时间推算）、零写库零求解。
"""

import hashlib
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

from streamlit.testing.v1 import AppTest

import decision_panel as dp
import plan_compare as pc
import plan_history as hp
import plan_store as ps
import schedule_page as sp
import workshop_monitor as wm
import workshop_store as wst
import workshop_tasks as ws

OUT = ROOT / ".tmp" / "tools" / "out10c2"
OUT.mkdir(parents=True, exist_ok=True)

CALLS = {"n": 0}
_REAL_BUILD = pc.build_plan


def counted_build(*args, **kwargs):
    CALLS["n"] += 1
    return _REAL_BUILD(*args, **kwargs)


pc.build_plan = counted_build


def step(tag):
    print("[通过]", tag, flush=True)


def fresh_db(name):
    p = OUT / name
    if p.exists():
        p.unlink()
    return p


def publish(case, kind, run_id, reason, now, db):
    out = dp.run_compare(case)
    row = dp.base_row(out["base"]) if kind == "base" else next(
        r for r in out["rows"] if r["kind"] == kind and r["usable"])
    return ps.publish_version(
        case_code="A" if case == dp.CASE_A else "B", case_label=case,
        run_id=run_id, row=row, base=out["base"], reason=reason,
        db_path=db, now=now,
    )


def seed_three(db):
    v1 = publish(dp.CASE_A, "worker", "run-a1", "r1", "2026-12-17T10:00:00+08:00", db)
    v2 = publish(dp.CASE_B, "device", "run-b1", "r2", "2026-12-17T10:01:00+08:00", db)
    v3 = publish(dp.CASE_A, "base", "run-a2", "r3", "2026-12-17T10:02:00+08:00", db)
    assert (v1["version"], v2["version"], v3["version"]) == ("V000001", "V000002", "V000003")
    return v3


def raw_df(db, vid=3):
    ok, info, err = hp.load_and_verify(vid, db)
    assert ok, err
    plan = info["plan"]
    df, probs = ws.build_tasks(plan, vid, ops=sp.op_table(plan))
    assert not probs, probs
    return df


def frame(db, vid, now, raw=None):
    base = raw if raw is not None else raw_df(db, vid)
    return ws.attach_report_state(
        base, wst.starts_for_version(vid, db), wst.completions_for_version(vid, db),
        wst.pauses_for_version(vid, db), now,
    )


def T(hm):
    return f"2026-12-17T{hm}:00+08:00"


def blank(v):
    if v is None:
        return True
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def num(v):
    return float(v)


def close(a, b, tol=1e-6):
    assert abs(num(a) - num(b)) <= tol, (a, b)


def wrow(out, job, seq):
    sub = out[(out["工单"] == job) & (out["工序号"] == seq)]
    assert len(sub) == 1, (job, seq, len(sub))
    return sub.iloc[0]


# ================================================================ A 纯函数（真实时间线）
print("[A] 纯函数（真实报工接口 + 固定时刻）", flush=True)
A_DB = fresh_db("a_plans.sqlite3")
seed_three(A_DB)
ps.DB_PATH = A_DB
CALLS["n"] = 0
T0 = "2026-12-17T11:00:00+08:00"
wst.signoff_version(3, A_DB, now=T("11:50"))


def wt_of(now, job=wm.FILTER_ALL, status=wm.FILTER_ALL):
    df = frame(A_DB, 3, now)
    return wm.worktime_analysis(df, wst.pauses_for_version(3, A_DB), now, job, status)


# A0 发布后尚无报工
out0 = wt_of(T0)
assert list(out0.columns) == wm.WORKTIME_COLS and len(out0) == 4
assert set(out0["报工状态"]) == {"未报工"}
r0 = wrow(out0, "J1", 20)
assert num(r0["计划工时（分钟）"]) == 60 and blank(r0["实际经过时间（分钟）"])
for c in ("实际经过时间（分钟）", "累计暂停时间（分钟）", "其中设备故障时间（分钟）", "净加工时间（分钟）",
          "净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
    assert blank(r0[c]), (c, r0[c])
assert r0["提示"] == "" or blank(r0["提示"])
f0 = wm.format_worktime(out0)
fr0 = wrow(f0, "J1", 20)
assert fr0["计划工时（分钟）"] == "60" and fr0["实际经过时间（分钟）"] == "" and fr0["净加工工时偏差（分钟）"] == ""
# 其他未报工行同样只有计划工时与身份状态
for job, seq in (("J1", 10), ("J2", 10), ("J2", 20)):
    rr = wrow(out0, job, seq)
    assert rr["报工状态"] == "未报工" and blank(rr["实际经过时间（分钟）"]) and blank(rr["净加工时间（分钟）"])
step("A0 发布后尚无报工：四行只有计划工时与身份状态，实际时间与偏差留空")

# A1 12:00 开工 → 12:10 设备故障暂停 → 12:15 / 12:18 查看
wst.start_task(3, "J1", 20, db_path=A_DB, now=T("12:00"))
wst.pause_task(3, "J1", 20, wst.FAULT_REASON, done_qty=1, expected_pause_id=None,
               db_path=A_DB, now=T("12:10"))
o15 = wt_of(T("12:15"))
r15 = wrow(o15, "J1", 20)
assert r15["报工状态"] == "已暂停"
assert (num(r15["实际经过时间（分钟）"]), num(r15["累计暂停时间（分钟）"]),
        num(r15["其中设备故障时间（分钟）"]), num(r15["净加工时间（分钟）"])) == (15, 5, 5, 10)
for c in ("净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
    assert blank(r15[c]), (c, r15[c])
assert r15["提示"] == "" or blank(r15["提示"])

o18 = wt_of(T("12:18"))
r18 = wrow(o18, "J1", 20)
assert (num(r18["实际经过时间（分钟）"]), num(r18["累计暂停时间（分钟）"]),
        num(r18["其中设备故障时间（分钟）"]), num(r18["净加工时间（分钟）"])) == (18, 8, 8, 10)
step("A1 12:15 经过15/暂停5/故障5/净加工10；12:18 经过18/暂停8/净加工仍10，偏差留空")

# 12:20 恢复（本次故障共 10 分钟）
p1 = wst.pauses_for_version(3, A_DB)[-1]["pause_id"]
wst.resume_task(3, "J1", 20, p1, fault_checked=True, db_path=A_DB, now=T("12:20"))
o20 = wt_of(T("12:20"))
r20 = wrow(o20, "J1", 20)
assert r20["报工状态"] == "加工中"
assert (num(r20["实际经过时间（分钟）"]), num(r20["累计暂停时间（分钟）"]),
        num(r20["其中设备故障时间（分钟）"]), num(r20["净加工时间（分钟）"])) == (20, 10, 10, 10)
for c in ("净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
    assert blank(r20[c]), (c, r20[c])
step("A2 12:20 恢复：本次故障累计 10 分钟，净加工仍 10，最终偏差留空")

# A3 12:30 其他暂停 → 12:32 查看 → 12:35 恢复
wst.pause_task(3, "J1", 20, wst.OTHER_REASON, done_qty=2, expected_pause_id=p1,
               db_path=A_DB, now=T("12:30"))
o32 = wt_of(T("12:32"))
r32 = wrow(o32, "J1", 20)
assert r32["报工状态"] == "已暂停"
assert (num(r32["实际经过时间（分钟）"]), num(r32["累计暂停时间（分钟）"]),
        num(r32["其中设备故障时间（分钟）"]), num(r32["净加工时间（分钟）"])) == (32, 12, 10, 20)
for c in ("净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
    assert blank(r32[c]), (c, r32[c])
p2 = wst.pauses_for_version(3, A_DB)[-1]["pause_id"]
wst.resume_task(3, "J1", 20, p2, db_path=A_DB, now=T("12:35"))
o35 = wt_of(T("12:35"))
r35 = wrow(o35, "J1", 20)
assert r35["报工状态"] == "加工中"
assert (num(r35["实际经过时间（分钟）"]), num(r35["累计暂停时间（分钟）"]),
        num(r35["其中设备故障时间（分钟）"]), num(r35["净加工时间（分钟）"])) == (35, 15, 10, 20)
assert blank(r35["净加工工时偏差（分钟）"])
step("A3 12:32 经过32/暂停12/故障10/净加工20；12:35 恢复后累计暂停 15")

# A4 13:30 完工（3/2/1）→ 之后任意时刻刷新数值固定
wst.complete_task(3, "J1", 20, 3, 2, 1, db_path=A_DB, now=T("13:30"))
comp = wst.completions_for_version(3, A_DB)[("J1", 20)]
assert (comp["total"], comp["qualified"], comp["unqualified"]) == (3, 2, 1)
o45 = wt_of(T("13:45"))
o05 = wt_of(T("14:05"))
r45 = wrow(o45, "J1", 20)
r05 = wrow(o05, "J1", 20)
assert r45["报工状态"] == "已完工" and r05["报工状态"] == "已完工"
assert (num(r45["实际经过时间（分钟）"]), num(r45["累计暂停时间（分钟）"]),
        num(r45["其中设备故障时间（分钟）"]), num(r45["净加工时间（分钟）"])) == (90, 15, 10, 75)
close(r45["净加工工时偏差（分钟）"], 15)
close(r45["净加工偏差率（%）"], 25)
close(r45["总耗时偏差（分钟）"], 30)
assert r45["提示"] == "" or blank(r45["提示"])
# 完工后数值固定（刷新时刻变化不影响）
for c in ("实际经过时间（分钟）", "累计暂停时间（分钟）", "其中设备故障时间（分钟）", "净加工时间（分钟）",
          "净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
    close(r45[c], r05[c])
# 交叉验证：总耗时偏差 = 净加工工时偏差 + 累计暂停时间
close(r45["总耗时偏差（分钟）"], num(r45["净加工工时偏差（分钟）"]) + num(r45["累计暂停时间（分钟）"]))
# 展示格式：带正负号与百分比
f45 = wm.format_worktime(o45)
fr45 = wrow(f45, "J1", 20)
assert fr45["净加工工时偏差（分钟）"] == "+15", fr45
assert fr45["净加工偏差率（%）"] == "+25%", fr45
assert fr45["总耗时偏差（分钟）"] == "+30", fr45
assert fr45["实际经过时间（分钟）"] == "90" and fr45["其中设备故障时间（分钟）"] == "10"
# 其他未报工行仍保留计划工时、实绩空白
r110 = wrow(o45, "J1", 10)
assert r110["报工状态"] == "未报工" and not blank(r110["计划工时（分钟）"]) and blank(r110["实际经过时间（分钟）"])
step("A4 13:30 完工：经过90/暂停15/故障10/净加工75/偏差+15/+25%/总耗时+30，完工后固定")

# A5 筛选（工单 + 报工状态，与明细同口径）
o_f1 = wt_of(T("14:05"), job="J1", status="已完工")
assert len(o_f1) == 1 and o_f1.iloc[0]["工单"] == "J1" and int(o_f1.iloc[0]["工序号"]) == 20
o_f2 = wt_of(T("14:05"), job="J2", status="已完工")
assert len(o_f2) == 0 and list(o_f2.columns) == wm.WORKTIME_COLS
o_f3 = wt_of(T("14:05"), status="未报工")
assert len(o_f3) == 3 and set(zip(o_f3["工单"], o_f3["工序号"])) == {("J1", 10), ("J2", 10), ("J2", 20)}
o_f4 = wt_of(T("14:05"), job="ZZ")
assert len(o_f4) == 0 and list(o_f4.columns) == wm.WORKTIME_COLS
assert len(wt_of(T("14:05"))) == 4
step("A5 筛选：J1+已完工→1 行；J2+已完工/空工单→0 行；未报工→3 行；全部→4 行")

# ================================================================ A' 独立样例
print("[A'] 独立样例（合成数据）", flush=True)
S = "2026-12-17T"
base = {"版本ID": 3, "工单": "N", "工序号": 10, "计划工时（分钟）": 60,
        "报工状态": wst.NOT_STARTED, "实际开工时间": "", "实际完工时间": ""}


def srow(job, **kw):
    return {**base, "工单": job, **kw}


syn = pd.DataFrame([
    srow("N1", 报工状态=wst.COMPLETED, 实际开工时间=S + "09:00:00+08:00", 实际完工时间=S + "10:10:00+08:00"),
    srow("N2", 报工状态=wst.COMPLETED, 实际开工时间=S + "23:30:00+08:00",
         实际完工时间="2026-12-18T00:30:00+08:00"),
    srow("N3", **{"计划工时（分钟）": 0}, 报工状态=wst.COMPLETED,
         实际开工时间=S + "09:00:00+08:00", 实际完工时间=S + "10:00:00+08:00"),
    srow("N4", 报工状态=wst.COMPLETED, 实际开工时间=S + "10:00:00+08:00", 实际完工时间=S + "09:00:00+08:00"),
    srow("N5", 报工状态=wst.COMPLETED, 实际开工时间=S + "09:00:00+08:00", 实际完工时间=S + "09:08:00+08:00"),
    srow("N6", 报工状态=wst.COMPLETED, 实际开工时间=S + "09:00:00+08:00", 实际完工时间=S + "09:30:00+08:00"),
    srow("N7", **{"计划工时（分钟）": ""}, 报工状态=wst.COMPLETED,
         实际开工时间=S + "09:00:00+08:00", 实际完工时间=S + "10:00:00+08:00"),
    srow("N8", 报工状态=wst.STARTED, 实际开工时间=S + "09:00:00+08:00"),
    srow("N9", **{"计划工时（分钟）": 60}),
    srow("N10", 报工状态=wst.PAUSED, 实际开工时间=S + "09:00:00+08:00"),
    srow("N11", **{"计划工时（分钟）": -5}, 报工状态=wst.COMPLETED,
         实际开工时间=S + "09:00:00+08:00", 实际完工时间=S + "10:00:00+08:00"),
    srow("N12", **{"计划工时（分钟）": "abc"}, 报工状态=wst.COMPLETED,
         实际开工时间=S + "09:00:00+08:00", 实际完工时间=S + "10:00:00+08:00"),
])
syn_pauses = [
    {"version_id": 3, "job": "N1", "seq": 10, "reason": wst.OTHER_REASON,
     "paused_at": S + "09:20:00+08:00", "resumed_at": S + "09:35:00+08:00"},
    {"version_id": 3, "job": "N5", "seq": 10, "reason": wst.OTHER_REASON,
     "paused_at": S + "09:00:00+08:00", "resumed_at": S + "09:10:00+08:00"},
    {"version_id": 3, "job": "N6", "seq": 10, "reason": wst.OTHER_REASON,
     "paused_at": "", "resumed_at": S + "09:05:00+08:00"},
    {"version_id": 3, "job": "N10", "seq": 10, "reason": wst.FAULT_REASON,
     "paused_at": S + "09:50:00+08:00", "resumed_at": None},
    # 另一版本的暂停记录不得计入本版任务
    {"version_id": 4, "job": "N1", "seq": 10, "reason": wst.FAULT_REASON,
     "paused_at": S + "09:00:00+08:00", "resumed_at": S + "09:50:00+08:00"},
]
NOW = "2026-12-17T10:00:00+08:00"
out_s = wm.worktime_analysis(syn, syn_pauses, NOW)
fmt_s = wm.format_worktime(out_s)

# 负偏差：计划 60，经过 70，暂停 15 → 净加工 55，偏差 -5，-8.33%，总耗时 +10
r = wrow(out_s, "N1", 10)
assert (num(r["实际经过时间（分钟）"]), num(r["累计暂停时间（分钟）"]),
        num(r["其中设备故障时间（分钟）"]), num(r["净加工时间（分钟）"])) == (70, 15, 0, 55)
close(r["净加工工时偏差（分钟）"], -5)
close(r["净加工偏差率（%）"], -8.33)
close(r["总耗时偏差（分钟）"], 10)
assert wrow(fmt_s, "N1", 10)["净加工工时偏差（分钟）"] == "-5"
assert wrow(fmt_s, "N1", 10)["净加工偏差率（%）"] == "-8.33%"
assert wrow(fmt_s, "N1", 10)["总耗时偏差（分钟）"] == "+10"
step("A6 独立样例：计划60/经过70/暂停15 → 净加工55、偏差-5、-8.33%、总耗时+10")

# 跨日 23:30 → 次日 00:30，无暂停 → 净加工 60，偏差 0，偏差率 0%
r = wrow(out_s, "N2", 10)
assert (num(r["实际经过时间（分钟）"]), num(r["累计暂停时间（分钟）"]), num(r["净加工时间（分钟）"])) == (60, 0, 60)
close(r["净加工工时偏差（分钟）"], 0)
close(r["净加工偏差率（%）"], 0)
close(r["总耗时偏差（分钟）"], 0)
fr = wrow(fmt_s, "N2", 10)
assert fr["净加工工时偏差（分钟）"] == "0" and fr["净加工偏差率（%）"] == "0%" and fr["总耗时偏差（分钟）"] == "0"
step("A7 独立样例：跨日 23:30→次日00:30 无暂停 → 净加工60、两种偏差0、偏差率0%")

# 计划工时为 0
r = wrow(out_s, "N3", 10)
assert num(r["计划工时（分钟）"]) == 0
assert (num(r["实际经过时间（分钟）"]), num(r["净加工时间（分钟）"])) == (60, 60)
for c in ("净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
    assert blank(r[c]), (c, r[c])
assert r["提示"] == "计划工时待核"
fr = wrow(fmt_s, "N3", 10)
assert fr["计划工时（分钟）"] == "0" and fr["实际经过时间（分钟）"] == "60"
assert fr["净加工工时偏差（分钟）"] == "" and fr["净加工偏差率（%）"] == "" and fr["提示"] == "计划工时待核"
step("A8 计划工时为 0：保留实绩、偏差与偏差率留空、提示“计划工时待核”，无除零")

# 实绩时间倒序
r = wrow(out_s, "N4", 10)
for c in ("实际经过时间（分钟）", "累计暂停时间（分钟）", "其中设备故障时间（分钟）", "净加工时间（分钟）",
          "净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
    assert blank(r[c]), (c, r[c])
assert r["提示"] == "报工时间待核"
step("A9 实际时间倒序：该行提示“报工时间待核”，结果留空，其他工序正常")

# 累计暂停超过经过时间（经过 8 分钟，暂停 10 分钟）
r = wrow(out_s, "N5", 10)
assert num(r["实际经过时间（分钟）"]) == 8
for c in ("累计暂停时间（分钟）", "其中设备故障时间（分钟）", "净加工时间（分钟）",
          "净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
    assert blank(r[c]), (c, r[c])
assert r["提示"] == "报工时间待核"
step("A10 累计暂停超过经过时间：提示“报工时间待核”，受影响结果留空")

# 暂停记录时间非法
r = wrow(out_s, "N6", 10)
assert num(r["实际经过时间（分钟）"]) == 30
for c in ("累计暂停时间（分钟）", "净加工时间（分钟）", "净加工工时偏差（分钟）", "总耗时偏差（分钟）"):
    assert blank(r[c]), (c, r[c])
assert r["提示"] == "报工时间待核"
step("A11 暂停记录时间缺失：提示“报工时间待核”，暂停相关结果留空")

# 计划工时缺失 / 负数 / 非数
for job, plan_cell in (("N7", ""), ("N11", "-5"), ("N12", "")):
    r = wrow(out_s, job, 10)
    assert (num(r["实际经过时间（分钟）"]), num(r["净加工时间（分钟）"])) == (60, 60)
    for c in ("净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
        assert blank(r[c]), (job, c, r[c])
    assert r["提示"] == "计划工时待核", (job, r["提示"])
    assert wrow(fmt_s, job, 10)["计划工时（分钟）"] == plan_cell
step("A12 计划工时缺失/负数/非数：保留有效实绩、偏差留空、提示“计划工时待核”")

# 加工中 / 已暂停 / 未报工
r = wrow(out_s, "N8", 10)
assert r["报工状态"] == "加工中"
assert (num(r["实际经过时间（分钟）"]), num(r["累计暂停时间（分钟）"]), num(r["净加工时间（分钟）"])) == (60, 0, 60)
for c in ("净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
    assert blank(r[c]), (c, r[c])
r = wrow(out_s, "N9", 10)
assert r["报工状态"] == "未报工" and num(r["计划工时（分钟）"]) == 60 and blank(r["实际经过时间（分钟）"])
r = wrow(out_s, "N10", 10)
assert r["报工状态"] == "已暂停"
assert (num(r["实际经过时间（分钟）"]), num(r["累计暂停时间（分钟）"]), num(r["其中设备故障时间（分钟）"]),
        num(r["净加工时间（分钟）"])) == (60, 10, 10, 50)
for c in ("净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
    assert blank(r[c]), (c, r[c])
step("A13 加工中/已暂停/未报工：实绩截至 now、最终偏差留空；未报工只留计划工时")

# 版本隔离：版本 4 的暂停记录未计入（N1 仍是净加工 70-15=55，故障 0）
assert num(wrow(out_s, "N1", 10)["其中设备故障时间（分钟）"]) == 0
assert num(wrow(out_s, "N1", 10)["累计暂停时间（分钟）"]) == 15
step("A14 版本隔离：另一版本同标识暂停记录不计入本版任务")

# 查看/计算全程零求解
assert CALLS["n"] == 0, CALLS
step("A15 纯函数与报工接口阶段零求解")

# ================================================================ B AppTest
print("[B] AppTest", flush=True)
UI_DB = fresh_db("ui_plans.sqlite3")
ps.DB_PATH = UI_DB
CALLS["n"] = 0
seed_three(UI_DB)
CALLS["n"] = 0


def db_hash(db):
    return hashlib.sha256(db.read_bytes()).hexdigest()


def make_at():
    return AppTest.from_file(str(HERE / "app.py"), default_timeout=600).run()


def no_exc(at, tag):
    assert len(at.exception) == 0, (tag, [str(e.message) for e in at.exception])


def radio(at, key):
    return next(r for r in at.radio if r.key == key)


def sb(at, key):
    return next(s for s in at.selectbox if s.key == key)


def btn(at, key):
    return next(b for b in at.button if b.key == key)


def scene_tab(at):
    return at.tabs[-1]


def list_text(at, kind):
    return [str(e.value) for e in getattr(scene_tab(at), kind)]


def joined(at, *kinds):
    out = []
    for k in kinds:
        out += list_text(at, k)
    return "\n".join(out)


def metrics(at):
    return {str(m.label): str(m.value) for m in scene_tab(at).metric}


def df_el(at, cols):
    for d in scene_tab(at).dataframe:
        if list(d.value.columns) == list(cols):
            return d
    return None


def enter_workshop(at):
    radio(at, "sch_scene").set_value(ws.SCENE_WORKSHOP).run()


def stat_dt(at):
    caps = list_text(at, "caption")
    hit = [c for c in caps if c.startswith("统计截至时间：")]
    assert hit, caps[:5]
    txt = hit[0].split("统计截至时间：", 1)[1].split("（", 1)[0]
    return datetime.fromisoformat(txt)


def read_task(df, job, seq):
    sub = df[(df["工单"] == job) & (df["工序号"].astype(int) == int(seq))]
    assert len(sub) == 1, (job, seq, len(sub))
    return sub.iloc[0]


# B1 进入监控：工时偏差分析表存在，发布后尚无报工
at = make_at()
enter_workshop(at)
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
no_exc(at, "进入进度监控")
assert CALLS["n"] == 0
assert "工时偏差分析" in "\n".join(list_text(at, "markdown"))
wt_el = df_el(at, wm.WORKTIME_COLS)
assert wt_el is not None, [list(d.value.columns) for d in scene_tab(at).dataframe]
H0 = db_hash(UI_DB)
wt0 = wt_el.value
assert len(wt0) == 4 and set(wt0["报工状态"]) == {"未报工"}
for _, r in wt0.iterrows():
    assert r["实际经过时间（分钟）"] == "" and r["累计暂停时间（分钟）"] == ""
    assert r["净加工时间（分钟）"] == "" and r["净加工工时偏差（分钟）"] == "" and r["净加工偏差率（%）"] == ""
    assert str(r["计划工时（分钟）"]).strip() != ""
assert db_hash(UI_DB) == H0 and CALLS["n"] == 0
step("B1 进度监控出现“工时偏差分析”表：发布后尚无报工，四行只显示计划工时，零写库零求解")

# B2 直接经真实报工接口走完验收时间线，再在页面点“刷新任务”
wst.signoff_version(3, UI_DB, now=T("11:50"))
wst.start_task(3, "J1", 20, db_path=UI_DB, now=T("12:00"))
wst.pause_task(3, "J1", 20, wst.FAULT_REASON, done_qty=1, expected_pause_id=None,
               db_path=UI_DB, now=T("12:10"))
q1 = wst.pauses_for_version(3, UI_DB)[-1]["pause_id"]
wst.resume_task(3, "J1", 20, q1, fault_checked=True, db_path=UI_DB, now=T("12:20"))
wst.pause_task(3, "J1", 20, wst.OTHER_REASON, done_qty=2, expected_pause_id=q1,
               db_path=UI_DB, now=T("12:30"))
q2 = wst.pauses_for_version(3, UI_DB)[-1]["pause_id"]
wst.resume_task(3, "J1", 20, q2, db_path=UI_DB, now=T("12:35"))
wst.complete_task(3, "J1", 20, 3, 2, 1, db_path=UI_DB, now=T("13:30"))
H1 = db_hash(UI_DB)
btn(at, ws.KEY_REFRESH).click()
at.run()
no_exc(at, "刷新后查看完工偏差")
wt = df_el(at, wm.WORKTIME_COLS).value
row = read_task(wt, "J1", 20)
expect = {
    "报工状态": "已完工", "计划工时（分钟）": "60", "实际经过时间（分钟）": "90",
    "累计暂停时间（分钟）": "15", "其中设备故障时间（分钟）": "10", "净加工时间（分钟）": "75",
    "净加工工时偏差（分钟）": "+15", "净加工偏差率（%）": "+25%", "总耗时偏差（分钟）": "+30",
    "提示": "",
}
for k, v in expect.items():
    assert str(row[k]) == v, (k, row[k], v)
other = wt[(wt["工单"] != "J1") & (wt["工单"] != "J2")]  # 空
assert len(other) == 0
for _, r in wt.iterrows():
    if r["工单"] == "J1" and int(r["工序号"]) == 20:
        continue
    assert r["报工状态"] == "未报工" and r["实际经过时间（分钟）"] == "" and r["净加工时间（分钟）"] == ""
m = metrics(at)
assert (m["工序总数"], m["未报工"], m["加工中"], m["已暂停"], m["已完工"]) == ("4", "3", "0", "0", "1"), m
assert db_hash(UI_DB) == H1 and CALLS["n"] == 0
step("B2 刷新后 J1#20 完工：经过90/暂停15/故障10/净加工75/偏差+15/+25%/总耗时+30，概览准确")

# B3 筛选与工序明细共用：J1 + 已完工
sb(at, wm.KEY_MON_JOB).set_value("J1").run()
sb(at, wm.KEY_MON_STATUS).set_value("已完工").run()
no_exc(at, "筛选 J1 已完工")
wt1 = df_el(at, wm.WORKTIME_COLS).value
det1 = df_el(at, wm.DETAIL_COLS).value
assert len(wt1) == 1 and len(det1) == 1
assert wt1.iloc[0]["工单"] == "J1" and int(wt1.iloc[0]["工序号"]) == 20
assert det1.iloc[0]["工单"] == "J1" and int(det1.iloc[0]["工序号"]) == 20
m = metrics(at)
assert (m["工序总数"], m["未报工"], m["已完工"]) == ("4", "3", "1")
assert db_hash(UI_DB) == H1 and CALLS["n"] == 0
# 筛选 J2 + 已完工 → 两表都空并提示
sb(at, wm.KEY_MON_JOB).set_value("J2").run()
at.run()
no_exc(at, "筛选 J2 已完工")
assert df_el(at, wm.WORKTIME_COLS) is None and df_el(at, wm.DETAIL_COLS) is None
infos = joined(at, "info")
assert "当前筛选条件下没有工序明细" in infos
assert "当前筛选条件下没有工时偏差记录" in infos
# 全版概览不受筛选影响
m = metrics(at)
assert (m["工序总数"], m["未报工"], m["已完工"]) == ("4", "3", "1")
assert db_hash(UI_DB) == H1 and CALLS["n"] == 0
step("B3 工单+报工状态筛选两表一致；空结果有提示；概览不变；零写库零求解")

# B4 切回报工操作再返回监控：两表筛选一致保留；重置回 J1 + 已完工
sb(at, wm.KEY_MON_JOB).set_value("J1").run()
no_exc(at, "重置 J1")
assert df_el(at, wm.WORKTIME_COLS) is not None and len(df_el(at, wm.WORKTIME_COLS).value) == 1
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_REPORT).run()
no_exc(at, "切回报工操作")
assert scene_tab(at).metric == [] or len(scene_tab(at).metric) == 0
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
no_exc(at, "返回进度监控")
wt2 = df_el(at, wm.WORKTIME_COLS).value
det2 = df_el(at, wm.DETAIL_COLS).value
assert len(wt2) == 1 and len(det2) == 1
assert sb(at, wm.KEY_MON_JOB).value == "J1" and sb(at, wm.KEY_MON_STATUS).value == "已完工"
assert (wt2.iloc[0]["工单"], int(wt2.iloc[0]["工序号"])) == (det2.iloc[0]["工单"], int(det2.iloc[0]["工序号"])) == ("J1", 20)
m = metrics(at)
assert (m["工序总数"], m["未报工"], m["已完工"]) == ("4", "3", "1")
assert db_hash(UI_DB) == H1 and CALLS["n"] == 0
step("B4 切报工视图再返回：两表筛选一致保留（J1 + 已完工），全版概览准确，零写库零求解")

# B5 发布新版 → 刷新：监控按本版实绩计算，筛选重置，旧版报工不带入
CALLS_BEFORE = CALLS["n"]
publish(dp.CASE_B, "device", "run-b2", "r4", T("10:05"), UI_DB)
assert CALLS["n"] == CALLS_BEFORE + 3, "造数应求解 3 次"
H2 = db_hash(UI_DB)
btn(at, ws.KEY_REFRESH).click()
at.run()
no_exc(at, "发布新版后刷新")
txt = "\n".join(list_text(at, "markdown") + list_text(at, "caption"))
assert "V000004" in txt
m = metrics(at)
assert (m["工序总数"], m["未报工"], m["加工中"], m["已暂停"], m["已完工"]) == ("4", "4", "0", "0", "0"), m
assert sb(at, wm.KEY_MON_JOB).value == "全部" and sb(at, wm.KEY_MON_STATUS).value == "全部"
wt3 = df_el(at, wm.WORKTIME_COLS).value
det3 = df_el(at, wm.DETAIL_COLS).value
assert len(wt3) == 4 and len(det3) == 4
assert set(wt3["报工状态"]) == {"未报工"}
assert set(det3["报工状态"]) == {"未报工"}
for _, r in wt3.iterrows():
    assert r["实际经过时间（分钟）"] == "" and r["净加工工时偏差（分钟）"] == ""
assert db_hash(UI_DB) == H2 and CALLS["n"] == CALLS_BEFORE + 3
step("B5 发布新版后刷新：监控切至 V000004、筛选重置、按本版实绩（全未报工）计算，旧版不带入")

# B6 新会话仍读最新版，数值一致
at2 = make_at()
enter_workshop(at2)
radio(at2, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
no_exc(at2, "新会话读最新版监控")
wt4 = df_el(at2, wm.WORKTIME_COLS).value
assert len(wt4) == 4 and set(wt4["报工状态"]) == {"未报工"}
assert "V000004" in "\n".join(list_text(at2, "markdown"))
assert CALLS["n"] == CALLS_BEFORE + 3
step("B6 新会话监控：最新 V000004，四行未报工，与刷新后一致，零求解")

# B7 暂停中按页面统计截至时间推算（另起独立临时库，使用靠近当前时刻的带时区时间）
UI2 = fresh_db("ui2_plans.sqlite3")
ps.DB_PATH = UI2
CALLS["n"] = 0
seed_three(UI2)
CALLS["n"] = 0
now0 = datetime.now().astimezone().replace(microsecond=0)
start_at = now0 - timedelta(minutes=10)
pause_at = now0 - timedelta(minutes=4)
sign_at = now0 - timedelta(minutes=20)


def iso(dt):
    return dt.isoformat(timespec="seconds")


wst.signoff_version(3, UI2, now=iso(sign_at))
wst.start_task(3, "J1", 20, db_path=UI2, now=iso(start_at))
wst.pause_task(3, "J1", 20, wst.FAULT_REASON, done_qty=1, expected_pause_id=None,
               db_path=UI2, now=iso(pause_at))
H3 = db_hash(UI2)
at3 = make_at()
enter_workshop(at3)
radio(at3, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
no_exc(at3, "暂停中查看监控")
st_now = stat_dt(at3)
el_sec = (st_now - start_at).total_seconds()
pa_sec = (st_now - pause_at).total_seconds()
net_sec = el_sec - pa_sec
wt5 = df_el(at3, wm.WORKTIME_COLS).value
r5 = read_task(wt5, "J1", 20)
assert r5["报工状态"] == "已暂停"


def near(val, sec):
    """页面统计截至时间只到秒（向下截断），与真实时刻差不足 1 秒，容差 0.03 分钟。"""
    return val != "" and abs(float(val) - sec / 60.0) <= 0.03


assert near(r5["实际经过时间（分钟）"], el_sec), (r5["实际经过时间（分钟）"], el_sec)
assert near(r5["累计暂停时间（分钟）"], pa_sec), (r5["累计暂停时间（分钟）"], pa_sec)
assert near(r5["其中设备故障时间（分钟）"], pa_sec), (r5["其中设备故障时间（分钟）"], pa_sec)
assert near(r5["净加工时间（分钟）"], net_sec), (r5["净加工时间（分钟）"], net_sec)
for c in ("净加工工时偏差（分钟）", "净加工偏差率（%）", "总耗时偏差（分钟）"):
    assert r5[c] == ""
assert db_hash(UI2) == H3 and CALLS["n"] == 0
# 再过一小会儿新会话刷新：经过与暂停同步增长，净加工保持固定
at4 = make_at()
enter_workshop(at4)
radio(at4, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
no_exc(at4, "暂停中再次查看")
wt6 = df_el(at4, wm.WORKTIME_COLS).value
r6 = read_task(wt6, "J1", 20)
assert r6["净加工时间（分钟）"] == r5["净加工时间（分钟）"]
assert wm._minutes_of((stat_dt(at4) - start_at).total_seconds()) >= wm._minutes_of(el_sec)
assert db_hash(UI2) == H3 and CALLS["n"] == 0
step("B7 暂停中：经过/累计暂停/故障/净加工截至页面刷新时刻，最终偏差留空，净加工保持固定")

# B8 匿名（仅匿名编号，无企业原始信息）
all_txt = "\n".join(list_text(at3, "markdown") + list_text(at3, "caption"))
for bad in ("YM-SC-", "YM25-", "生产总表", "主要设备清单", "现有人员", "计划表参考", "技术工时"):
    assert bad not in all_txt, bad
step("B8 匿名检查通过")

print(f"CALLS(总计) = {CALLS['n']}", flush=True)
print("ALL PASS (10c-2)", flush=True)
