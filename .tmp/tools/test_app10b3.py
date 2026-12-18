# -*- coding: utf-8 -*-
"""10b-3 回归：设备故障 / 其他暂停、累计已做件数、恢复确认、暂停期间占用与完工联动。

独立临时 SQLite；造数求解单独计数，报工/暂停/恢复阶段零求解。
"""
import hashlib
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

import decision_panel as dp
import plan_compare as pc
import plan_store as ps
import workshop_store as wst
import workshop_tasks as ws
from streamlit.testing.v1 import AppTest

OUT = ROOT / ".tmp" / "tools" / "out10b3"
OUT.mkdir(parents=True, exist_ok=True)

CALLS = {"n": 0}
_orig_build = pc.build_plan


def counted(*args, **kwargs):
    CALLS["n"] += 1
    return _orig_build(*args, **kwargs)


pc.build_plan = counted

CASE_A, CASE_B = dp.CASE_A, dp.CASE_B


# ---------------------------------------------------------------- 工具

def fresh_db(name):
    p = OUT / name
    if p.exists():
        p.unlink()
    return p


def publish_a(db, run_id, reason, now, kind="worker"):
    out = dp.run_compare(CASE_A)
    row = next(r for r in out["rows"] if r["kind"] == kind and r["usable"])
    return ps.publish_version(
        case_code="A", case_label=CASE_A, run_id=run_id, row=row, base=out["base"],
        reason=reason, db_path=db, now=now)


def publish_b(db, run_id, reason, now):
    out = dp.run_compare(CASE_B)
    row = next(r for r in out["rows"] if r["kind"] == "device" and r["usable"])
    return ps.publish_version(
        case_code="B", case_label=CASE_B, run_id=run_id, row=row, base=out["base"],
        reason=reason, db_path=db, now=now)


def publish_a_base(db, run_id, reason, now):
    out = dp.run_compare(CASE_A)
    row = dp.base_row(out["base"])
    return ps.publish_version(
        case_code="A", case_label=CASE_A, run_id=run_id, row=row, base=out["base"],
        reason=reason, db_path=db, now=now)


def tables(db):
    conn = sqlite3.connect(str(db))
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
    finally:
        conn.close()
    return {r[0] for r in rows if r[0] != "sqlite_sequence"}


def count_rows(db, table):
    conn = sqlite3.connect(str(db))
    try:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()
    return int(n)


def core_rows(db):
    conn = sqlite3.connect(str(db))
    try:
        rows = conn.execute(
            "SELECT id, case_code, case_label, run_id, plan_kind, plan_name, published_at,"
            " role, reason, prev_version_id, payload FROM plan_versions ORDER BY id").fetchall()
    finally:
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


def has_sb(at, key):
    return any(s.key == key for s in at.selectbox)


def btn(at, key):
    return next(b for b in at.button if b.key == key)


def has_btn(at, key):
    return any(b.key == key for b in at.button)


def ti(at, key):
    return next(t for t in at.text_input if t.key == key)


def has_ti(at, key):
    return any(t.key == key for t in at.text_input)


def cb(at, key):
    return next(c for c in at.checkbox if c.key == key)


def has_cb(at, key):
    return any(c.key == key for c in at.checkbox)


def scene_tab(at):
    return at.tabs[-1]


def all_text(at):
    t = scene_tab(at)
    parts = []
    for group in (t.markdown, t.caption, t.error, t.info, t.success, t.warning):
        parts.extend(e.value for e in group if isinstance(e.value, str))
    return "\n".join(parts)


def success_text(at):
    return "\n".join(e.value for e in scene_tab(at).success if isinstance(e.value, str))


def error_text(at):
    return "\n".join(e.value for e in scene_tab(at).error if isinstance(e.value, str))


def info_text(at):
    return "\n".join(e.value for e in scene_tab(at).info if isinstance(e.value, str))


def df_with_cols(at, cols):
    for d in scene_tab(at).dataframe:
        v = d.value
        if list(v.columns) == list(cols):
            return v
    return None


def enter_workshop(at):
    radio(at, "sch_scene").set_value(ws.SCENE_WORKSHOP).run()


def task_row(df, job, seq):
    hit = df[(df["工单"].astype(str) == str(job)) & (df["工序号"].astype(int) == int(seq))]
    assert len(hit) == 1, (job, seq)
    return hit.iloc[0]


def aware(s):
    d = datetime.fromisoformat(str(s))
    assert d.tzinfo is not None, s
    return d


def expect_error(fn, *fragments):
    try:
        fn()
    except wst.WorkshopError as exc:
        msg = str(exc)
        for f in fragments:
            assert f in msg, (f, msg)
        return msg
    raise AssertionError(f"应抛出 WorkshopError（含 {fragments}）")


def assert_between(ts, t0, t1):
    d = aware(ts)
    assert t0 - timedelta(seconds=3) <= d <= t1 + timedelta(seconds=3), (ts, t0, t1)


def set_pause_form(at, reason, qty):
    if reason is not None:
        sb(at, ws.KEY_PAUSE_REASON).set_value(reason)
    if qty is not None:
        ti(at, ws.KEY_PAUSE_QTY).set_value(qty)
    at.run()
    no_exc(at, "填暂停表单")


def click_pause(at, tag):
    t0 = datetime.now().astimezone()
    btn(at, ws.KEY_PAUSE_BTN).click()
    at.run()
    t1 = datetime.now().astimezone()
    no_exc(at, tag)
    return t0, t1


def click_resume(at, tag):
    t0 = datetime.now().astimezone()
    btn(at, ws.KEY_RESUME_BTN).click()
    at.run()
    t1 = datetime.now().astimezone()
    no_exc(at, tag)
    return t0, t1


def click_done(at, tag):
    t0 = datetime.now().astimezone()
    btn(at, ws.KEY_DONE_BTN).click()
    at.run()
    t1 = datetime.now().astimezone()
    no_exc(at, tag)
    return t0, t1


# ================================================================ A 接口层：A 原计划（J1#20、J2#20 共用 M3/W1）
API = fresh_db("plans_10b3_api.sqlite3")
ps.DB_PATH = API
CALLS["n"] = 0
r1 = publish_a_base(API, "run-api-1", "A 原计划", "2026-12-17T08:00:00+08:00")
API_GEN = CALLS["n"]
assert r1["version"] == "V000001", r1
assert tables(API) == {"plan_versions"}, tables(API)
CORE_API = core_rows(API)
CALLS["n"] = 0

# 未签收：暂停/恢复接口均拒绝，且不建任何业务表
expect_error(lambda: wst.pause_task(1, "J1", 20, "设备故障", 1, None, db_path=API),
             "尚未签收", "V000001", "再暂停")
expect_error(lambda: wst.resume_task(1, "J1", 20, 1, True, db_path=API),
             "尚未签收", "V000001", "再恢复")
assert tables(API) == {"plan_versions"}, tables(API)
assert wst.pauses_for_version(1, API) == []

so = wst.signoff_version(1, API, now="2026-12-17T11:00:00+08:00")
assert so["duplicate"] is False

# 未开工 / 虚构任务（未建暂停表）
expect_error(lambda: wst.pause_task(1, "J1", 20, "设备故障", 1, None, db_path=API),
             "尚未开工", "请先确认开工")
expect_error(lambda: wst.pause_task(1, "J9", 99, "设备故障", 1, None, db_path=API),
             "任务不存在", "J9", "99")
expect_error(lambda: wst.resume_task(1, "J1", 20, 1, True, db_path=API),
             "尚未开工", "不能恢复")
assert "task_pauses" not in tables(API), "校验失败不得建暂停表"
assert wst.pauses_for_version(1, API) == []

# 12:00 开工 J1#20：A 原计划人员 W1、设备 M3
st1 = wst.start_task(1, "J1", 20, API, now="2026-12-17T12:00:00+08:00")
assert st1["worker"] == "W1" and st1["machine"] == "M3" and st1["started_at"] == "2026-12-17T12:00:00+08:00", st1

# 原因 / 数量 / 时间校验：全部拦截且不写入
expect_error(lambda: wst.pause_task(1, "J1", 20, "", None, None, db_path=API,
                                    now="2026-12-17T12:10:00+08:00"), "暂停原因必选")
expect_error(lambda: wst.pause_task(1, "J1", 20, "断电", None, None, db_path=API,
                                    now="2026-12-17T12:10:00+08:00"), "暂停原因无效", "断电")
expect_error(lambda: wst.pause_task(1, "J1", 20, "设备故障", "-1", None, db_path=API,
                                    now="2026-12-17T12:10:00+08:00"), "暂停时累计已做件数", "负数")
expect_error(lambda: wst.pause_task(1, "J1", 20, "设备故障", "1.5", None, db_path=API,
                                    now="2026-12-17T12:10:00+08:00"), "不接受小数")
expect_error(lambda: wst.pause_task(1, "J1", 20, "设备故障", 1, None, db_path=API,
                                    now="2026-12-17T11:59:00+08:00"), "早于已记录的实际开工时间")
expect_error(lambda: wst.pause_task(1, "J1", 20, "设备故障", 1, None, db_path=API,
                                    now="2026-12-17T12:10:00"), "必须带时区信息")
assert "task_pauses" not in tables(API), "校验失败不得建表"
assert wst.pauses_for_version(1, API) == []

# 12:10 设备故障暂停（累计已做 1 件）
p1 = wst.pause_task(1, "J1", 20, "设备故障", 1, None, db_path=API, now="2026-12-17T12:10:00+08:00")
assert p1["duplicate"] is False and p1["pause_id"] == 1, p1
assert p1["version"] == "V000001" and p1["job"] == "J1" and p1["seq"] == 20
assert p1["reason"] == "设备故障" and p1["paused_at"] == "2026-12-17T12:10:00+08:00"
assert p1["done_qty"] == 1 and p1["resumed_at"] is None and p1["fault_confirm"] is None
assert p1["worker"] == "W1" and p1["machine"] == "M3", "人员设备取自开工记录"
assert count_rows(API, "task_pauses") == 1
pauses = wst.pauses_for_version(1, API)
assert len(pauses) == 1 and pauses[0]["pause_id"] == 1 and pauses[0]["resumed_at"] is None

# 部分唯一索引：同一任务不得有第二条未恢复的暂停（直接插入被 SQLite 拦截）
conn = sqlite3.connect(str(API))
try:
    try:
        conn.execute(
            "INSERT INTO task_pauses (version_id, job, seq, reason, paused_at, done_qty)"
            " VALUES (1,'J1',20,'其他暂停','2026-12-17T12:11:00+08:00',1)")
        conn.commit()
        raise AssertionError("部分唯一索引应拦截第二条未恢复暂停")
    except sqlite3.IntegrityError:
        conn.rollback()
finally:
    conn.close()
assert count_rows(API, "task_pauses") == 1

# 完全重复的暂停（同一 now/原因/已做数）：返回首次记录，不新增
dup1 = wst.pause_task(1, "J1", 20, "设备故障", "1", None, db_path=API, now="2026-12-17T12:10:00+08:00")
assert dup1["duplicate"] is True and dup1["pause_id"] == 1 and dup1["paused_at"] == "2026-12-17T12:10:00+08:00"
assert count_rows(API, "task_pauses") == 1

# 过期提交（页面看到的上一条为“无”）
expect_error(lambda: wst.pause_task(1, "J1", 20, "其他暂停", 1, None, db_path=API,
                                    now="2026-12-17T12:15:00+08:00"),
             "状态已变化", "上一条为“无”")
# 已暂停时再暂停（带正确上一条 ID）
expect_error(lambda: wst.pause_task(1, "J1", 20, "其他暂停", 1, 1, db_path=API,
                                    now="2026-12-17T12:15:00+08:00"),
             "已处于暂停状态", "暂停记录 #1", "不能重复暂停", "请先恢复")

# 暂停期间：直接完工被拦；重复开工返回首次记录；J2#20 提示 M3 + W1 占用
expect_error(lambda: wst.complete_task(1, "J1", 20, 1, 1, 0, db_path=API,
                                       now="2026-12-17T12:12:00+08:00"),
             "当前处于暂停状态", "暂停记录 #1", "设备故障", "不能直接完工", "请先恢复")
assert wst.completions_for_version(1, API) == {}, "暂停中不得生成完工记录"
again = wst.start_task(1, "J1", 20, API, now="2026-12-17T12:12:30+08:00")
assert again["duplicate"] is True and again["started_at"] == "2026-12-17T12:00:00+08:00"
assert wst.starts_for_version(1, API)[("J1", 20)]["started_at"] == "2026-12-17T12:00:00+08:00"
conflict = expect_error(lambda: wst.start_task(1, "J2", 20, API, now="2026-12-17T12:12:40+08:00"),
                        "人机占用冲突", "设备 M3 已被工单 J1 第 20 道占用",
                        "人员 W1 已被工单 J1 第 20 道占用", "需等待占用任务完工释放后再开工 J2 第 20 道")
assert set(wst.starts_for_version(1, API)) == {("J1", 20)}, "J2#20 不得被写入开工记录"
assert wst.active_starts_for_version(1, API).keys() == {("J1", 20)}, "暂停期间仍占用人机"

# 恢复校验：未勾选确认被拦 / 暂停 ID 不存在 / 恢复早于暂停
expect_error(lambda: wst.resume_task(1, "J1", 20, 1, False, db_path=API,
                                     now="2026-12-17T12:15:00+08:00"),
             "设备故障恢复需先勾选确认", wst.FAULT_CONFIRM_TEXT)
expect_error(lambda: wst.resume_task(1, "J1", 20, 2, True, db_path=API,
                                     now="2026-12-17T12:15:00+08:00"),
             "暂停记录 #2", "不存在或不属于", "不能恢复")
expect_error(lambda: wst.resume_task(1, "J1", 20, 1, True, db_path=API,
                                     now="2026-12-17T12:09:00+08:00"),
             "恢复时间", "早于本次暂停时间", "2026-12-17T12:10:00+08:00")
assert wst.pauses_for_version(1, API)[0]["resumed_at"] is None, "失败不得关闭暂停"

# 12:20 勾选确认后恢复：只更新本次记录，原始开工时间不变
rs1 = wst.resume_task(1, "J1", 20, 1, True, db_path=API, now="2026-12-17T12:20:00+08:00")
assert rs1["duplicate"] is False and rs1["pause_id"] == 1, rs1
assert rs1["resumed_at"] == "2026-12-17T12:20:00+08:00"
assert rs1["fault_confirm"] == wst.FAULT_CONFIRM_TEXT
assert rs1["reason"] == "设备故障" and rs1["done_qty"] == 1
assert rs1["worker"] == "W1" and rs1["machine"] == "M3"
assert wst.starts_for_version(1, API)[("J1", 20)]["started_at"] == "2026-12-17T12:00:00+08:00"
assert wst.pauses_for_version(1, API)[0]["resumed_at"] == "2026-12-17T12:20:00+08:00"
assert wst.pauses_for_version(1, API)[0]["fault_confirm"] == wst.FAULT_CONFIRM_TEXT

# 重复恢复（晚到提交）：返回首次恢复记录，不改首次时间
dup_rs = wst.resume_task(1, "J1", 20, 1, True, db_path=API, now="2026-12-17T12:25:00+08:00")
assert dup_rs["duplicate"] is True and dup_rs["resumed_at"] == "2026-12-17T12:20:00+08:00"
assert dup_rs["fault_confirm"] == wst.FAULT_CONFIRM_TEXT and count_rows(API, "task_pauses") == 1

# 12:30 第二次暂停（其他暂停，累计已做 2 件）：校验顺序与累计件数
expect_error(lambda: wst.pause_task(1, "J1", 20, "其他暂停", 2, 1, db_path=API,
                                    now="2026-12-17T12:15:00+08:00"),
             "暂停时间", "早于上次恢复时间", "2026-12-17T12:20:00+08:00", "不能暂停")
expect_error(lambda: wst.pause_task(1, "J1", 20, "其他暂停", 0, 1, db_path=API,
                                    now="2026-12-17T12:30:00+08:00"),
             "暂停时累计已做 0 件低于此前已知累计 1 件", "不能回退")
expect_error(lambda: wst.pause_task(1, "J1", 20, "其他暂停", 2, None, db_path=API,
                                    now="2026-12-17T12:30:00+08:00"),
             "状态已变化", "上一条为“无”")
expect_error(lambda: wst.pause_task(1, "J1", 20, "其他暂停", 2, 9, db_path=API,
                                    now="2026-12-17T12:30:00+08:00"),
             "状态已变化", "#1", "#9")

p2 = wst.pause_task(1, "J1", 20, "其他暂停", "2", 1, db_path=API, now="2026-12-17T12:30:00+08:00")
assert p2["duplicate"] is False and p2["pause_id"] == 2, p2
assert p2["reason"] == "其他暂停" and p2["paused_at"] == "2026-12-17T12:30:00+08:00"
assert p2["done_qty"] == 2 and p2["resumed_at"] is None
assert [p["pause_id"] for p in wst.pauses_for_version(1, API)] == [1, 2]
assert count_rows(API, "task_pauses") == 2, "每次暂停独立一行"
# 第二段重复提交（同一 now）
dup2 = wst.pause_task(1, "J1", 20, "其他暂停", 2, None, db_path=API, now="2026-12-17T12:30:00+08:00")
assert dup2["duplicate"] is True and dup2["pause_id"] == 2
# 期间 J2 仍冲突（暂停仍占用人机）
expect_error(lambda: wst.start_task(1, "J2", 20, API, now="2026-12-17T12:31:00+08:00"),
             "设备 M3 已被工单 J1 第 20 道占用", "人员 W1 已被工单 J1 第 20 道占用")

# 恢复第二段：用第一段 ID 不会误关第二段（返回第一段首次恢复记录）
old_rs = wst.resume_task(1, "J1", 20, 1, True, db_path=API, now="2026-12-17T12:32:00+08:00")
assert old_rs["duplicate"] is True and old_rs["resumed_at"] == "2026-12-17T12:20:00+08:00"
assert wst.pauses_for_version(1, API)[1]["resumed_at"] is None, "第二段暂停不得被第一段请求关闭"
# 其他暂停无需确认；恢复早于暂停时间被拦
expect_error(lambda: wst.resume_task(1, "J1", 20, 2, False, db_path=API,
                                     now="2026-12-17T12:29:00+08:00"),
             "恢复时间", "早于本次暂停时间", "2026-12-17T12:30:00+08:00")
rs2 = wst.resume_task(1, "J1", 20, 2, False, db_path=API, now="2026-12-17T12:35:00+08:00")
assert rs2["duplicate"] is False and rs2["pause_id"] == 2, rs2
assert rs2["resumed_at"] == "2026-12-17T12:35:00+08:00" and rs2["fault_confirm"] is None
assert rs2["reason"] == "其他暂停" and rs2["done_qty"] == 2
assert wst.pauses_for_version(1, API)[0]["resumed_at"] == "2026-12-17T12:20:00+08:00"
assert wst.pauses_for_version(1, API)[0]["fault_confirm"] == wst.FAULT_CONFIRM_TEXT
assert wst.pauses_for_version(1, API)[1]["resumed_at"] == "2026-12-17T12:35:00+08:00"
# 第二段重复恢复
dup_rs2 = wst.resume_task(1, "J1", 20, 2, False, db_path=API, now="2026-12-17T12:40:00+08:00")
assert dup_rs2["duplicate"] is True and dup_rs2["resumed_at"] == "2026-12-17T12:35:00+08:00"
assert count_rows(API, "task_pauses") == 2

# 完工联动：不得早于最后恢复；完成总数不得低于暂停时已知累计 2
expect_error(lambda: wst.complete_task(1, "J1", 20, 3, 2, 1, db_path=API,
                                       now="2026-12-17T12:34:00+08:00"),
             "实际完工时间", "早于最后一次恢复时间", "2026-12-17T12:35:00+08:00")
expect_error(lambda: wst.complete_task(1, "J1", 20, 1, 1, 0, db_path=API,
                                       now="2026-12-17T12:50:00+08:00"),
             "完成总数 1 低于暂停时已累计的 2 件", "不能完工")
assert wst.completions_for_version(1, API) == {}, "完工校验失败不得写入"
comp_rec = wst.complete_task(1, "J1", 20, 3, 2, 1, db_path=API, now="2026-12-17T12:50:00+08:00")
assert comp_rec["duplicate"] is False and comp_rec["completed_at"] == "2026-12-17T12:50:00+08:00"
assert (comp_rec["total"], comp_rec["qualified"], comp_rec["unqualified"]) == (3, 2, 1)
assert comp_rec["worker"] == "W1" and comp_rec["machine"] == "M3"
assert count_rows(API, "task_pauses") == 2, "完工后暂停明细仍保留"
assert count_rows(API, "task_completions") == 1
# 完工后再暂停/恢复被拒
expect_error(lambda: wst.pause_task(1, "J1", 20, "设备故障", 3, None, db_path=API,
                                    now="2026-12-17T12:55:00+08:00"), "已完工", "不能暂停")
expect_error(lambda: wst.resume_task(1, "J1", 20, 2, False, db_path=API,
                                     now="2026-12-17T12:55:00+08:00"), "已完工", "不能恢复")
# 完工释放人机：J2#20 可开工（A 原计划 J2#20 人员 W2？不——J2#20 为 W1/M3）
st2 = wst.start_task(1, "J2", 20, API, now="2026-12-17T12:51:00+08:00")
assert st2["duplicate"] is False and st2["worker"] == "W1" and st2["machine"] == "M3", st2
assert count_rows(API, "task_starts") == 2
assert core_rows(API) == CORE_API, "暂停/恢复/完工不得改写发布 payload"
assert CALLS["n"] == 0, "接口阶段零求解"

# 另一会话发布新版：旧版本暂停/恢复请求被拒，旧数据保留，新版独立
import types
# 用真实回调验证“旧页面绑定旧版本提交”
r2 = publish_a_base(API, "run-api-2", "A 原计划 再发布", "2026-12-17T13:00:00+08:00")
PUB2 = CALLS["n"]
assert r2["version"] == "V000002"
expect_error(lambda: wst.pause_task(1, "J1", 20, "设备故障", 2, None, db_path=API,
                                    now="2026-12-17T13:05:00+08:00"),
             "版本已更新", "V000002", "V000001")
expect_error(lambda: wst.resume_task(1, "J1", 20, 2, True, db_path=API,
                                     now="2026-12-17T13:05:00+08:00"),
             "版本已更新", "V000002", "V000001")
ss_old = {ws.KEY_PAUSE_REASON: "设备故障", ws.KEY_PAUSE_QTY: "2"}
ws._on_pause(ss_old, 1, "J1", 20, None)
assert "版本已更新" in ss_old[ws.SS_ERR] and "V000002" in ss_old[ws.SS_ERR], ss_old
ss_old2 = {ws.KEY_RESUME_CHK: True}
ws._on_resume(ss_old2, 1, "J1", 20, 2)
assert "版本已更新" in ss_old2[ws.SS_ERR] and "V000002" in ss_old2[ws.SS_ERR], ss_old2
assert len(wst.pauses_for_version(1, API)) == 2 and wst.pauses_for_version(2, API) == []
assert len(wst.completions_for_version(1, API)) == 1 and wst.completions_for_version(2, API) == {}
assert count_rows(API, "task_pauses") == 2

# 新版签收后可独立暂停/恢复/完工，与旧版互不影响
wst.signoff_version(2, API, now="2026-12-17T13:10:00+08:00")
stn = wst.start_task(2, "J1", 20, API, now="2026-12-17T13:11:00+08:00")
assert stn["duplicate"] is False and stn["started_at"] == "2026-12-17T13:11:00+08:00"
pn = wst.pause_task(2, "J1", 20, "设备故障", 1, None, db_path=API, now="2026-12-17T13:15:00+08:00")
assert pn["version_id"] == 2 and pn["pause_id"] == 3, pn
rn = wst.resume_task(2, "J1", 20, pn["pause_id"], True, db_path=API, now="2026-12-17T13:20:00+08:00")
assert rn["resumed_at"] == "2026-12-17T13:20:00+08:00" and rn["fault_confirm"] == wst.FAULT_CONFIRM_TEXT
cn = wst.complete_task(2, "J1", 20, 3, 3, 0, db_path=API, now="2026-12-17T13:30:00+08:00")
assert cn["duplicate"] is False and cn["completed_at"] == "2026-12-17T13:30:00+08:00"
assert len(wst.pauses_for_version(1, API)) == 2 and len(wst.pauses_for_version(2, API)) == 1
assert count_rows(API, "task_pauses") == 3, "跨版本暂停记录各自独立"
assert core_rows(API)[:1] == CORE_API[:1]
print(f"[A] 暂停/恢复接口：未签收/未开工/虚构/已完工/原因/数量/时间/过期/暂停中完工/恢复未勾选均拦截不写入；"
      f"12:10 设备故障(1件) 12:20 勾选恢复 12:30 其他(2件) 12:35 恢复 12:50 完工(3/2/1) 累计 15 分钟；"
      f"每次独立一行、部分唯一索引、重复与乱序请求不重复记时/不误关；暂停占用人机、完工释放；"
      f"旧版提交被拒、新版独立；payload 不变；零求解（造数 {API_GEN}+{PUB2}） OK")

# ================================================================ B 纯函数：暂停列 / 候选 / 明细 / 时长

def _demo_df():
    rows = []
    for job, seq, status, frozen, worker, start, end in (
            ("J1", 10, "已完成", "冻结", "W1", "08:00", "10:00"),
            ("J2", 10, "进行中", "", "W2", "08:00", "11:00"),
            ("J1", 20, "待开工", "", "W1", "12:00", "13:00"),
            ("J2", 20, "待开工", "", "W1", "13:00", "14:30")):
        rows.append({"版本ID": 1, "版本号": "V000001", "工单": job, "工序号": seq,
                     "工种": "钻", "设备": "M3", "计划人员": worker, "计划开始": start,
                     "计划结束": end, "计划工时（分钟）": 60, "计划状态": status,
                     "冻结": frozen, "开始分钟": 180, "结束分钟": 240})
    return pd.DataFrame(rows)


# 兼容旧签名（不传 pauses）：末 6 列仍为 REPORT_COLS
d0 = ws.attach_report_state(_demo_df(), {}, {})
assert list(d0.columns)[-6:] == ws.REPORT_COLS
empty = ws.attach_report_state(_demo_df().iloc[0:0], {}, {}, [], now="2026-12-17T12:40:00+08:00")
assert list(empty.columns)[-6:] == ws.REPORT_COLS
assert "当前暂停原因" in empty.columns and "累计暂停时长（分钟）" in empty.columns

starts_demo = {("J1", 20): {"worker": "W3", "machine": "M3",
                            "started_at": "2026-12-17T12:00:00+08:00"}}
pause1 = {"pause_id": 1, "version_id": 1, "job": "J1", "seq": 20, "reason": "设备故障",
          "paused_at": "2026-12-17T12:10:00+08:00", "done_qty": 1,
          "resumed_at": "2026-12-17T12:20:00+08:00", "fault_confirm": wst.FAULT_CONFIRM_TEXT}
pause2 = {"pause_id": 2, "version_id": 1, "job": "J1", "seq": 20, "reason": "其他暂停",
          "paused_at": "2026-12-17T12:30:00+08:00", "done_qty": 2,
          "resumed_at": None, "fault_confirm": None}
# 进行中：暂停1 10 分钟 + 暂停2 进行中 2 分钟（12:30→12:32）= 12 分钟
d1 = ws.attach_report_state(_demo_df(), starts_demo, {}, [pause1, pause2],
                            now="2026-12-17T12:32:00+08:00")
assert list(d1.columns)[-6:] == ws.REPORT_COLS
r20 = d1.iloc[2]
assert r20["报工状态"] == wst.PAUSED, r20["报工状态"]
assert r20["当前暂停原因"] == "其他暂停"
assert abs(float(r20["累计暂停时长（分钟）"]) - 12.0) < 1e-9, r20["累计暂停时长（分钟）"]
assert r20["实际人员"] == "W3" and r20["实际设备"] == "M3"
assert r20["实际开工时间"] == "2026-12-17T12:00:00+08:00"
assert len(ws.pause_candidates(d1)) == 0, "已暂停不在可暂停候选"
rc1 = ws.resume_candidates(d1)
assert len(rc1) == 1 and rc1.iloc[0]["工单"] == "J1" and int(rc1.iloc[0]["工序号"]) == 20
rlbl = ws.resume_option_label(rc1.iloc[0])
for frag in ("V000001", "J1 第 20 道", "设备 M3", "人员 W3", "暂停原因 其他暂停",
             "已暂停 12 分钟"):
    assert frag in rlbl, (frag, rlbl)
assert ws.pause_minutes([pause1, pause2], "2026-12-17T12:35:00+08:00") == 15
assert ws.pause_minutes([pause1, pause2], "2026-12-17T12:40:00+08:00") == 20
assert ws.pause_minutes([pause1, pause2], "2026-12-17T12:42:00+08:00") == 22

# 已恢复未完工：回到已开工，暂停原因清空，累计 15 分钟
pause2r = dict(pause2, resumed_at="2026-12-17T12:35:00+08:00")
d2 = ws.attach_report_state(_demo_df(), starts_demo, {}, [pause1, pause2r],
                            now="2026-12-17T12:40:00+08:00")
r20b = d2.iloc[2]
assert r20b["报工状态"] == wst.STARTED and r20b["当前暂停原因"] == ""
assert float(r20b["累计暂停时长（分钟）"]) == 15
pc1 = ws.pause_candidates(d2)
assert len(pc1) == 1 and int(pc1.iloc[0]["工序号"]) == 20
assert len(ws.resume_candidates(d2)) == 0 and len(ws.done_candidates(d2)) == 1
plbl = ws.pause_option_label(pc1.iloc[0])
for frag in ("V000001", "J1 第 20 道", "设备 M3", "人员 W3",
             "实际开工 2026-12-17T12:00:00+08:00", "计划 12:00–13:00"):
    assert frag in plbl, (frag, plbl)

# 已完工：保留暂停列（累计 15 分钟），不再是任何候选
comps_demo = {("J1", 20): {"worker": "W3", "machine": "M3",
                           "completed_at": "2026-12-17T12:50:00+08:00",
                           "total": 3, "qualified": 2, "unqualified": 1}}
d3 = ws.attach_report_state(_demo_df(), starts_demo, comps_demo, [pause1, pause2r],
                            now="2026-12-17T12:55:00+08:00")
r20c = d3.iloc[2]
assert r20c["报工状态"] == wst.COMPLETED and r20c["当前暂停原因"] == ""
assert float(r20c["累计暂停时长（分钟）"]) == 15, "完工后仍保留累计暂停时长"
assert (r20c["完成数量"], r20c["合格数量"], r20c["不合格数量"]) == (3, 2, 1)
assert len(ws.pause_candidates(d3)) == 0 and len(ws.resume_candidates(d3)) == 0 \
    and len(ws.done_candidates(d3)) == 0

# 明细行与格式化
rt0 = ws.pause_record_text(pause1, "2026-12-17T12:40:00+08:00")
assert rt0["暂停时长（分钟）"] == 10 and rt0["恢复时间"] == "2026-12-17T12:20:00+08:00"
assert rt0["故障恢复确认"] == wst.FAULT_CONFIRM_TEXT and rt0["已做件数（暂停时累计）"] == 1
rt1 = ws.pause_record_text(pause2, "2026-12-17T12:40:00+08:00")
assert rt1["暂停时长（分钟）"] == 10 and rt1["恢复时间"] == "进行中"
assert rt1["已做件数（暂停时累计）"] == 2 and rt1["故障恢复确认"] == "—"
assert ws._fmt_minutes(15) == "15" and ws._fmt_minutes(0) == "0" and ws._fmt_minutes(1.5) == "1.5"
assert ws._fmt_minutes("") == ""
print("[B] 纯函数：报工状态 未报工/已开工/已暂停/已完工（暂停原因、累计时长、进行中计至 now、"
      "恢复原因清空、完工保留明细）；暂停/恢复候选与标签（取自开工记录人员设备）；"
      "暂停明细行与分钟格式；空表与旧签名兼容 OK")

# ================================================================ C 页面主流程（独立库，V3 = A 原计划最新）
UI = fresh_db("plans_10b3_ui.sqlite3")
ps.DB_PATH = UI
CALLS["n"] = 0
r1u = publish_a(UI, "run-ui-1", "A 仅借人员", "2026-12-17T20:00:00+08:00")
r2u = publish_b(UI, "run-ui-2", "B 仅借设备", "2026-12-17T20:05:00+08:00")
r3u = publish_a_base(UI, "run-ui-3", "A 原计划", "2026-12-17T20:10:00+08:00")
assert [r1u["version"], r2u["version"], r3u["version"]] == ["V000001", "V000002", "V000003"]
assert tables(UI) == {"plan_versions"}, tables(UI)
UI_GEN = CALLS["n"]
CORE_UI = core_rows(UI)
CALLS["n"] = 0

at = make_at()
no_exc(at, "UI 首屏")
assert list(radio(at, "sch_scene").options) == ["备用设备调配", "人员调配", "方案对比",
                                               "已发布计划", "车间任务"]
enter_workshop(at)
no_exc(at, "UI 进入车间")
assert CALLS["n"] == 0, "进入车间不得求解"

txt = all_text(at)
assert "最新发布版" in txt and "V000003" in txt
assert "待车间主管签收" in txt
assert has_btn(at, ws.KEY_SIGN) and btn(at, ws.KEY_SIGN).label == "模拟车间主管签收 V000003"
df = df_with_cols(at, ws.DISPLAY_COLS)
assert df is not None and len(df) == 4
for col in ("当前暂停原因", "累计暂停时长（分钟）"):
    assert col in list(df.columns), col
row = task_row(df, "J1", 20)
assert row["报工状态"] == wst.NOT_STARTED and str(row["实际开工时间"]) == ""
assert str(row["当前暂停原因"]) == "" and str(row["累计暂停时长（分钟）"]) == "0"
assert not has_sb(at, ws.KEY_PAUSE_SEL) and not has_btn(at, ws.KEY_PAUSE_BTN)
assert "没有可暂停工序" in info_text(at)
assert has_sb(at, ws.KEY_START_SEL)
assert len(list(sb(at, ws.KEY_START_SEL).options)) == 2

# 主管签收 V000003
btn(at, ws.KEY_SIGN).click()
at.run()
no_exc(at, "签收")
assert "已签收" in success_text(at) and "模拟车间主管" in success_text(at)
assert not has_btn(at, ws.KEY_SIGN)
assert wst.get_signoff(3, UI) is not None
assert ps.list_summaries(UI)[0]["sign_state"] == wst.SIGN_SIGNED
assert [s["sign_state"] for s in ps.list_summaries(UI)] == [wst.SIGN_SIGNED, ps.SIGN_PENDING, ps.SIGN_PENDING]

# 12:00 开工 J1#20（点击时刻在区间内）
sb(at, ws.KEY_START_SEL).set_value("3|J1|20").run()
no_exc(at, "选 J1#20 开工")
t0 = datetime.now().astimezone()
btn(at, ws.KEY_START_BTN).click()
at.run()
t1 = datetime.now().astimezone()
no_exc(at, "开工 J1#20")
assert "开工已记录" in success_text(at) and "J1 第 20 道" in success_text(at), success_text(at)
sr = wst.starts_for_version(3, UI)[("J1", 20)]
assert sr["worker"] == "W1" and sr["machine"] == "M3"
assert_between(sr["started_at"], t0, t1)
df = df_with_cols(at, ws.DISPLAY_COLS)
row = task_row(df, "J1", 20)
assert row["报工状态"] == wst.STARTED
assert str(row["实际开工时间"]) == sr["started_at"]
assert "已开工" in info_text(at) or has_sb(at, ws.KEY_PAUSE_SEL)
assert has_sb(at, ws.KEY_PAUSE_SEL) and len(list(sb(at, ws.KEY_PAUSE_SEL).options)) == 1

# 未选暂停原因点击“确认暂停” → 拦截且不写入
sb(at, ws.KEY_PAUSE_SEL).set_value("3|J1|20").run()
no_exc(at, "选待暂停 J1#20")
assert has_ti(at, ws.KEY_PAUSE_QTY) and has_sb(at, ws.KEY_PAUSE_REASON)
assert list(sb(at, ws.KEY_PAUSE_REASON).options) == list(wst.PAUSE_REASONS)
click_pause(at, "未选原因暂停")
assert "暂停原因必选" in error_text(at), error_text(at)
assert "task_pauses" not in tables(UI) or count_rows(UI, "task_pauses") == 0

# 12:10 设备故障暂停（累计已做 1 件）
set_pause_form(at, "设备故障", "1")
assert sb(at, ws.KEY_PAUSE_REASON).value == "设备故障"
assert ti(at, ws.KEY_PAUSE_QTY).value == "1"
pt0, pt1 = click_pause(at, "设备故障暂停")
assert "暂停已记录" in success_text(at) and "暂停编号 #1" in success_text(at), success_text(at)
assert "设备故障" in success_text(at) and "暂停时累计已做：1 件" in success_text(at)
ps1 = wst.pauses_for_version(3, UI)
assert len(ps1) == 1 and ps1[0]["pause_id"] == 1
assert ps1[0]["reason"] == "设备故障" and ps1[0]["done_qty"] == 1
assert ps1[0]["resumed_at"] is None and ps1[0]["fault_confirm"] is None
assert_between(ps1[0]["paused_at"], pt0, pt1)
df = df_with_cols(at, ws.DISPLAY_COLS)
row = task_row(df, "J1", 20)
assert row["报工状态"] == wst.PAUSED
assert row["当前暂停原因"] == "设备故障"
assert str(row["实际开工时间"]) == sr["started_at"], "暂停不改原始开工时间"
assert float(str(row["累计暂停时长（分钟）"])) >= 0.0
# 暂停期间：没有可完工、没有可暂停；可恢复候选出现；原开工候选消失
assert not has_sb(at, ws.KEY_PAUSE_SEL) and not has_sb(at, ws.KEY_DONE_SEL)
assert "没有可完工工序" in info_text(at)
assert "没有可暂停工序" in info_text(at)
assert has_sb(at, ws.KEY_RESUME_SEL) and len(list(sb(at, ws.KEY_RESUME_SEL).options)) == 1

# 暂停期间：直接完工入口不存在；开工 J2#20 提示 M3 + W1 占用
sb(at, ws.KEY_START_SEL).set_value("3|J2|20").run()
no_exc(at, "选 J2#20")
t0 = datetime.now().astimezone()
btn(at, ws.KEY_START_BTN).click()
at.run()
t1 = datetime.now().astimezone()
no_exc(at, "暂定中开工 J2#20")
err = error_text(at)
assert "人机占用冲突" in err and "设备 M3 已被工单 J1 第 20 道占用" in err \
    and "人员 W1 已被工单 J1 第 20 道占用" in err, err
assert set(wst.starts_for_version(3, UI)) == {("J1", 20)}, "J2#20 不得写入开工记录"
assert wst.completions_for_version(3, UI) == {}

# 恢复：未勾选被拦；勾选后恢复为已开工（保留原始开工时间）
sb(at, ws.KEY_RESUME_SEL).set_value("3|J1|20").run()
no_exc(at, "选待恢复 J1#20")
assert has_cb(at, ws.KEY_RESUME_CHK) and cb(at, ws.KEY_RESUME_CHK).value is False, "故障恢复确认默认未勾选"
click_resume(at, "未勾选恢复")
assert "设备故障恢复需先勾选确认" in error_text(at) and wst.FAULT_CONFIRM_TEXT in error_text(at)
assert wst.pauses_for_version(3, UI)[0]["resumed_at"] is None, "未勾选不得恢复"
cb(at, ws.KEY_RESUME_CHK).set_value(True).run()
no_exc(at, "勾选恢复确认")
rt0, rt1 = click_resume(at, "勾选后恢复")
assert "恢复已记录" in success_text(at) and "暂停编号 #1" in success_text(at), success_text(at)
assert "设备恢复确认：" + wst.FAULT_CONFIRM_TEXT in success_text(at)
ps1 = wst.pauses_for_version(3, UI)
assert ps1[0]["resumed_at"] is not None and ps1[0]["fault_confirm"] == wst.FAULT_CONFIRM_TEXT
assert_between(ps1[0]["resumed_at"], rt0, rt1)
assert wst.starts_for_version(3, UI)[("J1", 20)]["started_at"] == sr["started_at"]
df = df_with_cols(at, ws.DISPLAY_COLS)
row = task_row(df, "J1", 20)
assert row["报工状态"] == wst.STARTED, "恢复后回到已开工"
assert str(row["当前暂停原因"]) == ""
assert float(str(row["累计暂停时长（分钟）"])) >= 0.0

# 12:30 其他暂停（累计已做 2 件）→ 直接恢复（无需勾选）
sb(at, ws.KEY_PAUSE_SEL).set_value("3|J1|20").run()
no_exc(at, "二次暂停选任务")
set_pause_form(at, "其他暂停", "2")
pt2, pt3 = click_pause(at, "其他暂停")
assert "暂停已记录" in success_text(at) and "暂停编号 #2" in success_text(at), success_text(at)
ps2 = wst.pauses_for_version(3, UI)
assert len(ps2) == 2 and ps2[1]["pause_id"] == 2 and ps2[1]["reason"] == "其他暂停"
assert ps2[1]["done_qty"] == 2 and ps2[1]["resumed_at"] is None
assert_between(ps2[1]["paused_at"], pt2, pt3)
sb(at, ws.KEY_RESUME_SEL).set_value("3|J1|20").run()
no_exc(at, "选二次恢复")
assert not has_cb(at, ws.KEY_RESUME_CHK), "其他暂停无需设备恢复确认"
rt2, rt3 = click_resume(at, "恢复其他暂停")
assert "恢复已记录" in success_text(at) and "暂停编号 #2" in success_text(at), success_text(at)
ps2 = wst.pauses_for_version(3, UI)
assert ps2[1]["resumed_at"] is not None and ps2[1]["fault_confirm"] is None
assert_between(ps2[1]["resumed_at"], rt2, rt3)
assert ps2[0]["resumed_at"] == ps1[0]["resumed_at"], "恢复第二段不得改动第一段"
df = df_with_cols(at, ws.DISPLAY_COLS)
row = task_row(df, "J1", 20)
assert row["报工状态"] == wst.STARTED and str(row["当前暂停原因"]) == ""

# 完工：完成总数不得低于暂停时已知累计 2；先 1 件被拒，再 3 件（合格 2 / 不合格 1）成功
sb(at, ws.KEY_DONE_SEL).set_value("3|J1|20").run()
no_exc(at, "选完工 J1#20")
for key, val in ((ws.KEY_DONE_TOTAL, "1"), (ws.KEY_DONE_QUAL, "1"), (ws.KEY_DONE_BAD, "0")):
    ti(at, key).set_value(val)
at.run()
no_exc(at, "填 1 件")
click_done(at, "完工 1 件")
assert "完成总数 1 低于暂停时已累计的 2 件" in error_text(at), error_text(at)
assert wst.completions_for_version(3, UI) == {}, "数量不足不得完工"
for key, val in ((ws.KEY_DONE_TOTAL, "3"), (ws.KEY_DONE_QUAL, "2"), (ws.KEY_DONE_BAD, "1")):
    ti(at, key).set_value(val)
at.run()
no_exc(at, "填 3 件")
dt0, dt1 = click_done(at, "完工 3 件")
assert "完工已记录" in success_text(at) and "完成 3 / 合格 2 / 不合格 1" in success_text(at), success_text(at)
comp = wst.completions_for_version(3, UI)[("J1", 20)]
assert (comp["total"], comp["qualified"], comp["unqualified"]) == (3, 2, 1)
assert_between(comp["completed_at"], dt0, dt1)
assert comp["completed_at"] >= ps2[1]["resumed_at"], "完工不得早于最后恢复"
assert len(wst.pauses_for_version(3, UI)) == 2, "完工后仍保留两次暂停明细"
df = df_with_cols(at, ws.DISPLAY_COLS)
row = task_row(df, "J1", 20)
assert row["报工状态"] == wst.COMPLETED
assert str(row["完成数量"]) == "3" and str(row["合格数量"]) == "2" and str(row["不合格数量"]) == "1"
assert str(row["当前暂停原因"]) == ""
assert float(str(row["累计暂停时长（分钟）"])) >= 0.0

# 完工释放人机：J2#20（共用 M3/W1）可开工
sb(at, ws.KEY_START_SEL).set_value("3|J2|20").run()
no_exc(at, "选 J2#20 开工")
btn(at, ws.KEY_START_BTN).click()
at.run()
no_exc(at, "完工后开工 J2#20")
assert "开工已记录" in success_text(at) and "J2 第 20 道" in success_text(at), success_text(at)
starts_ui = wst.starts_for_version(3, UI)
assert set(starts_ui) == {("J1", 20), ("J2", 20)}
assert starts_ui[("J2", 20)]["worker"] == "W1" and starts_ui[("J2", 20)]["machine"] == "M3"
df = df_with_cols(at, ws.DISPLAY_COLS)
row = task_row(df, "J2", 20)
assert row["报工状态"] == wst.STARTED

# 折叠明细：每次暂停一行（原因/累计已做/暂停与恢复时间/时长/故障确认）
det = df_with_cols(at, ["工单", "工序号", "设备", "人员", "暂停编号", "原因", "暂停时间",
                        "已做件数（暂停时累计）", "恢复时间", "暂停时长（分钟）", "故障恢复确认"])
assert det is not None and len(det) == 2, None if det is None else det.to_dict("records")
assert list(det["暂停编号"].astype(int)) == [1, 2]
assert list(det["原因"]) == ["设备故障", "其他暂停"]
assert list(det["已做件数（暂停时累计）"].astype(int)) == [1, 2]
assert list(det["恢复时间"].astype(str)) != ["进行中", "进行中"]
assert list(det["故障恢复确认"].astype(str))[0] == wst.FAULT_CONFIRM_TEXT
assert list(det["故障恢复确认"].astype(str))[1] == "—"
assert list(det["工单"].astype(str)) == ["J1", "J1"] and list(det["设备"].astype(str)) == ["M3", "M3"]
assert any("暂停与恢复明细（V000003，共 2 条）" in str(getattr(e, "label", ""))
           for e in scene_tab(at).expander), "暂停明细折叠区标题缺失"
# 匿名：页面与表格不含真实姓名/设备编号等原始信息
for token in ("YM-SC-", "YM25-", "生产总表", "主要设备清单", "现有人员", "计划表参考", "技术工时"):
    assert token not in all_text(at), token
    assert token not in det.to_string(), token

# 新会话读回：已完工、两段暂停明细、J2 已开工均可见；全程零求解、payload 不变
at2 = make_at()
no_exc(at2, "新会话首屏")
enter_workshop(at2)
no_exc(at2, "新会话进入车间")
assert CALLS["n"] == 0, "页面全程不得求解"
df2 = df_with_cols(at2, ws.DISPLAY_COLS)
assert df2 is not None and len(df2) == 4
row = task_row(df2, "J1", 20)
assert row["报工状态"] == wst.COMPLETED and str(row["完成数量"]) == "3"
assert str(row["实际开工时间"]) == sr["started_at"]
row2 = task_row(df2, "J2", 20)
assert row2["报工状态"] == wst.STARTED
det2 = df_with_cols(at2, ["工单", "工序号", "设备", "人员", "暂停编号", "原因", "暂停时间",
                          "已做件数（暂停时累计）", "恢复时间", "暂停时长（分钟）", "故障恢复确认"])
assert det2 is not None and len(det2) == 2
assert core_rows(UI) == CORE_UI, "页面操作不得改写发布 payload"
assert count_rows(UI, "version_signoffs") == 1 and count_rows(UI, "task_pauses") == 2
assert count_rows(UI, "task_starts") == 2 and count_rows(UI, "task_completions") == 1
print(f"[C] 页面流程：V3 待签收→签收；选 J1#20 开工（时间在点击区间）→未选原因暂停被拦→"
      f"设备故障(1件)暂停（已暂停、M3/W1 仍占用、无完工候选）→未勾选恢复被拦/勾选恢复已开工且保留原始开工；"
      f"其他暂停(2件)直接恢复；完工先 1 件被拒再 3/2/1 成功并保留两段明细；J2#20 释放后开工；"
      f"新会话读回、折叠明细逐格核对、匿名检查、零求解、payload 不变 OK（造数 {UI_GEN}）")

# ================================================================ D 事务中途失败回滚（暂停插入 / 恢复更新）+ 去故障重试
TXN = fresh_db("plans_10b3_txn.sqlite3")
ps.DB_PATH = TXN
CALLS["n"] = 0
publish_a_base(TXN, "run-t1", "A 原计划", "2026-12-17T20:00:00+08:00")
TXN_GEN = CALLS["n"]
CORE_TXN = core_rows(TXN)
wst.signoff_version(1, TXN, now="2026-12-17T21:00:00+08:00")
wst.start_task(1, "J1", 20, TXN, now="2026-12-17T21:01:00+08:00")
conn = sqlite3.connect(str(TXN))
conn.execute(wst._SCHEMA_PAUSES)
conn.execute("CREATE TRIGGER fail_pause BEFORE INSERT ON task_pauses "
             "BEGIN SELECT RAISE(ABORT, '模拟暂停写入故障'); END")
conn.commit()
conn.close()
CALLS["n"] = 0

# 暂停插入失败：错误可见、无半条记录、无表/索引残留？表已预先存在，这里验证无行
expect_error(lambda: wst.pause_task(1, "J1", 20, "设备故障", 1, None, db_path=TXN,
                                    now="2026-12-17T21:05:00+08:00"),
             "暂停写入失败", "模拟暂停写入故障")
assert count_rows(TXN, "task_pauses") == 0
assert wst.pauses_for_version(1, TXN) == []
assert wst.starts_for_version(1, TXN)[("J1", 20)]["started_at"] == "2026-12-17T21:01:00+08:00"
assert core_rows(TXN) == CORE_TXN and CALLS["n"] == 0
conn = sqlite3.connect(str(TXN))
conn.execute("DROP TRIGGER fail_pause")
conn.commit()
conn.close()
# 去故障后重试成功
pt = wst.pause_task(1, "J1", 20, "设备故障", 1, None, db_path=TXN, now="2026-12-17T21:05:00+08:00")
assert pt["pause_id"] == 1 and pt["resumed_at"] is None
# 恢复更新失败：本次暂停保持未恢复、确认结果不落库
conn = sqlite3.connect(str(TXN))
conn.execute("CREATE TRIGGER fail_resume BEFORE UPDATE ON task_pauses "
             "BEGIN SELECT RAISE(ABORT, '模拟恢复写入故障'); END")
conn.commit()
conn.close()
expect_error(lambda: wst.resume_task(1, "J1", 20, 1, True, db_path=TXN,
                                     now="2026-12-17T21:10:00+08:00"),
             "恢复写入失败", "模拟恢复写入故障")
prow = wst.pauses_for_version(1, TXN)[0]
assert prow["resumed_at"] is None and prow["fault_confirm"] is None, "失败不得半更新"
assert count_rows(TXN, "task_pauses") == 1
conn = sqlite3.connect(str(TXN))
conn.execute("DROP TRIGGER fail_resume")
conn.commit()
conn.close()
rr = wst.resume_task(1, "J1", 20, 1, True, db_path=TXN, now="2026-12-17T21:10:00+08:00")
assert rr["resumed_at"] == "2026-12-17T21:10:00+08:00" and rr["fault_confirm"] == wst.FAULT_CONFIRM_TEXT
assert core_rows(TXN) == CORE_TXN
print(f"[D] 事务中途失败：暂停 INSERT / 恢复 UPDATE 触发器失败 → 错误含 SQLite 原因、无半条记录、"
      f"开工与暂停原状态不变；去故障后重试成功、payload 不变、零求解 OK（造数 {TXN_GEN}）")

# ================================================================ E 页面写入失败回滚 + 重试（独立库）
UI2 = fresh_db("plans_10b3_ui_fail.sqlite3")
ps.DB_PATH = UI2
CALLS["n"] = 0
publish_a_base(UI2, "run-f1", "A 原计划", "2026-12-17T20:00:00+08:00")
UI2_GEN = CALLS["n"]
wst.signoff_version(1, UI2, now="2026-12-17T21:00:00+08:00")
wst.start_task(1, "J1", 20, UI2, now="2026-12-17T21:01:00+08:00")
conn = sqlite3.connect(str(UI2))
conn.execute(wst._SCHEMA_PAUSES)
conn.execute("CREATE TRIGGER fail_pause_ui BEFORE INSERT ON task_pauses "
             "BEGIN SELECT RAISE(ABORT, '模拟暂停写入故障'); END")
conn.commit()
conn.close()
CALLS["n"] = 0

atf = make_at()
no_exc(atf, "失败库首屏")
enter_workshop(atf)
no_exc(atf, "失败库进入车间")
sb(atf, ws.KEY_PAUSE_SEL).set_value("1|J1|20").run()
no_exc(atf, "失败库选待暂停")
set_pause_form(atf, "设备故障", "1")
click_pause(atf, "页面暂停写入失败")
errt = error_text(atf)
assert "暂停写入失败" in errt and "模拟暂停写入故障" in errt, errt
assert count_rows(UI2, "task_pauses") == 0 and wst.pauses_for_version(1, UI2) == []
dff = df_with_cols(atf, ws.DISPLAY_COLS)
rowf = task_row(dff, "J1", 20)
assert rowf["报工状态"] == wst.STARTED, "失败后仍为已开工"
assert has_btn(atf, ws.KEY_PAUSE_BTN), "失败后表单仍在，可直接重试"
# 去故障后直接重试（原因/已做数保留）
conn = sqlite3.connect(str(UI2))
conn.execute("DROP TRIGGER fail_pause_ui")
conn.commit()
conn.close()
click_pause(atf, "去故障后重试暂停")
assert "暂停已记录" in success_text(atf) and "暂停编号 #1" in success_text(atf), success_text(atf)
assert count_rows(UI2, "task_pauses") == 1
# 恢复写入失败 → 页面提示原因、记录仍未恢复、确认勾选保留可重试
conn = sqlite3.connect(str(UI2))
conn.execute("CREATE TRIGGER fail_resume_ui BEFORE UPDATE ON task_pauses "
             "BEGIN SELECT RAISE(ABORT, '模拟恢复写入故障'); END")
conn.commit()
conn.close()
sb(atf, ws.KEY_RESUME_SEL).set_value("1|J1|20").run()
no_exc(atf, "失败库选恢复")
cb(atf, ws.KEY_RESUME_CHK).set_value(True).run()
no_exc(atf, "失败库勾选恢复")
click_resume(atf, "页面恢复写入失败")
errt = error_text(atf)
assert "恢复写入失败" in errt and "模拟恢复写入故障" in errt, errt
prow = wst.pauses_for_version(1, UI2)[0]
assert prow["resumed_at"] is None and prow["fault_confirm"] is None
assert cb(atf, ws.KEY_RESUME_CHK).value is True, "失败后确认勾选保留，便于重试"
conn = sqlite3.connect(str(UI2))
conn.execute("DROP TRIGGER fail_resume_ui")
conn.commit()
conn.close()
click_resume(atf, "去故障后重试恢复")
assert "恢复已记录" in success_text(atf) and "暂停编号 #1" in success_text(atf), success_text(atf)
prow = wst.pauses_for_version(1, UI2)[0]
assert prow["resumed_at"] is not None and prow["fault_confirm"] == wst.FAULT_CONFIRM_TEXT
assert CALLS["n"] == 0
print(f"[E] 页面写入失败：暂停/恢复触发器失败 → 错误含 SQLite 原因、无半条记录、状态不变；"
      f"去故障后重试成功、确认勾选保留；零求解 OK（造数 {UI2_GEN}）")

print("求解统计：接口库造数 %d + %d，UI 库造数 %d，事务库 %d，失败库 %d；全部报工/暂停/恢复阶段零求解"
      % (API_GEN, PUB2, UI_GEN, TXN_GEN, UI2_GEN))
print("ALL PASS (10b-3)")
