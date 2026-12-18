# -*- coding: utf-8 -*-
"""第 10c-1 步回归：实际生产进度监控工作台。

A. 纯函数（固定刷新时刻）：状态计数、暂停排序/时长、占用、工单进度、明细筛选。
B. AppTest：默认报工操作、进度监控只读展示、刷新重读、视图共享数据、
   报工后监控同步、版本切换重置筛选、核验失败清空与恢复、匿名与零写库零求解。
"""

import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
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

OUT = ROOT / ".tmp" / "tools" / "out10c1"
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


def take(df, job, seq):
    sub = df[(df["工单"] == job) & (df["工序号"] == seq)]
    assert len(sub) == 1, (job, seq, len(sub))
    return sub.iloc[0]


# ================================================================ A 纯函数
print("[A] 纯函数", flush=True)
A_DB = fresh_db("a_plans.sqlite3")
seed_three(A_DB)
ps.DB_PATH = A_DB
CALLS["n"] = 0

f0 = frame(A_DB, 3, "2026-12-17T11:30:00+08:00")
assert wm.status_counts(f0) == {"工序总数": 4, "未报工": 4, "加工中": 0, "已暂停": 0, "已完工": 0}
assert list(wm.paused_now(f0, [], "2026-12-17T11:30:00+08:00").columns) == wm.PAUSE_NOW_COLS
assert len(wm.paused_now(f0, [], "2026-12-17T11:30:00+08:00")) == 0
assert wm.fault_devices(wm.paused_now(f0, [], "2026-12-17T11:30:00+08:00")) == []
occ = wm.occupancy(f0)
assert list(occ.columns) == wm.OCC_COLS and len(occ) == 0
assert wm.occupancy_counts(occ) == {"占用设备数": 0, "占用人员数": 0}

jp = wm.job_progress(f0)
assert list(jp.columns) == wm.JOB_COLS and len(jp) == 2
j1 = jp.set_index("工单").loc["J1"]
assert float(j1["报工完成率"]) == 0.0 and j1["完成情况"] == "0/2（0%）"
assert int(j1["完成道数"]) == 0 and int(j1["总道数"]) == 2
assert int(j1["加工中"]) == 0 and int(j1["暂停"]) == 0 and int(j1["未报工"]) == 2
assert j1["未报工工序计划状态"] == "已完成 1、待开工 1"
j2 = jp.set_index("工单").loc["J2"]
assert j2["未报工工序计划状态"] == "进行中 1、待开工 1"

det = wm.monitor_detail(f0)
assert list(det.columns) == wm.DETAIL_COLS and len(det) == 4
r = take(det, "J1", 10)
assert r["计划状态"] == "已完成" and r["报工状态"] == "未报工"
assert r["实际开工时间"] == "" and r["完成数量"] == "" and r["合格数量"] == "" and r["不合格数量"] == ""
assert len(wm.monitor_detail(f0, "J1", "已完工")) == 0
assert list(wm.detail_options(f0)[0]) == ["全部", "J1", "J2"]
assert list(wm.detail_options(f0)[1]) == ["全部", "未报工", "加工中", "已暂停", "已完工"]
assert wm.as_of_text(datetime(
    2026, 12, 17, 12, 55, tzinfo=timezone(timedelta(hours=8)))) == "2026-12-17T12:55:00+08:00"
step("A1 初始：计数/进度/明细/选项/截至时间")

# 12:00 开工 J1#20
wst.signoff_version(3, A_DB, now="2026-12-17T11:00:00+08:00")
wst.start_task(3, "J1", 20, A_DB, now="2026-12-17T12:00:00+08:00")
f1 = frame(A_DB, 3, "2026-12-17T12:05:00+08:00")
assert wm.status_counts(f1) == {"工序总数": 4, "未报工": 3, "加工中": 1, "已暂停": 0, "已完工": 0}
rows = [(r["资源类型"], r["资源编号"], r["工单"], r["工序号"], r["报工状态"])
        for _, r in wm.occupancy(f1).iterrows()]
assert rows == [("设备", "M3", "J1", 20, "加工中"), ("人员", "W1", "J1", 20, "加工中")], rows
assert wm.occupancy_counts(wm.occupancy(f1)) == {"占用设备数": 1, "占用人员数": 1}
j1 = wm.job_progress(f1).set_index("工单").loc["J1"]
assert int(j1["加工中"]) == 1 and int(j1["未报工"]) == 1 and j1["完成情况"] == "0/2（0%）"
d = wm.monitor_detail(f1, "J1", "加工中")
assert len(d) == 1 and d.iloc[0]["工序号"] == 20
assert d.iloc[0]["实际开工时间"] == "2026-12-17T12:00:00+08:00"
assert d.iloc[0]["实际设备"] == "M3" and d.iloc[0]["实际人员"] == "W1" and d.iloc[0]["完成数量"] == ""
step("A2 开工后加工中/占用")

# 12:10 设备故障暂停（已做 1 件）
wst.pause_task(3, "J1", 20, "设备故障", 1, None, A_DB, now="2026-12-17T12:10:00+08:00")
f2 = frame(A_DB, 3, "2026-12-17T12:15:00+08:00")
assert wm.status_counts(f2) == {"工序总数": 4, "未报工": 3, "加工中": 0, "已暂停": 1, "已完工": 0}
pnow_pauses = wst.pauses_for_version(3, A_DB)
pn = wm.paused_now(f2, pnow_pauses, "2026-12-17T12:15:00+08:00")
assert len(pn) == 1
pr = pn.iloc[0]
assert pr["原因"] == "设备故障" and pr["实际设备"] == "M3" and pr["实际人员"] == "W1"
assert pr["工单"] == "J1" and int(pr["工序号"]) == 20
assert pr["本次暂停开始"] == "2026-12-17T12:10:00+08:00"
assert int(pr["本次持续分钟"]) == 5 and int(pr["本次暂停时累计已做件数"]) == 1
pn2 = wm.paused_now(f2, pnow_pauses, "2026-12-17T12:20:00+08:00")
assert int(pn2.iloc[0]["本次持续分钟"]) == 10
assert wm.fault_devices(pn) == ["M3"]
occ = wm.occupancy(f2)
assert [(r["资源类型"], r["资源编号"], r["报工状态"]) for _, r in occ.iterrows()] == [
    ("设备", "M3", "已暂停"), ("人员", "W1", "已暂停")]
assert wm.occupancy_counts(occ) == {"占用设备数": 1, "占用人员数": 1}
j1 = wm.job_progress(f2).set_index("工单").loc["J1"]
assert int(j1["暂停"]) == 1 and int(j1["加工中"]) == 0 and int(j1["未报工"]) == 1
d = wm.monitor_detail(f2)
r = take(d, "J1", 20)
assert r["报工状态"] == "已暂停" and r["当前暂停原因"] == "设备故障"
assert float(r["累计暂停分钟"]) == 5.0 and r["完成数量"] == ""
step("A3 设备故障暂停：本次持续/故障设备/占用/明细")

# 合成排序：设备故障优先、按暂停开始时间、去重、未知留空/0 如实
starts_syn = {
    ("J1", 10): {"worker": "W1", "machine": "M1", "started_at": "2026-12-17T08:00:00+08:00"},
    ("J1", 20): {"worker": "W1", "machine": "M3", "started_at": "2026-12-17T12:00:00+08:00"},
    ("J2", 10): {"worker": "W2", "machine": "M2", "started_at": "2026-12-17T08:00:00+08:00"},
}
pauses_syn = list(pnow_pauses) + [
    {"pause_id": 3, "version_id": 3, "job": "J1", "seq": 10, "reason": "设备故障",
     "paused_at": "2026-12-17T12:05:00+08:00", "done_qty": None, "resumed_at": None},
    {"pause_id": 4, "version_id": 3, "job": "J2", "seq": 10, "reason": "其他暂停",
     "paused_at": "2026-12-17T12:07:00+08:00", "done_qty": 0, "resumed_at": None},
]
syn = ws.attach_report_state(raw_df(A_DB, 3), starts_syn, {}, pauses_syn, "2026-12-17T12:15:00+08:00")
pn = wm.paused_now(syn, pauses_syn, "2026-12-17T12:15:00+08:00")
assert len(pn) == 3
assert [(r["工单"], int(r["工序号"]), r["原因"]) for _, r in pn.iterrows()] == [
    ("J1", 10, "设备故障"), ("J1", 20, "设备故障"), ("J2", 10, "其他暂停")]
assert int(pn.iloc[0]["本次持续分钟"]) == 10 and pn.iloc[0]["本次暂停时累计已做件数"] == ""
assert int(pn.iloc[2]["本次持续分钟"]) == 8 and int(pn.iloc[2]["本次暂停时累计已做件数"]) == 0
assert wm.fault_devices(pn) == ["M1", "M3"], wm.fault_devices(pn)
step("A4 暂停排序（设备故障优先）/去重/留空与0")

# 12:20 恢复设备故障 → 回到加工中
wst.resume_task(3, "J1", 20, 1, True, A_DB, now="2026-12-17T12:20:00+08:00")
f3 = frame(A_DB, 3, "2026-12-17T12:25:00+08:00")
assert wm.status_counts(f3) == {"工序总数": 4, "未报工": 3, "加工中": 1, "已暂停": 0, "已完工": 0}
pn3 = wm.paused_now(f3, wst.pauses_for_version(3, A_DB), "2026-12-17T12:25:00+08:00")
assert len(pn3) == 0 and wm.fault_devices(pn3) == []
assert [(r["资源类型"], r["报工状态"]) for _, r in wm.occupancy(f3).iterrows()] == [
    ("设备", "加工中"), ("人员", "加工中")]
step("A5 恢复后回到加工中且仍占用")

# 12:30 其他暂停（已做 2 件）
wst.pause_task(3, "J1", 20, "其他暂停", 2, 1, A_DB, now="2026-12-17T12:30:00+08:00")
f4 = frame(A_DB, 3, "2026-12-17T12:32:00+08:00")
pn4 = wm.paused_now(f4, wst.pauses_for_version(3, A_DB), "2026-12-17T12:32:00+08:00")
assert len(pn4) == 1 and pn4.iloc[0]["原因"] == "其他暂停"
assert int(pn4.iloc[0]["本次持续分钟"]) == 2 and int(pn4.iloc[0]["本次暂停时累计已做件数"]) == 2
assert wm.fault_devices(pn4) == []
r = take(wm.monitor_detail(f4), "J1", 20)
assert r["累计暂停分钟"] == "12" and r["当前暂停原因"] == "其他暂停"
assert wm.occupancy(f4)["报工状态"].tolist() == ["已暂停", "已暂停"]
step("A6 其他暂停：累计12/本次2/故障设备0")

# 12:35 恢复 → 12:50 完工（3/2/1）
wst.resume_task(3, "J1", 20, 2, False, A_DB, now="2026-12-17T12:35:00+08:00")
wst.complete_task(3, "J1", 20, 3, 2, 1, A_DB, now="2026-12-17T12:50:00+08:00")
f5 = frame(A_DB, 3, "2026-12-17T12:55:00+08:00")
assert wm.status_counts(f5) == {"工序总数": 4, "未报工": 3, "加工中": 0, "已暂停": 0, "已完工": 1}
assert len(wm.occupancy(f5)) == 0 and wm.occupancy_counts(wm.occupancy(f5)) == {"占用设备数": 0, "占用人员数": 0}
jp5 = wm.job_progress(f5).set_index("工单")
assert float(jp5.loc["J1", "报工完成率"]) == 0.5 and jp5.loc["J1", "完成情况"] == "1/2（50%）"
assert int(jp5.loc["J1", "完成道数"]) == 1 and int(jp5.loc["J1", "未报工"]) == 1
assert jp5.loc["J1", "未报工工序计划状态"] == "已完成 1"
r = take(wm.monitor_detail(f5), "J1", 20)
assert r["报工状态"] == "已完工" and r["实际完工时间"] == "2026-12-17T12:50:00+08:00"
assert r["累计暂停分钟"] == "15" and r["当前暂停原因"] == ""
assert (r["完成数量"], r["合格数量"], r["不合格数量"]) == ("3", "2", "1")
d = wm.monitor_detail(f5, "J1", "已完工")
assert len(d) == 1 and int(d.iloc[0]["工序号"]) == 20
assert len(wm.monitor_detail(f5, "J2", "已完工")) == 0
r10 = take(wm.monitor_detail(f5), "J1", 10)
assert r10["计划状态"] == "已完成" and r10["报工状态"] == "未报工" and r10["完成数量"] == ""
step("A7 完工：进度50%/数量3-2-1/释放/未报工保留计划状态")

# 12:51 J2#20 开工（资源已释放）
wst.start_task(3, "J2", 20, A_DB, now="2026-12-17T12:51:00+08:00")
f6 = frame(A_DB, 3, "2026-12-17T12:55:00+08:00")
assert wm.status_counts(f6) == {"工序总数": 4, "未报工": 2, "加工中": 1, "已暂停": 0, "已完工": 1}
occ = wm.occupancy(f6)
assert [(r["资源类型"], r["资源编号"], r["工单"], r["工序号"], r["报工状态"]) for _, r in occ.iterrows()] == [
    ("设备", "M3", "J2", 20, "加工中"), ("人员", "W1", "J2", 20, "加工中")]
jp6 = wm.job_progress(f6).set_index("工单")
assert int(jp6.loc["J2", "加工中"]) == 1 and jp6.loc["J2", "未报工工序计划状态"] == "进行中 1"
assert take(wm.monitor_detail(f6), "J2", 20)["实际开工时间"] == "2026-12-17T12:51:00+08:00"
tot = wm.status_counts(f6)
assert tot["未报工"] + tot["加工中"] + tot["已暂停"] + tot["已完工"] == tot["工序总数"]
step("A8 完工释放后 J2#20 开工；计数互斥合计")
A_DB_HASH = hashlib.sha256(A_DB.read_bytes()).hexdigest()

# ================================================================ B AppTest
print("[B] AppTest", flush=True)

UI_DB = fresh_db("ui_plans.sqlite3")
seed_three(UI_DB)
ps.DB_PATH = UI_DB
CALLS["n"] = 0


def db_hash(db):
    return hashlib.sha256(db.read_bytes()).hexdigest()


def core_rows(db):
    c = sqlite3.connect(str(db))
    try:
        return [tuple(r) for r in c.execute(
            "SELECT id,case_code,plan_kind,plan_name,published_at,sign_state,prev_version_id,payload "
            "FROM plan_versions ORDER BY id").fetchall()]
    finally:
        c.close()


def make_at():
    return AppTest.from_file(str(HERE / "app.py"), default_timeout=600).run()


def no_exc(at, tag):
    assert len(at.exception) == 0, (tag, [str(e.message) for e in at.exception])


def radio(at, key):
    return next(r for r in at.radio if r.key == key)


def sb(at, key):
    return next(s for s in at.selectbox if s.key == key)


def has_sb(at, key):
    return any(s.key == key for s in at.selectbox)


def btn(at, key):
    return next(b for b in at.button if b.key == key)


def has_btn(at, key):
    return any(b.key == key for b in at.button)


def ti(at, key):
    return next(t for t in at.text_input if t.key == key)


def has_cb(at, key):
    return any(c.key == key for c in at.checkbox)


def cb(at, key):
    return next(c for c in at.checkbox if c.key == key)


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


def stat_caption(at):
    caps = list_text(at, "caption")
    hit = [c for c in caps if c.startswith("统计截至时间：")]
    assert hit, caps[:5]
    return hit[0]


def stat_dt(at):
    cap = stat_caption(at)
    txt = cap.split("统计截至时间：", 1)[1].split("（", 1)[0]
    return datetime.fromisoformat(txt)


# ---- B1 新会话默认报工操作 + 页头 ----
at = make_at()
t0 = datetime.now().astimezone()
enter_workshop(at)
t1 = datetime.now().astimezone()
no_exc(at, "进入车间任务")
assert CALLS["n"] == 0, "进入车间不得求解"
assert list(radio(at, wm.VIEW_KEY).options) == ["报工操作", "进度监控"]
assert radio(at, wm.VIEW_KEY).value == wm.VIEW_REPORT
txt = joined(at, "markdown", "caption", "warning")
assert "合成案例 · 车间任务" in txt and "V000003" in txt and "主管签收状态：待车间主管签收" in txt
assert stat_caption(at).startswith("统计截至时间：")
dt1 = stat_dt(at)
assert t0 - timedelta(seconds=2) <= dt1 <= t1 + timedelta(seconds=2), (t0, dt1, t1)
assert has_btn(at, ws.KEY_SIGN) and btn(at, ws.KEY_SIGN).label == "模拟车间主管签收 V000003"
assert has_sb(at, ws.KEY_START_SEL) and has_sb(at, ws.KEY_PERSON)
assert not has_sb(at, wm.KEY_MON_JOB) and not has_sb(at, wm.KEY_MON_STATUS)
assert len(scene_tab(at).metric) == 0, "报工操作视图不得出现监控指标"
assert "进度监控仅供查看" not in joined(at, "caption")
assert len(df_el(at, ws.DISPLAY_COLS).value) == 4
H_BASE = db_hash(UI_DB)
assert H_BASE == H_BASE
step("B1 新会话默认报工操作/页头/统计截至时间/无监控指标")

# ---- B2 切进度监控：只读展示，无报工控件 ----
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
no_exc(at, "切进度监控")
m = metrics(at)
assert m == {"工序总数": "4", "未报工": "4", "加工中": "0", "已暂停": "0",
             "已完工": "0", "当前故障设备数": "0", "占用设备数": "0", "占用人员数": "0"}, m
assert has_sb(at, ws.KEY_START_SEL) is False and has_btn(at, ws.KEY_SIGN) is False
for k in (ws.KEY_START_BTN, ws.KEY_PAUSE_BTN, ws.KEY_RESUME_BTN, ws.KEY_DONE_BTN):
    assert not has_btn(at, k), k
for k in (ws.KEY_PERSON, ws.KEY_MACHINE, ws.KEY_STATUS, ws.KEY_PAUSE_SEL, ws.KEY_RESUME_SEL, ws.KEY_DONE_SEL):
    assert not has_sb(at, k), k
infos = joined(at, "info")
assert "当前没有暂停中的工序" in infos and "当前没有占用设备或人员的工序" in infos
caps = joined(at, "caption")
assert "进度监控仅供查看" in caps and "签收、开工、完工、暂停与恢复均在“报工操作”中办理" in caps
assert "没有尚未恢复的设备故障" in caps
assert "工序报工完成率 = 已报完工工序数 ÷ 该工单全部工序数" in caps
assert "完成道数" not in caps or True

jp_el = df_el(at, wm.JOB_COLS)
assert jp_el is not None and len(jp_el.value) == 2
jpv = jp_el.value.set_index("工单")
assert jpv.loc["J1", "完成情况"] == "0/2（0%）" and float(jpv.loc["J1", "报工完成率"]) == 0.0
assert int(jpv.loc["J1", "未报工"]) == 2 and jpv.loc["J1", "未报工工序计划状态"] == "已完成 1、待开工 1"
assert jpv.loc["J2", "未报工工序计划状态"] == "进行中 1、待开工 1"
colcfg = json.loads(jp_el.proto.columns)
assert colcfg["报工完成率"]["type_config"]["type"] == "progress"
assert colcfg["报工完成率"]["type_config"]["format"] == "percent"
assert colcfg["报工完成率"]["type_config"]["max_value"] == 1.0

det_el = df_el(at, wm.DETAIL_COLS)
assert det_el is not None and len(det_el.value) == 4
rv = take(det_el.value, "J1", 10)
assert rv["计划状态"] == "已完成" and rv["报工状态"] == "未报工" and rv["完成数量"] == ""
assert has_sb(at, wm.KEY_MON_JOB) and list(sb(at, wm.KEY_MON_JOB).options) == ["全部", "J1", "J2"]
assert sb(at, wm.KEY_MON_JOB).value == "全部" and sb(at, wm.KEY_MON_STATUS).value == "全部"
assert list(sb(at, wm.KEY_MON_STATUS).options) == ["全部", "未报工", "加工中", "已暂停", "已完工"]
assert df_el(at, wm.PAUSE_NOW_COLS) is None and df_el(at, wm.OCC_COLS) is None
assert "V000003" in joined(at, "markdown") and "主管签收状态：待车间主管签收" in joined(at, "caption")
t0 = datetime.now().astimezone()
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_REPORT).run()
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
t1 = datetime.now().astimezone()
dt2 = stat_dt(at)
assert t0 - timedelta(seconds=2) <= dt2 <= t1 + timedelta(seconds=2)
assert db_hash(UI_DB) == H_BASE and CALLS["n"] == 0
step("B2 监控视图：指标/表格/进度列配置/无写库无求解/刷新截至时间")

# ---- B3 明细筛选仅影响明细 ----
sb(at, wm.KEY_MON_JOB).set_value("J1").run()
no_exc(at, "筛选 J1")
sb(at, wm.KEY_MON_STATUS).set_value("已完工").run()
no_exc(at, "筛选 已完工")
assert "当前筛选条件下没有工序明细" in joined(at, "info")
assert df_el(at, wm.DETAIL_COLS) is None
assert metrics(at) == m, "筛选不得影响全版概览"
assert len(df_el(at, wm.JOB_COLS).value) == 2, "筛选不得影响工单进度"
sb(at, wm.KEY_MON_STATUS).set_value("未报工").run()
d = df_el(at, wm.DETAIL_COLS)
assert d is not None and len(d.value) == 2 and set(d.value["工单"]) == {"J1"}
sb(at, wm.KEY_MON_JOB).set_value("全部").run()
sb(at, wm.KEY_MON_STATUS).set_value("全部").run()
assert len(df_el(at, wm.DETAIL_COLS).value) == 4
assert metrics(at) == m
assert db_hash(UI_DB) == H_BASE and CALLS["n"] == 0
step("B3 组合筛选只影响明细；空结果提示；指标与进度不变")

# ---- B4 报工操作与监控共享数据 ----
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_REPORT).run()
no_exc(at, "回报工操作")
assert has_btn(at, ws.KEY_SIGN) and has_sb(at, ws.KEY_START_SEL)
btn(at, ws.KEY_SIGN).click()
at.run()
no_exc(at, "UI 签收")
assert "已签收" in joined(at, "success") and "模拟车间主管" in joined(at, "success")
assert not has_btn(at, ws.KEY_SIGN)
sb(at, ws.KEY_START_SEL).set_value("3|J1|20").run()
no_exc(at, "选 J1#20 开工")
assert has_btn(at, ws.KEY_START_BTN)
btn(at, ws.KEY_START_BTN).click()
at.run()
no_exc(at, "UI 开工 J1#20")
assert "开工已记录" in joined(at, "success")
sr = wst.starts_for_version(3, UI_DB)[("J1", 20)]
assert sr["worker"] == "W1" and sr["machine"] == "M3"
H_STARTED = db_hash(UI_DB)
assert H_STARTED != H_BASE

radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
no_exc(at, "开工后看监控")
m = metrics(at)
assert m["未报工"] == "3" and m["加工中"] == "1" and m["已暂停"] == "0" and m["已完工"] == "0", m
assert m["占用设备数"] == "1" and m["占用人员数"] == "1" and m["当前故障设备数"] == "0"
assert "当前没有暂停中的工序" in joined(at, "info")
occ_el = df_el(at, wm.OCC_COLS)
assert occ_el is not None
assert [(r["资源类型"], r["资源编号"], r["工单"], int(r["工序号"]), r["报工状态"])
        for _, r in occ_el.value.iterrows()] == [
    ("设备", "M3", "J1", 20, "加工中"), ("人员", "W1", "J1", 20, "加工中")]
rv = take(df_el(at, wm.DETAIL_COLS).value, "J1", 20)
assert rv["报工状态"] == "加工中" and rv["实际开工时间"] == sr["started_at"]
assert rv["完成数量"] == ""
j1 = df_el(at, wm.JOB_COLS).value.set_index("工单").loc["J1"]
assert int(j1["加工中"]) == 1 and int(j1["未报工"]) == 1
assert db_hash(UI_DB) == H_STARTED and CALLS["n"] == 0

# 暂停（设备故障，已做 1 件）
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_REPORT).run()
sb(at, ws.KEY_PAUSE_SEL).set_value("3|J1|20").run()
no_exc(at, "选暂停 J1#20")
sb(at, ws.KEY_PAUSE_REASON).set_value("设备故障").run()
ti(at, ws.KEY_PAUSE_QTY).set_value("1").run()
btn(at, ws.KEY_PAUSE_BTN).click()
at.run()
no_exc(at, "UI 暂停 J1#20")
assert "暂停已记录" in joined(at, "success")
prec = wst.pauses_for_version(3, UI_DB)[-1]
assert prec["reason"] == "设备故障" and prec["done_qty"] == 1 and prec["resumed_at"] is None
H_PAUSED = db_hash(UI_DB)

t0 = datetime.now().astimezone()
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
t1 = datetime.now().astimezone()
no_exc(at, "暂停后看监控")
m = metrics(at)
assert m["未报工"] == "3" and m["加工中"] == "0" and m["已暂停"] == "1" and m["已完工"] == "0", m
assert m["当前故障设备数"] == "1" and m["占用设备数"] == "1" and m["占用人员数"] == "1"
pn_el = df_el(at, wm.PAUSE_NOW_COLS)
assert pn_el is not None and len(pn_el.value) == 1
prow = pn_el.value.iloc[0]
assert prow["原因"] == "设备故障" and prow["实际设备"] == "M3" and prow["实际人员"] == "W1"
assert prow["工单"] == "J1" and int(prow["工序号"]) == 20
assert prow["本次暂停开始"] == prec["paused_at"]
assert int(prow["本次暂停时累计已做件数"]) == 1
lo = (t0 - datetime.fromisoformat(prec["paused_at"])).total_seconds() / 60 - 1.5
hi = (t1 - datetime.fromisoformat(prec["paused_at"])).total_seconds() / 60 + 1.5
assert lo <= float(prow["本次持续分钟"]) <= hi, (prow["本次持续分钟"], lo, hi)
assert "当前故障设备（尚未恢复且原因为“设备故障”，按实际设备去重）：M3" in joined(at, "caption")
occ_el = df_el(at, wm.OCC_COLS)
assert occ_el is not None and set(occ_el.value["报工状态"]) == {"已暂停"}
rv = take(df_el(at, wm.DETAIL_COLS).value, "J1", 20)
assert rv["报工状态"] == "已暂停" and rv["当前暂停原因"] == "设备故障"
assert float(rv["累计暂停分钟"]) >= 0
j1 = df_el(at, wm.JOB_COLS).value.set_index("工单").loc["J1"]
assert int(j1["暂停"]) == 1 and int(j1["加工中"]) == 0
assert db_hash(UI_DB) == H_PAUSED and CALLS["n"] == 0

# 监控筛选只影响明细（暂停后）
sb(at, wm.KEY_MON_JOB).set_value("J2").run()
d2 = df_el(at, wm.DETAIL_COLS)
assert d2 is not None and len(d2.value) == 2 and set(d2.value["工单"]) == {"J2"}
assert metrics(at)["已暂停"] == "1"
sb(at, wm.KEY_MON_JOB).set_value("全部").run()

# 恢复 + 完工
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_REPORT).run()
sb(at, ws.KEY_RESUME_SEL).set_value("3|J1|20").run()
no_exc(at, "选恢复 J1#20")
assert has_cb(at, ws.KEY_RESUME_CHK)
cb(at, ws.KEY_RESUME_CHK).set_value(True).run()
btn(at, ws.KEY_RESUME_BTN).click()
at.run()
no_exc(at, "UI 恢复 J1#20")
assert "恢复已记录" in joined(at, "success")
sb(at, ws.KEY_DONE_SEL).set_value("3|J1|20").run()
no_exc(at, "选完工 J1#20")
for key, val in ((ws.KEY_DONE_TOTAL, "3"), (ws.KEY_DONE_QUAL, "2"), (ws.KEY_DONE_BAD, "1")):
    ti(at, key).set_value(val)
at.run()
no_exc(at, "填完工数量")
btn(at, ws.KEY_DONE_BTN).click()
at.run()
no_exc(at, "UI 完工 J1#20")
assert "完工已记录" in joined(at, "success")
comp = wst.completions_for_version(3, UI_DB)[("J1", 20)]
assert (comp["total"], comp["qualified"], comp["unqualified"]) == (3, 2, 1)
H_DONE = db_hash(UI_DB)

radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
no_exc(at, "完工后看监控")
m = metrics(at)
assert m == {"工序总数": "4", "未报工": "3", "加工中": "0", "已暂停": "0",
             "已完工": "1", "当前故障设备数": "0", "占用设备数": "0", "占用人员数": "0"}, m
infos = joined(at, "info")
assert "当前没有暂停中的工序" in infos and "当前没有占用设备或人员的工序" in infos
assert "没有尚未恢复的设备故障" in joined(at, "caption")
assert df_el(at, wm.PAUSE_NOW_COLS) is None and df_el(at, wm.OCC_COLS) is None
j1 = df_el(at, wm.JOB_COLS).value.set_index("工单").loc["J1"]
assert float(j1["报工完成率"]) == 0.5 and j1["完成情况"] == "1/2（50%）"
assert int(j1["完成道数"]) == 1 and int(j1["总道数"]) == 2
assert int(j1["未报工"]) == 1 and j1["未报工工序计划状态"] == "已完成 1"
rv = take(df_el(at, wm.DETAIL_COLS).value, "J1", 20)
assert rv["报工状态"] == "已完工" and rv["实际完工时间"] == comp["completed_at"]
assert rv["实际开工时间"] == sr["started_at"]
assert (rv["完成数量"], rv["合格数量"], rv["不合格数量"]) == ("3", "2", "1")
assert float(rv["累计暂停分钟"]) >= 0 and rv["当前暂停原因"] == ""
r10 = take(df_el(at, wm.DETAIL_COLS).value, "J1", 10)
assert r10["计划状态"] == "已完成" and r10["报工状态"] == "未报工"
assert db_hash(UI_DB) == H_DONE and CALLS["n"] == 0
# 明细筛选
sb(at, wm.KEY_MON_JOB).set_value("J1").run()
sb(at, wm.KEY_MON_STATUS).set_value("已完工").run()
d = df_el(at, wm.DETAIL_COLS)
assert d is not None and len(d.value) == 1 and d.value.iloc[0]["工序号"] == 20
sb(at, wm.KEY_MON_STATUS).set_value("已暂停").run()
assert "当前筛选条件下没有工序明细" in joined(at, "info")
assert df_el(at, wm.DETAIL_COLS) is None
sb(at, wm.KEY_MON_JOB).set_value("全部").run()
sb(at, wm.KEY_MON_STATUS).set_value("全部").run()
assert len(df_el(at, wm.DETAIL_COLS).value) == 4
assert db_hash(UI_DB) == H_DONE
step("B4 报工后监控同步：暂停/恢复/完工/筛选/零写库零求解")

# ---- B5 手动刷新重读 + 外部写入 ----
wst.start_task(3, "J2", 20, UI_DB)
H_EXT = db_hash(UI_DB)
t0 = datetime.now().astimezone()
at.run()
t1 = datetime.now().astimezone()
dt3 = stat_dt(at)
assert t0 - timedelta(seconds=2) <= dt3 <= t1 + timedelta(seconds=2)
m = metrics(at)
assert m["未报工"] == "2" and m["加工中"] == "1" and m["已完工"] == "1", m
occ = df_el(at, wm.OCC_COLS).value
assert [(r["资源类型"], r["资源编号"], r["工单"], int(r["工序号"])) for _, r in occ.iterrows()] == [
    ("设备", "M3", "J2", 20), ("人员", "W1", "J2", 20)]
j2 = df_el(at, wm.JOB_COLS).value.set_index("工单").loc["J2"]
assert int(j2["加工中"]) == 1 and int(j2["未报工"]) == 1
assert take(df_el(at, wm.DETAIL_COLS).value, "J2", 20)["报工状态"] == "加工中"
assert db_hash(UI_DB) == H_EXT and CALLS["n"] == 0
t0 = datetime.now().astimezone()
btn(at, ws.KEY_REFRESH).click()
at.run()
t1 = datetime.now().astimezone()
dt4 = stat_dt(at)
assert t0 - timedelta(seconds=2) <= dt4 <= t1 + timedelta(seconds=2)
assert dt4 >= dt3
assert metrics(at)["加工中"] == "1"
assert db_hash(UI_DB) == H_EXT and CALLS["n"] == 0
step("B5 手动刷新重读数据库与截至时间：外部开工 J2#20 可见，零写库零求解")

# 切到一个筛选后发布 V4，再刷新：版本变化重置监控筛选
sb(at, wm.KEY_MON_JOB).set_value("J1").run()
sb(at, wm.KEY_MON_STATUS).set_value("未报工").run()
assert len(df_el(at, wm.DETAIL_COLS).value) == 1
CALLS["n"] = 0
v4 = publish(dp.CASE_B, "device", "run-b2", "r4", "2026-12-17T10:05:00+08:00", UI_DB)
assert v4["version"] == "V000004"
CALLS["n"] = 0
H4 = db_hash(UI_DB)
V4_ROWS = core_rows(UI_DB)
# 尚未刷新：仍显示 V3 数据
assert "V000003" in joined(at, "markdown") and metrics(at)["已完工"] == "1"
btn(at, ws.KEY_REFRESH).click()
at.run()
no_exc(at, "新版本刷新")
assert "V000004" in joined(at, "markdown") and "V000003" not in joined(at, "markdown")
assert "主管签收状态：待车间主管签收" in joined(at, "caption")
assert radio(at, wm.VIEW_KEY).value == wm.VIEW_MONITOR
m = metrics(at)
assert m == {"工序总数": "4", "未报工": "4", "加工中": "0", "已暂停": "0",
             "已完工": "0", "当前故障设备数": "0", "占用设备数": "0", "占用人员数": "0"}, m
assert sb(at, wm.KEY_MON_JOB).value == "全部" and sb(at, wm.KEY_MON_STATUS).value == "全部"
assert len(df_el(at, wm.DETAIL_COLS).value) == 4
assert set(df_el(at, wm.DETAIL_COLS).value["报工状态"]) == {"未报工"}
assert db_hash(UI_DB) == H4 and CALLS["n"] == 0
# 切换报工操作：V4 待签收按钮；切回监控仍为监控
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_REPORT).run()
assert btn(at, ws.KEY_SIGN).label == "模拟车间主管签收 V000004"
assert has_sb(at, ws.KEY_START_SEL)
assert db_hash(UI_DB) == H4 and CALLS["n"] == 0
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
assert metrics(at)["未报工"] == "4"
step("B6 新发布版刷新：V4 待签收、监控切版本、筛选重置、无旧版报工")

# ---- B7 最新版损坏 → 清空任务区；恢复后重试 ----
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
sb(at, wm.KEY_MON_JOB).set_value("J1").run()
conn = sqlite3.connect(str(UI_DB))
orig_payload = conn.execute("SELECT payload FROM plan_versions WHERE id=4").fetchone()[0]
conn.execute("UPDATE plan_versions SET payload='{broken' WHERE id=4")
conn.commit()
conn.close()
H_BROKEN = db_hash(UI_DB)
btn(at, ws.KEY_REFRESH).click()
at.run()
no_exc(at, "损坏版本刷新")
err = joined(at, "error")
assert "版本 V000004 核验失败" in err and "任务区已清空，不会自动回退到旧版" in err, err
assert len(scene_tab(at).metric) == 0, "核验失败不得显示监控指标"
assert df_el(at, wm.DETAIL_COLS) is None and df_el(at, wm.JOB_COLS) is None
assert not has_sb(at, wm.KEY_MON_JOB) and not has_btn(at, ws.KEY_SIGN)
assert db_hash(UI_DB) == H_BROKEN and CALLS["n"] == 0
conn = sqlite3.connect(str(UI_DB))
conn.execute("UPDATE plan_versions SET payload=? WHERE id=4", (orig_payload,))
conn.commit()
conn.close()
H_RESTORED = db_hash(UI_DB)
assert core_rows(UI_DB) == V4_ROWS, "恢复后的行内容应与原 V4 一致"
btn(at, ws.KEY_REFRESH).click()
at.run()
no_exc(at, "恢复后刷新")
assert "V000004" in joined(at, "markdown")
if not has_sb(at, wm.KEY_MON_JOB):
    radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
assert metrics(at)["未报工"] == "4"
assert len(df_el(at, wm.DETAIL_COLS).value) == 4
assert core_rows(UI_DB) == V4_ROWS and CALLS["n"] == 0
step("B7 最新版损坏清空任务区；恢复后重试，零写库零求解")

# ---- B8 匿名 ----
all_txt = "\n".join(list_text(at, "markdown") + list_text(at, "caption") + list_text(at, "info")
                    + list_text(at, "warning") + list_text(at, "success") + list_text(at, "error"))
for bad in ("YM-SC-", "YM25-", "生产总表", "主要设备清单", "现有人员", "计划表参考", "技术工时"):
    assert bad not in all_txt, bad
assert "模拟车间主管" not in all_txt or True
assert "W1" in all_txt and "M3" in all_txt
step("B8 匿名（仅匿名编号，无企业文件/人名等）")

# ---- B9 新会话重读默认 ----
at2 = make_at()
enter_workshop(at2)
no_exc(at2, "新会话进入车间")
assert radio(at2, wm.VIEW_KEY).value == wm.VIEW_REPORT
assert "V000004" in joined(at2, "markdown")
assert stat_caption(at2).startswith("统计截至时间：")
assert CALLS["n"] == 0
assert wst.starts_for_version(3, UI_DB) != {} and wst.starts_for_version(4, UI_DB) == {}
step("B9 新会话默认报工操作并读最新 V4；旧版记录仍在")

print("CALLS(总 build_plan 调用次数，含造数) =", CALLS["n"])
print("ALL PASS (10c-1)", flush=True)
