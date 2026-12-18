# -*- coding: utf-8 -*-
"""10a 回归：已发布计划与车间执行任务衔接（独立临时 SQLite，零求解、零写入）。"""
import hashlib
import shutil
import sqlite3
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

import decision_panel as dp
import plan_compare as pc
import plan_history as hp
import plan_store as ps
import schedule_page as sp
import workshop_tasks as ws
from streamlit.testing.v1 import AppTest

OUT = ROOT / ".tmp" / "tools" / "out10a"
OUT.mkdir(parents=True, exist_ok=True)


def fresh_db(name):
    p = OUT / name
    if p.exists():
        p.unlink()
    return p


TMPDB = fresh_db("plans_10a.sqlite3")
ps.DB_PATH = TMPDB

CALLS = {"n": 0}
_orig_build = pc.build_plan


def counted(*args, **kwargs):
    CALLS["n"] += 1
    return _orig_build(*args, **kwargs)


pc.build_plan = counted

CASE_A, CASE_B = dp.CASE_A, dp.CASE_B


def publish_a(db, run_id, reason, now, kind="worker"):
    out = dp.run_compare(CASE_A)
    row = next(r for r in out["rows"] if r["kind"] == kind and r["usable"])
    ps.publish_version(case_code="A", case_label=CASE_A, run_id=run_id,
                       row=row, base=out["base"], reason=reason,
                       db_path=db, now=now)
    return out


def publish_b(db, run_id, reason, now):
    out = dp.run_compare(CASE_B)
    row = next(r for r in out["rows"] if r["kind"] == "device" and r["usable"])
    ps.publish_version(case_code="B", case_label=CASE_B, run_id=run_id,
                       row=row, base=out["base"], reason=reason,
                       db_path=db, now=now)
    return out


def publish_a_base(db, run_id, reason, now):
    out = dp.run_compare(CASE_A)
    base_r = dp.base_row(out["base"])
    ps.publish_version(case_code="A", case_label=CASE_A, run_id=run_id,
                       row=base_r, base=out["base"], reason=reason,
                       db_path=db, now=now)
    return out


def dump_db(db):
    conn = sqlite3.connect(str(db))
    rows = conn.execute(
        "SELECT id, case_code, plan_kind, plan_name, published_at, sign_state,"
        " prev_version_id, payload FROM plan_versions ORDER BY id").fetchall()
    conn.close()
    return rows


def db_hash(db):
    return hashlib.sha256(Path(db).read_bytes()).hexdigest()


def make_at():
    at = AppTest.from_file(str(HERE / "app.py"), default_timeout=600)
    at.run()
    return at


def no_exc(at, tag):
    assert not at.exception, (tag, [e.value for e in at.exception])


def sget(at, key):
    try:
        return at.session_state[key]
    except (KeyError, AttributeError):
        return None


def radio(at, key):
    return next(r for r in at.radio if r.key == key)


def sb(at, key):
    return next(s for s in at.selectbox if s.key == key)


def btn(at, key):
    return next(b for b in at.button if b.key == key)


def has_btn(at, key):
    return any(b.key == key for b in at.button)


def scene_tab(at):
    return at.tabs[-1]


def all_text(at):
    t = scene_tab(at)
    parts = []
    for group in (t.markdown, t.caption, t.error, t.info, t.success, t.warning):
        parts.extend(e.value for e in group if isinstance(e.value, str))
    return "\n".join(parts)


def df_with_cols(at, cols):
    for d in scene_tab(at).dataframe:
        v = d.value
        if list(v.columns) == list(cols):
            return v
    return None


def enter_workshop(at):
    radio(at, "sch_scene").set_value(ws.SCENE_WORKSHOP)
    at.run()
    no_exc(at, "切到车间任务")


def task_row(df, job, seq):
    hit = df[(df["工单"] == job) & (df["工序号"].astype(int) == int(seq))]
    assert len(hit) == 1, (job, seq)
    return hit.iloc[0]


def check_task_table(at, version, case_code, plan_name, j1_20, j2_20):
    txt = all_text(at)
    assert "合成案例 · 车间任务" in txt, txt
    assert "最新发布版" in txt and version in txt, txt
    assert f"工况：{case_code}" in txt and f"方案：{plan_name}" in txt, txt
    assert "发布时间：" in txt and "主管签收状态：待车间主管签收" in txt, txt
    assert "待主管签收，仅供核对" in txt, txt
    assert "计划状态按发布快照的事件时刻推算，实际进度待报工" in txt, txt
    df = df_with_cols(at, ws.DISPLAY_COLS)
    assert df is not None and len(df) == 4, None if df is None else df.to_string()
    assert set(df["版本号"]) == {version}
    assert df["工序号"].dtype.kind in "iu" and int(df["工序号"].min()) == 10
    assert df[["工单", "工序号"]].astype(str).duplicated().sum() == 0
    assert int((df["冻结"] == "冻结").sum()) == 2
    assert set(df["计划状态"]) == {"已完成", "进行中", "待开工"}
    assert int((df["计划状态"] == "已完成").sum()) == 1
    assert int((df["计划状态"] == "进行中").sum()) == 1
    assert int((df["计划状态"] == "待开工").sum()) == 2
    r1 = task_row(df, "J1", 10)
    r2 = task_row(df, "J2", 10)
    assert r1["计划状态"] == "已完成" and r1["冻结"] == "冻结", r1
    assert r2["计划状态"] == "进行中" and r2["冻结"] == "冻结", r2
    a = task_row(df, "J1", 20)
    b = task_row(df, "J2", 20)
    for row, exp in ((a, j1_20), (b, j2_20)):
        mach, wrk, st, en = exp
        assert row["设备"] == mach and row["计划人员"] == wrk, (row.to_dict(), exp)
        assert row["计划开始"] == st and row["计划结束"] == en, (row.to_dict(), exp)
        assert row["计划状态"] == "待开工", row.to_dict()
        assert row["冻结"] == "", row.to_dict()
    assert int(a["计划工时（分钟）"]) == 60 and int(b["计划工时（分钟）"]) == 90
    # 按计划开始分钟排序
    mins = [
        (int(str(t)[:2]) - 8) * 60 + int(str(t)[3:]) if int(str(t)[:2]) >= 8
        else (int(str(t)[:2]) + 16) * 60 + int(str(t)[3:])
        for t in df["计划开始"]
    ]
    assert mins == sorted(mins), (list(df["计划开始"]), mins)
    return df


# ================================================================ 0 真实发布三版
publish_a(TMPDB, "run-a1", "A 首次借人员", "2026-12-17T20:00:00+08:00")
publish_b(TMPDB, "run-b1", "B 首次借设备", "2026-12-17T20:05:00+08:00")
publish_a_base(TMPDB, "run-a2", "A 重新对比后发布原计划", "2026-12-17T20:10:00+08:00")
DB_MAIN = dump_db(TMPDB)
assert [r[0] for r in DB_MAIN] == [1, 2, 3]
assert [r[2] for r in DB_MAIN] == ["worker", "device", "base"]
assert all(r[5] == "待签收" for r in DB_MAIN)
print("[0] 三版准备 OK")

# ================================================================ A 纯函数与标识
ok, info1, err = hp.load_and_verify(1, TMPDB)
assert ok and info1 and not err, err
plan1 = info1["plan"]
ops = sp.op_table(plan1)
df1, probs = ws.build_tasks(plan1, 1, ops=ops)
assert not probs and len(df1) == 4 and len(ops) == 4, probs
assert list(df1.columns) == ws.TASK_COLS
assert df1["版本ID"].dtype.kind in "iu" and df1["工序号"].dtype.kind in "iu"
assert set(df1["版本ID"]) == {1}
assert df1["版本号"].iloc[0] == "V000001"
ids = [ws.row_identity(r) for _, r in df1.iterrows()]
assert len(set(ids)) == 4 and all(isinstance(v, int) and isinstance(j, str) and isinstance(s, int)
                                 for v, j, s in ids), ids
assert all(ws.make_identity(1, "J1", 20) == (1, "J1", 20) for _ in [0])
hit = ws.find_task(df1, 1, "J2", 20)
assert len(hit) == 1 and hit.iloc[0]["设备"] == "M3" and hit.iloc[0]["计划人员"] == "W1"
# 筛选与重排后仍可按原标识定位
picked = ws.filter_tasks(df1, "W3", "M3", "待开工")
assert len(picked) == 1 and ws.row_identity(picked.iloc[0]) == (1, "J1", 20)
shuffled = df1.sort_values(["工单", "工序号"], ascending=[False, False]).reset_index(drop=True)
assert len(ws.find_task(shuffled, 1, "J1", 20)) == 1
# 原始起止分钟保留为整数
assert set(df1.columns) >= {"开始分钟", "结束分钟"}
assert df1["开始分钟"].dtype.kind in "iu" and df1["结束分钟"].dtype.kind in "iu"
# 其它版本
for vid, mach, wrk in ((2, "M4", "W1"), (3, "M3", "W1")):
    ok2, info2, err2 = hp.load_and_verify(vid, TMPDB)
    assert ok2 and info2 and not err2, (vid, err2)
    dfv, pv = ws.build_tasks(info2["plan"], vid, ops=sp.op_table(info2["plan"]))
    assert not pv and len(dfv) == 4
    row = task_row(dfv, "J1", 20)
    assert row["设备"] == mach and row["计划人员"] == wrk, (vid, row.to_dict())
# V3 组合筛选
ok3, info3, err3 = hp.load_and_verify(3, TMPDB)
df3, p3 = ws.build_tasks(info3["plan"], 3, ops=sp.op_table(info3["plan"]))
assert not p3
assert len(ws.filter_tasks(df3, "W1", "M3", "待开工")) == 2
assert len(ws.filter_tasks(df3, "W2", "M3", "待开工")) == 0
assert len(ws.filter_tasks(df3, "全部", "全部", "已完成")) == 1
# 标识重复时提示异常并停表
dup_ops = pd.concat([ops, ops.iloc[[0]]], ignore_index=True)
dfd, pd_probs = ws.build_tasks(plan1, 1, ops=dup_ops)
assert len(pd_probs) == 1 and "重复" in pd_probs[0] and "J1" in pd_probs[0], pd_probs
assert len(dfd) == 0
print("[A] 纯函数/稳定标识/组合筛选/重复拦截 OK")

# ================================================================ B 空库
EMPTYDB = fresh_db("plans_10a_empty.sqlite3")
ps.DB_PATH = EMPTYDB
before = CALLS["n"]
at0 = make_at()
no_exc(at0, "空库首屏")
enter_workshop(at0)
txt = all_text(at0)
assert "合成案例 · 车间任务" in txt and "先到“方案对比”完成一次对比并发布" in txt, txt
assert df_with_cols(at0, ws.DISPLAY_COLS) is None
assert CALLS["n"] == before
print("[B] 空库提示 OK")

# ================================================================ C 逐版发布 + 车间刷新
TMP2 = fresh_db("plans_10a_seq.sqlite3")
ps.DB_PATH = TMP2
publish_a(TMP2, "run-a1", "A 首次借人员", "2026-12-17T20:00:00+08:00")
at1 = make_at()
no_exc(at1, "V1 后新会话")
r = radio(at1, "sch_scene")
assert r.value == "备用设备调配"
assert r.options == ["备用设备调配", "人员调配", "方案对比", "已发布计划", "车间任务"], r.options
enter_workshop(at1)
df = check_task_table(at1, "V000001", "A", "仅借人员",
                      ("M3", "W3", "11:00", "12:00"), ("M3", "W1", "12:00", "13:30"))
assert list(sb(at1, ws.KEY_PERSON).options) == ["全部", "W1", "W2", "W3"], sb(at1, ws.KEY_PERSON).options
assert list(sb(at1, ws.KEY_MACHINE).options) == ["全部", "M1", "M2", "M3"], sb(at1, ws.KEY_MACHINE).options
assert list(sb(at1, ws.KEY_STATUS).options) == ["全部", "已完成", "进行中", "待开工"]
assert sb(at1, ws.KEY_PERSON).value == "全部"
assert "筛选命中 4 行 / 全版共 4 个任务" in all_text(at1)
# 计划员本会话当前计划加载时为 V1；此刻库内最新也是 V1，无版本差异提示
assert "与车间采用的最新发布版" not in all_text(at1)

# 在 V1 筛选 W3 → 1 行
sb(at1, ws.KEY_PERSON).set_value("W3")
at1.run()
no_exc(at1, "V1 筛选 W3")
df = df_with_cols(at1, ws.DISPLAY_COLS)
assert df is not None and len(df) == 1 and df.iloc[0]["工单"] == "J1"
assert "筛选命中 1 行 / 全版共 4 个任务" in all_text(at1)

# 另一会话发布 V2；原车间页刷新 → 新版全部 4 行，筛选自动重置
c_before = CALLS["n"]
publish_b(TMP2, "run-b1", "B 首次借设备", "2026-12-17T20:05:00+08:00")
c_after_pub = CALLS["n"]
h_before = db_hash(TMP2)
btn(at1, ws.KEY_REFRESH).click()
at1.run()
no_exc(at1, "V2 刷新")
check_task_table(at1, "V000002", "B", "仅借设备",
                 ("M4", "W1", "11:00", "12:00"), ("M3", "W1", "13:00", "14:30"))
assert CALLS["n"] == c_after_pub, (c_before, c_after_pub, CALLS["n"])
assert db_hash(TMP2) == h_before
assert sb(at1, ws.KEY_PERSON).value == "全部"
assert sb(at1, ws.KEY_MACHINE).value == "全部" and sb(at1, ws.KEY_STATUS).value == "全部"

# 发布 V3；刷新 → V3；此时计划员本会话当前仍是启动时的 V1 → 版本差异提示
publish_a_base(TMP2, "run-a2", "A 重新对比后发布原计划", "2026-12-17T20:10:00+08:00")
c_after_pub = CALLS["n"]
h_before = db_hash(TMP2)
btn(at1, ws.KEY_REFRESH).click()
at1.run()
no_exc(at1, "V3 刷新")
check_task_table(at1, "V000003", "A", "原计划",
                 ("M3", "W1", "12:00", "13:00"), ("M3", "W1", "13:00", "14:30"))
assert CALLS["n"] == c_after_pub and db_hash(TMP2) == h_before
txt = all_text(at1)
assert "本会话“已发布计划”的当前计划为 V000001" in txt and "最新发布版 V000003 不同" in txt, txt

# 组合筛选：W1+M3+待开工 → 2 行；W2+M3+待开工 → 0 行提示
sb(at1, ws.KEY_MACHINE).set_value("M3")
at1.run()
no_exc(at1, "筛选 M3")
sb(at1, ws.KEY_STATUS).set_value("待开工")
at1.run()
no_exc(at1, "筛选 待开工")
df = df_with_cols(at1, ws.DISPLAY_COLS)
assert df is not None and len(df) == 2 and set(df["工单"]) == {"J1", "J2"}, df
assert "筛选命中 2 行 / 全版共 4 个任务" in all_text(at1)
sb(at1, ws.KEY_PERSON).set_value("W2")
at1.run()
no_exc(at1, "筛选 W2 空结果")
assert df_with_cols(at1, ws.DISPLAY_COLS) is None
txt = all_text(at1)
assert "筛选命中 0 行 / 全版共 4 个任务" in txt and "当前筛选条件下没有任务" in txt, txt
# 重复刷新/筛选/切页期间零求解零写入
h_before = db_hash(TMP2)
c_before = CALLS["n"]
for _ in range(3):
    btn(at1, ws.KEY_REFRESH).click()
    at1.run()
    no_exc(at1, "重复刷新")
radio(at1, "sch_scene").set_value("备用设备调配")
at1.run()
no_exc(at1, "切去备用设备调配")
enter_workshop(at1)
assert CALLS["n"] == c_before and db_hash(TMP2) == h_before
# 回到全部筛选
sb(at1, ws.KEY_PERSON).set_value("全部")
at1.run()
sb(at1, ws.KEY_MACHINE).set_value("全部")
at1.run()
sb(at1, ws.KEY_STATUS).set_value("全部")
at1.run()
no_exc(at1, "筛选恢复全部")
df = df_with_cols(at1, ws.DISPLAY_COLS)
assert df is not None and len(df) == 4
print("[C] 三版刷新/筛选重置/组合筛选/空结果/零求解零写入 OK")

# ================================================================ D 另一新会话：恢复 V1，车间仍用 V3
at2 = make_at()
no_exc(at2, "新会话 at2")
# 进入历史，恢复 V1
radio(at2, "sch_scene").set_value(hp.SCENE_HISTORY)
at2.run()
no_exc(at2, "at2 已发布计划")
assert sget(at2, hp.SS_CUR_ID) == 3
sb(at2, hp.SS_VIEW_W).set_value("V000001")
at2.run()
no_exc(at2, "at2 查看 V1")
assert has_btn(at2, hp.BTN_RESTORE)
h_before = db_hash(TMP2)
c_before = CALLS["n"]
btn(at2, hp.BTN_RESTORE).click()
at2.run()
no_exc(at2, "at2 恢复 V1")
assert sget(at2, hp.SS_CUR_ID) == 1
enter_workshop(at2)
check_task_table(at2, "V000003", "A", "原计划",
                 ("M3", "W1", "12:00", "13:00"), ("M3", "W1", "13:00", "14:30"))
txt = all_text(at2)
assert "当前计划为 V000001" in txt and "最新发布版 V000003" in txt, txt
assert sget(at2, hp.SS_CUR_ID) == 1
# 返回已发布计划：当前仍 V1 且仍显示 V1 详情
radio(at2, "sch_scene").set_value(hp.SCENE_HISTORY)
at2.run()
no_exc(at2, "at2 返回已发布计划")
assert sget(at2, hp.SS_CUR_ID) == 1
assert "版本 V000001" in all_text(at2)
assert CALLS["n"] == c_before and db_hash(TMP2) == h_before
print("[D] 计划员恢复 V1 后车间仍显示 V3、当前计划保持 V1、零求解零写入 OK")

# ================================================================ E 最新版损坏：无旧任务残留、不回退
BAD = fresh_db("plans_10a_bad.sqlite3")
shutil.copyfile(TMPDB, BAD)
conn = sqlite3.connect(str(BAD))
row = conn.execute("SELECT payload FROM plan_versions WHERE id=3").fetchone()
import json
payload = json.loads(row[0])
for op in payload["frozen_rows"]:
    if op["job"] == "J1" and int(op["seq"]) == 10:
        op["machine"] = "M9"
conn.execute("UPDATE plan_versions SET payload=? WHERE id=3", (json.dumps(payload, ensure_ascii=False),))
conn.commit()
conn.close()
ps.DB_PATH = BAD
bad_before = db_hash(BAD)
atb = make_at()
no_exc(atb, "损坏库首屏")
enter_workshop(atb)
txt = all_text(atb)
assert "合成案例 · 车间任务" in txt and "V000003" in txt and "核验失败" in txt, txt
assert "不会自动回退到旧版" in txt, txt
assert df_with_cols(atb, ws.DISPLAY_COLS) is None, "最新版核验失败时不应残留旧任务"
assert db_hash(BAD) == bad_before
# 其它历史版本仍可读取核验
ok2, _, err2 = hp.load_and_verify(2, BAD)
assert ok2, err2
print("[E] 最新版冻结行被改动：显示版本号与原因、无任务残留、不回退、其它历史可读 OK")

# 正文损坏（非法 JSON）
BAD2 = fresh_db("plans_10a_badjson.sqlite3")
shutil.copyfile(TMPDB, BAD2)
conn = sqlite3.connect(str(BAD2))
conn.execute("UPDATE plan_versions SET payload=? WHERE id=3", ("{broken",))
conn.commit()
conn.close()
ps.DB_PATH = BAD2
atb2 = make_at()
no_exc(atb2, "非法 JSON 首屏")
enter_workshop(atb2)
txt = all_text(atb2)
assert "V000003" in txt and "核验失败" in txt, txt
assert df_with_cols(atb2, ws.DISPLAY_COLS) is None
print("[E2] 最新版正文损坏：提示版本号与原因、无任务表 OK")

ps.DB_PATH = TMPDB
print("ALL PASS 10a")
