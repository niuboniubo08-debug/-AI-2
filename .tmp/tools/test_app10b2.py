# -*- coding: utf-8 -*-
"""10b-2 回归：工序完工报工、质量数量记录、资源释放、回滚与旧页面保护（独立临时 SQLite）。"""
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

OUT = ROOT / ".tmp" / "tools" / "out10b2"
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
    """发布记录中不得被签收/开工/完工改写的内容（不含 sign_state）。"""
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


def set_done_inputs(at, total, qual, bad):
    for key, val in ((ws.KEY_DONE_TOTAL, total), (ws.KEY_DONE_QUAL, qual),
                     (ws.KEY_DONE_BAD, bad)):
        ti(at, key).set_value(val)
    at.run()
    no_exc(at, "填数量")


def click_done(at, tag):
    btn(at, ws.KEY_DONE_BTN).click()
    at.run()
    no_exc(at, tag)


# ================================================================ A 纯函数与数据库接口
API = fresh_db("plans_10b2_api.sqlite3")
ps.DB_PATH = API
CALLS["n"] = 0
r1 = publish_a(API, "run-api-1", "A 仅借人员", "2026-12-17T20:00:00+08:00")
API_GEN = CALLS["n"]
assert r1["version"] == "V000001"
assert tables(API) == {"plan_versions"}, tables(API)
CORE_API = core_rows(API)
CALLS["n"] = 0

# 未签收拦截（且不建表）
expect_error(lambda: wst.complete_task(1, "J1", 20, 3, 2, 1, db_path=API), "尚未签收", "V000001")
assert tables(API) == {"plan_versions"}, tables(API)
assert wst.completions_for_version(1, API) == {}

so = wst.signoff_version(1, API, now="2026-12-17T21:00:00+08:00")
assert so["duplicate"] is False

# 未开工拦截 / 虚构任务拦截
expect_error(lambda: wst.complete_task(1, "J1", 20, 3, 2, 1, db_path=API),
             "尚未开工", "请先确认开工")
expect_error(lambda: wst.complete_task(1, "J9", 99, 3, 2, 1, db_path=API),
             "任务不存在", "J9", "99")
assert "task_completions" not in tables(API)

st = wst.start_task(1, "J1", 20, API, now="2026-12-17T21:01:00+08:00")
assert st["worker"] == "W3" and st["machine"] == "M3" and st["started_at"] == "2026-12-17T21:01:00+08:00"

# 数量校验：负数 / 小数 / 空值 / 布尔 / 文本 / 零完成数 / 数量不等
expect_error(lambda: wst.complete_task(1, "J1", 20, -1, 0, 0, db_path=API), "完成总数", "负数")
expect_error(lambda: wst.complete_task(1, "J1", 20, "1.5", 1, 0, db_path=API), "完成总数", "不接受小数")
expect_error(lambda: wst.complete_task(1, "J1", 20, "", 1, 0, db_path=API), "完成总数", "不能为空")
expect_error(lambda: wst.complete_task(1, "J1", 20, None, 1, 0, db_path=API), "完成总数", "不能为空")
expect_error(lambda: wst.complete_task(1, "J1", 20, True, 1, 0, db_path=API), "完成总数", "布尔")
expect_error(lambda: wst.complete_task(1, "J1", 20, "abc", 1, 0, db_path=API), "完成总数", "非负整数")
expect_error(lambda: wst.complete_task(1, "J1", 20, 3, "2.0", 1, db_path=API), "合格数量", "不接受小数")
expect_error(lambda: wst.complete_task(1, "J1", 20, 3, 2, "-1", db_path=API), "不合格数量", "负数")
expect_error(lambda: wst.complete_task(1, "J1", 20, "0", "0", "0", db_path=API), "完成总数必须大于 0")
expect_error(lambda: wst.complete_task(1, "J1", 20, 3, 2, 2, db_path=API), "数量不相等", "3", "2", "4")
val = wst.validate_counts(" 3 ", "2", 1)
assert val == (3, 2, 1), val
assert wst.completions_for_version(1, API) == {}, "校验失败不得写入"
assert "task_completions" not in tables(API), "校验失败不得建表"
assert set(wst.active_starts_for_version(1, API)) == {("J1", 20)}, "校验失败不得释放资源"

# 时间校验：早于开工 / 无时区
expect_error(lambda: wst.complete_task(1, "J1", 20, 3, 2, 1, db_path=API,
                                       now="2026-12-17T21:00:30+08:00"),
             "早于已记录的实际开工时间", "2026-12-17T21:01:00+08:00")
expect_error(lambda: wst.complete_task(1, "J1", 20, 3, 2, 1, db_path=API,
                                       now="2026-12-17T22:00:00"),
             "实际完工时间", "必须带时区信息")
assert wst.completions_for_version(1, API) == {}

# 合法完工：人/设备取自开工记录（W3/M3），不是计划值（计划 W1/M3）
rec = wst.complete_task(1, "J1", 20, 3, 2, 1, db_path=API, now="2026-12-17T22:00:00+08:00")
assert rec["duplicate"] is False and rec["worker"] == "W3" and rec["machine"] == "M3", rec
assert rec["started_at"] == "2026-12-17T21:01:00+08:00" and rec["completed_at"] == "2026-12-17T22:00:00+08:00"
assert (rec["total"], rec["qualified"], rec["unqualified"]) == (3, 2, 1)
comp = wst.completions_for_version(1, API)
assert comp == {("J1", 20): {"worker": "W3", "machine": "M3",
                             "completed_at": "2026-12-17T22:00:00+08:00",
                             "total": 3, "qualified": 2, "unqualified": 1}}, comp
assert count_rows(API, "task_completions") == 1
assert wst.starts_for_version(1, API)[("J1", 20)]["started_at"] == "2026-12-17T21:01:00+08:00"
assert wst.active_starts_for_version(1, API) == {}

# 完全重复：返回首次时间与数量，不新增行、不改首次时间
dup = wst.complete_task(1, "J1", 20, "3", "2", "1", db_path=API, now="2026-12-17T23:30:00+08:00")
assert dup["duplicate"] is True and dup["completed_at"] == "2026-12-17T22:00:00+08:00", dup
assert (dup["total"], dup["qualified"], dup["unqualified"]) == (3, 2, 1)
assert count_rows(API, "task_completions") == 1

# 不同数量拒绝覆盖：保留原记录与释放状态
expect_error(lambda: wst.complete_task(1, "J1", 20, 4, 3, 1, db_path=API,
                                       now="2026-12-17T23:40:00+08:00"),
             "不能以不同数量覆盖", "请查询已有完工记录")
assert wst.completions_for_version(1, API)[("J1", 20)]["completed_at"] == "2026-12-17T22:00:00+08:00"
assert count_rows(API, "task_completions") == 1
assert wst.active_starts_for_version(1, API) == {}

# 竣工释放：J2#20 与 J1#20 共用设备 M3（J2 计划人员 W1），此前被占用，释放后可开工
st2 = wst.start_task(1, "J2", 20, API, now="2026-12-17T22:05:00+08:00")
assert st2["worker"] == "W1" and st2["machine"] == "M3" and st2["duplicate"] is False, st2
assert set(wst.active_starts_for_version(1, API)) == {("J2", 20)}
assert set(wst.starts_for_version(1, API)) == {("J1", 20), ("J2", 20)}
# 再完工 J2（缺省 now 用真实时钟，需晚于开工时间 2026-12-17T22:05:00+08:00）
now_real = datetime.now().astimezone()
if now_real < aware("2026-12-17T22:05:00+08:00"):
    now_real = aware("2026-12-17T22:05:00+08:00") + timedelta(seconds=1)
rec2 = wst.complete_task(1, "J2", 20, 2, 1, 1, db_path=API, now=now_real.isoformat(timespec="seconds"))
assert rec2["duplicate"] is False and rec2["worker"] == "W1"
assert wst.active_starts_for_version(1, API) == {}
assert count_rows(API, "task_completions") == 2
assert core_rows(API) == CORE_API, "完工不得改写发布 payload"
assert CALLS["n"] == 0, "接口阶段零求解"

# 新版本发布后：旧版完工被拒（即使数量为空也先提示版本已更新），新旧记录互不影响
r2 = publish_a(API, "run-api-2", "A 再发布", "2026-12-17T23:50:00+08:00")
PUB2 = CALLS["n"]
assert r2["version"] == "V000002"
expect_error(lambda: wst.complete_task(1, "J1", 20, 3, 2, 1, db_path=API), "版本已更新", "V000002", "V000001")
expect_error(lambda: wst.complete_task(1, "J1", 20, "", "", "", db_path=API), "版本已更新", "V000002")
assert count_rows(API, "task_completions") == 2
assert wst.completions_for_version(2, API) == {}, "新版不应出现旧版报工"
assert len(wst.completions_for_version(1, API)) == 2
assert count_rows(API, "version_signoffs") == 1 and ps.list_summaries(API)[0]["sign_state"] == ps.SIGN_PENDING
assert core_rows(API)[:1] == CORE_API[:1]
print(f"[A] 完工接口：未签收/未开工/虚构任务/数量/时间校验拦截且不写入；完工 3/2/1（W3/M3，人机取自开工记录）；"
      f"幂等返回首次时间；不同数量拒绝覆盖；带时区秒级时间；完工后 M3 释放 J2#20 可开工；payload 不变；"
      f"旧版提交被拒；零求解 OK（造数求解 {API_GEN}+{PUB2}）")

# ================================================================ B 纯函数：报工状态列 / 候选 / 选项
def _demo_df():
    rows = []
    for job, seq, status, frozen, worker, start, end in (
            ("J1", 10, "已完成", "冻结", "W1", "08:00", "10:00"),
            ("J2", 10, "进行中", "", "W2", "08:00", "11:00"),
            ("J1", 20, "待开工", "", "W3", "11:00", "12:00"),
            ("J2", 20, "待开工", "", "W1", "12:00", "13:30")):
        rows.append({"版本ID": 1, "版本号": "V000001", "工单": job, "工序号": seq,
                     "工种": "钻", "设备": "M3", "计划人员": worker, "计划开始": start,
                     "计划结束": end, "计划工时（分钟）": 60, "计划状态": status,
                     "冻结": frozen, "开始分钟": 180, "结束分钟": 240})
    return pd.DataFrame(rows)


d0 = ws.attach_report_state(_demo_df(), {}, {})
assert list(d0.columns)[-6:] == ws.REPORT_COLS
assert set(d0["报工状态"]) == {wst.NOT_STARTED}
assert all(str(v) == "" for v in d0["实际完工时间"]) and all(str(v) == "" for v in d0["完成数量"])
starts_demo = {("J1", 20): {"worker": "W3", "machine": "M3", "started_at": "2026-12-17T21:01:00+08:00"}}
comps_demo = {("J1", 20): {"worker": "W3", "machine": "M3",
                           "completed_at": "2026-12-17T22:00:00+08:00",
                           "total": 3, "qualified": 2, "unqualified": 1}}
d1 = ws.attach_report_state(_demo_df(), starts_demo, {})
assert list(d1["报工状态"]) == [wst.NOT_STARTED, wst.NOT_STARTED, wst.STARTED, wst.NOT_STARTED]
assert ws.done_candidates(d1)["工单"].tolist() == ["J1"]
ec1 = ws.eligible_candidates(d1)
assert len(ec1) == 1 and ec1.iloc[0]["工单"] == "J2", "J1#20 已开工后不再是开工候选，仅 J2#20"
d2 = ws.attach_report_state(_demo_df(), starts_demo, comps_demo)
assert list(d2["报工状态"]) == [wst.NOT_STARTED, wst.NOT_STARTED, wst.COMPLETED, wst.NOT_STARTED]
assert list(d2["完成数量"])[2] == 3 and list(d2["合格数量"])[2] == 2 and list(d2["不合格数量"])[2] == 1
assert str(d2["实际开工时间"].iloc[2]) == "2026-12-17T21:01:00+08:00"
assert str(d2["实际完工时间"].iloc[2]) == "2026-12-17T22:00:00+08:00"
assert len(ws.done_candidates(d2)) == 0
ec2 = ws.eligible_candidates(d2)
assert len(ec2) == 1 and ec2.iloc[0]["工单"] == "J2", "已完工任务不再是开工候选，J2#20 仍待开工"
row20 = d1.iloc[2]
label = ws.done_option_label(row20)
for frag in ("V000001", "J1 第 20 道", "设备 M3", "人员 W3",
             "实际开工 2026-12-17T21:01:00+08:00", "计划 11:00–12:00"):
    assert frag in label, (frag, label)
# 空表也带全列
empty = ws.attach_report_state(_demo_df().iloc[0:0], {}, {})
assert list(empty.columns)[-6:] == ws.REPORT_COLS and len(ws.done_candidates(empty)) == 0
# 计划状态与实际报工状态独立
assert list(d2["计划状态"])[2] == "待开工" and d2["报工状态"].iloc[2] == wst.COMPLETED
print("[B] 纯函数：任务表 6 列报工状态（未报工/已开工/已完工、无实绩留空、计划状态独立）、"
      "完工候选只取已开工未完工、选项含版本/工序/设备/人员/实际开工/计划起止 OK")

# ================================================================ C 页面主流程（独立库）
UI = fresh_db("plans_10b2_ui.sqlite3")
ps.DB_PATH = UI
CALLS["n"] = 0
r1 = publish_a(UI, "run-ui-1", "A 仅借人员", "2026-12-17T20:00:00+08:00")
UI_GEN = CALLS["n"]
CORE_UI = core_rows(UI)
wst.signoff_version(1, UI, now="2026-12-17T21:00:00+08:00")
st_ui = wst.start_task(1, "J1", 20, UI, now="2026-12-17T21:01:00+08:00")
assert st_ui["worker"] == "W3" and st_ui["machine"] == "M3"
CALLS["n"] = 0

at = make_at()
no_exc(at, "UI 首屏")
enter_workshop(at)
no_exc(at, "进入车间任务")
assert "V000001" in all_text(at)
assert "task_completions" not in tables(UI), "只读查看不得建完工表"

df = df_with_cols(at, ws.DISPLAY_COLS)
assert df is not None and len(df) == 4, None if df is None else df
for col in ("实际完工时间", "完成数量", "合格数量", "不合格数量"):
    assert col in list(df.columns), col
rj1 = task_row(df, "J1", 20)
assert rj1["报工状态"] == wst.STARTED and rj1["实际开工时间"] == "2026-12-17T21:01:00+08:00"
assert str(rj1["实际完工时间"]) == "" and str(rj1["完成数量"]) == ""
assert task_row(df, "J2", 20)["报工状态"] == wst.NOT_STARTED
assert task_row(df, "J1", 10)["计划状态"] == "已完成" and task_row(df, "J1", 10)["报工状态"] == wst.NOT_STARTED

# 完工候选只列 J1#20
dopts = list(sb(at, ws.KEY_DONE_SEL).options)
assert len(dopts) == 1 and "J1 第 20 道" in dopts[0] and "V000001" in dopts[0], dopts
assert "实际开工 2026-12-17T21:01:00+08:00" in dopts[0] and "计划 11:00–12:00" in dopts[0], dopts[0]
assert "第 10 道" not in dopts[0]

# 未选完工工序时不出现数量输入与确认按钮
assert not has_ti(at, ws.KEY_DONE_TOTAL) and not has_btn(at, ws.KEY_DONE_BTN)

# 资源仍被占用：J2#20 开工冲突（共用设备 M3）
sopts = list(sb(at, ws.KEY_START_SEL).options)
assert len(sopts) == 1 and "J2 第 20 道" in sopts[0], sopts
sb(at, ws.KEY_START_SEL).set_value("1|J2|20").run()
no_exc(at, "选待开工 J2#20")
assert has_btn(at, ws.KEY_START_BTN)
btn(at, ws.KEY_START_BTN).click()
at.run()
no_exc(at, "未完工时尝试 J2#20 开工")
err = error_text(at)
assert "人机占用冲突" in err and "设备 M3 已被工单 J1 第 20 道占用" in err, err
assert ("J2", 20) not in wst.starts_for_version(1, UI)
assert len(wst.starts_for_version(1, UI)) == 1
assert CALLS["n"] == 0

# 选定已开工工序：显示数量输入与确认按钮
sb(at, ws.KEY_DONE_SEL).set_value("1|J1|20").run()
no_exc(at, "选待完工 J1#20")
txt = all_text(at)
assert "**完工核对**" in txt and "工单 J1 第 20 道" in txt and "实际开工 2026-12-17T21:01:00+08:00" in txt, txt[:1500]
assert has_ti(at, ws.KEY_DONE_TOTAL) and has_ti(at, ws.KEY_DONE_QUAL) and has_ti(at, ws.KEY_DONE_BAD)
btn_label = btn(at, ws.KEY_DONE_BTN).label
assert "确认完工" in btn_label and "V000001 · J1 第 20 道" in btn_label, btn_label
assert "不推断工单交付" in txt

# 非法输入：小数 / 空值 / 数量不等 → 错误可见、不写入、不释放
set_done_inputs(at, "1.5", "2", "1")
click_done(at, "小数完工")
err = error_text(at)
assert "不接受小数" in err and "完成总数" in err, err
assert wst.completions_for_version(1, UI) == {} and "task_completions" not in tables(UI)

set_done_inputs(at, "", "", "")
click_done(at, "空值完工")
err = error_text(at)
assert "不能为空" in err and "完成总数" in err, err
assert wst.completions_for_version(1, UI) == {}

set_done_inputs(at, "-3", "2", "1")
click_done(at, "负数完工")
assert "负数" in error_text(at)

set_done_inputs(at, "0", "0", "0")
click_done(at, "零完成数")
assert "完成总数必须大于 0" in error_text(at)

set_done_inputs(at, "3", "2", "2")
click_done(at, "数量不等完工")
err = error_text(at)
assert "数量不相等" in err, err
assert wst.completions_for_version(1, UI) == {} and len(wst.active_starts_for_version(1, UI)) == 1

# 仍占用：错误后 J2#20 开工仍冲突
assert len(wst.active_starts_for_version(1, UI)) == 1

# 合法数量：3 / 2 / 1 → 持久化并释放资源
t_before = datetime.now().astimezone() - timedelta(seconds=2)
set_done_inputs(at, "3", "2", "1")
click_done(at, "合法完工")
success = success_text(at)
assert "完工已记录" in success and "V000001" in success and "J1 第 20 道" in success, success
assert "人员 W3" in success and "设备 M3" in success, success
assert "完成 3 / 合格 2 / 不合格 1" in success, success
assert "实际完工时间：" in success, success
t_after = datetime.now().astimezone() + timedelta(seconds=2)

comp_ui = wst.completions_for_version(1, UI)
assert set(comp_ui) == {("J1", 20)}, comp_ui
crec = comp_ui[("J1", 20)]
assert (crec["total"], crec["qualified"], crec["unqualified"]) == (3, 2, 1)
assert crec["worker"] == "W3" and crec["machine"] == "M3"
assert t_before <= aware(crec["completed_at"]) <= t_after, (crec["completed_at"], t_before, t_after)
assert crec["completed_at"] in success, "回执应使用首次入库的完工时间"
assert count_rows(UI, "task_completions") == 1
assert wst.active_starts_for_version(1, UI) == {}
assert set(wst.starts_for_version(1, UI)) == {("J1", 20)}, "完工不改开工记录"

df = df_with_cols(at, ws.DISPLAY_COLS)
rj1 = task_row(df, "J1", 20)
assert rj1["报工状态"] == wst.COMPLETED, rj1["报工状态"]
assert rj1["实际开工时间"] == "2026-12-17T21:01:00+08:00", "计划起止/开工时间保持独立"
assert rj1["实际完工时间"] == crec["completed_at"]
assert int(rj1["完成数量"]) == 3 and int(rj1["合格数量"]) == 2 and int(rj1["不合格数量"]) == 1
assert rj1["计划状态"] == "待开工", "计划状态不因完工而改写"
assert rj1["计划开始"] == "11:00" and rj1["计划结束"] == "12:00"
# 完工后候选退出，且数量输入已清空
assert not has_sb(at, ws.KEY_DONE_SEL) or "J1 第 20 道" not in list(sb(at, ws.KEY_DONE_SEL).options)
assert not has_btn(at, ws.KEY_DONE_BTN)
assert "没有可完工工序" in info_text(at), info_text(at)
assert "未开工 3 行、已完工 1 行" in info_text(at), info_text(at)

# 资源释放：J2#20 现在可以开工（共用 M3）
sopts = list(sb(at, ws.KEY_START_SEL).options)
assert len(sopts) == 1 and "J2 第 20 道" in sopts[0], sopts
sb(at, ws.KEY_START_SEL).set_value("1|J2|20").run()
no_exc(at, "完工后选 J2#20")
btn(at, ws.KEY_START_BTN).click()
at.run()
no_exc(at, "完工后 J2#20 开工")
success = success_text(at)
assert "开工已记录" in success and "J2 第 20 道" in success and "人员 W1" in success and "设备 M3" in success, success
assert set(wst.starts_for_version(1, UI)) == {("J1", 20), ("J2", 20)}
assert set(wst.active_starts_for_version(1, UI)) == {("J2", 20)}
# J2 已开工 → 完工候选重新出现 J2
dopts = list(sb(at, ws.KEY_DONE_SEL).options)
assert len(dopts) == 1 and "J2 第 20 道" in dopts[0], dopts
df = df_with_cols(at, ws.DISPLAY_COLS)
assert task_row(df, "J2", 20)["报工状态"] == wst.STARTED
assert task_row(df, "J1", 20)["报工状态"] == wst.COMPLETED
assert CALLS["n"] == 0, "页面报工流程零求解"

# 新会话读回
at2 = make_at()
no_exc(at2, "新会话首屏")
enter_workshop(at2)
no_exc(at2, "新会话车间")
df2 = df_with_cols(at2, ws.DISPLAY_COLS)
assert df2 is not None and len(df2) == 4
r1c = task_row(df2, "J1", 20)
assert r1c["报工状态"] == wst.COMPLETED and r1c["实际完工时间"] == crec["completed_at"]
assert int(r1c["完成数量"]) == 3 and int(r1c["合格数量"]) == 2 and int(r1c["不合格数量"]) == 1
assert r1c["实际开工时间"] == "2026-12-17T21:01:00+08:00"
r2s = task_row(df2, "J2", 20)
assert r2s["报工状态"] == wst.STARTED and r2s["实际开工时间"] == wst.starts_for_version(1, UI)[("J2", 20)]["started_at"]
assert CALLS["n"] == 0
print("[C] 页面主流程：未选不显示表单；非法数量（小数/空/负数/零/不等）逐项提示且不写入不释放；"
      "合法完工 3/2/1 入库（人机取 W3/M3、本地带时区秒级时间、在点击时间区间内）；"
      "重复时间回执用首次值；任务表显示已完工与实绩、计划状态独立；资源释放后 J2#20 开工成功；"
      "新会话读回；全程零求解 OK")

# ================================================================ D 旧页面遇到新发布：完工被拒
STALE = fresh_db("plans_10b2_stale.sqlite3")
ps.DB_PATH = STALE
CALLS["n"] = 0
publish_a(STALE, "run-s1", "A 仅借人员", "2026-12-17T20:00:00+08:00")
STALE_GEN = CALLS["n"]
CORE_STALE = core_rows(STALE)
wst.signoff_version(1, STALE, now="2026-12-17T21:00:00+08:00")
wst.start_task(1, "J1", 20, STALE, now="2026-12-17T21:01:00+08:00")
CALLS["n"] = 0

s1 = make_at()
no_exc(s1, "旧页面首屏")
enter_workshop(s1)
no_exc(s1, "旧页面进入车间")
sb(s1, ws.KEY_DONE_SEL).set_value("1|J1|20").run()
no_exc(s1, "旧页面选完工")
set_done_inputs(s1, "3", "2", "1")
assert has_btn(s1, ws.KEY_DONE_BTN)
assert "V000001" in all_text(s1)

# 另一会话发布 V2 → 最新版切换
c0 = CALLS["n"]
publish_a(STALE, "run-s2", "A 再发布", "2026-12-17T22:10:00+08:00")
pub_calls = CALLS["n"] - c0
assert ps.list_summaries(STALE)[0]["version"] == "V000002"
assert CALLS["n"] == 0 + pub_calls

# 旧页面提交（回调绑定旧版 1）
btn(s1, ws.KEY_DONE_BTN).click()
s1.run()
no_exc(s1, "旧页面提交完工")
err = error_text(s1)
assert "版本已更新" in err and "V000002" in err and "V000001" in err, err
txt = all_text(s1)
assert "V000002" in txt and "主管签收状态：待车间主管签收" in txt, txt[:900]
assert wst.completions_for_version(1, STALE) == {}, "旧版不得写入完工"
assert wst.completions_for_version(2, STALE) == {}, "不得把旧点击转给新版"
assert "task_completions" not in tables(STALE)
assert set(wst.starts_for_version(1, STALE)) == {("J1", 20)}, "旧版开工记录保留"
assert wst.starts_for_version(2, STALE) == {}, "新版没有旧版报工"
assert ps.list_summaries(STALE)[0]["sign_state"] == ps.SIGN_PENDING
assert wst.get_signoff(2, STALE) is None and wst.get_signoff(1, STALE) is not None
assert core_rows(STALE)[:1] == CORE_STALE[:1]
assert has_btn(s1, ws.KEY_SIGN) and btn(s1, ws.KEY_SIGN).label == "模拟车间主管签收 V000002"
assert CALLS["n"] == pub_calls, "旧页面提交不得触发求解"

# 新版签收后可正常开工/完工，与旧版记录互不影响
wst.signoff_version(2, STALE, now="2026-12-17T22:20:00+08:00")
st2 = wst.start_task(2, "J1", 20, STALE, now="2026-12-17T22:21:00+08:00")
rec2 = wst.complete_task(2, "J1", 20, 5, 5, 0, db_path=STALE, now="2026-12-17T22:30:00+08:00")
assert rec2["duplicate"] is False and (rec2["total"], rec2["qualified"], rec2["unqualified"]) == (5, 5, 0)
assert st2["started_at"] == "2026-12-17T22:21:00+08:00"
assert set(wst.completions_for_version(2, STALE)) == {("J1", 20)}
assert wst.completions_for_version(1, STALE) == {}
assert count_rows(STALE, "task_completions") == 1
print(f"[D] 旧页面遇到新发布：完工被拒并提示版本已更新（V000002 待签收、V000001 签收保留）；"
      f"旧版无完工、新版无旧版报工与开工；新版可独立签收/开工/完工；造数求解 {STALE_GEN}，V2 {pub_calls} OK")

# ================================================================ E 事务中途失败回滚 + 去故障重试
TXN = fresh_db("plans_10b2_txn.sqlite3")
ps.DB_PATH = TXN
CALLS["n"] = 0
publish_a(TXN, "run-t1", "A 仅借人员", "2026-12-17T20:00:00+08:00")
TXN_GEN = CALLS["n"]
CORE_TXN = core_rows(TXN)
wst.signoff_version(1, TXN, now="2026-12-17T21:00:00+08:00")
wst.start_task(1, "J1", 20, TXN, now="2026-12-17T21:01:00+08:00")
conn = sqlite3.connect(str(TXN))
conn.execute("CREATE TABLE task_completions (version_id INTEGER NOT NULL, job TEXT NOT NULL,"
             " seq INTEGER NOT NULL, worker TEXT NOT NULL, machine TEXT NOT NULL,"
             " completed_at TEXT NOT NULL, total INTEGER NOT NULL, qualified INTEGER NOT NULL,"
             " unqualified INTEGER NOT NULL, PRIMARY KEY (version_id, job, seq))")
conn.execute("CREATE TRIGGER fail_done BEFORE INSERT ON task_completions "
             "BEGIN SELECT RAISE(ABORT, '模拟完工写入失败'); END")
conn.commit()
conn.close()
CALLS["n"] = 0

att = make_at()
no_exc(att, "事务库首屏")
enter_workshop(att)
no_exc(att, "事务库车间")
sb(att, ws.KEY_DONE_SEL).set_value("1|J1|20").run()
no_exc(att, "事务库选完工")
set_done_inputs(att, "3", "2", "1")
click_done(att, "触发事务失败")
err = error_text(att)
assert "完工写入失败" in err and "模拟完工写入失败" in err, err
assert count_rows(TXN, "task_completions") == 0
assert wst.completions_for_version(1, TXN) == {}
assert set(wst.active_starts_for_version(1, TXN)) == {("J1", 20)}, "失败后资源仍占用"
assert core_rows(TXN) == CORE_TXN
assert CALLS["n"] == 0

# 去故障后重试（输入保留，直接点击确认完工）
conn = sqlite3.connect(str(TXN))
conn.execute("DROP TRIGGER fail_done")
conn.commit()
conn.close()
click_done(att, "去故障后重试")
success = success_text(att)
assert "完工已记录" in success and "完成 3 / 合格 2 / 不合格 1" in success, success
assert count_rows(TXN, "task_completions") == 1
assert set(wst.completions_for_version(1, TXN)) == {("J1", 20)}
assert wst.active_starts_for_version(1, TXN) == {}
assert CALLS["n"] == 0
print(f"[E] 完工写入中途失败：错误可见（含 SQLite 原因）、无半条记录、资源继续占用；去故障后重试成功 OK（造数 {TXN_GEN}）")

# ================================================================ F 最新版损坏：任务区清空、零写入、修复后重试
BAD = fresh_db("plans_10b2_bad.sqlite3")
ps.DB_PATH = BAD
CALLS["n"] = 0
publish_a(BAD, "run-b1", "A 仅借人员", "2026-12-17T20:00:00+08:00")
BAD_GEN = CALLS["n"]
CALLS["n"] = 0
wst.signoff_version(1, BAD, now="2026-12-17T21:00:00+08:00")
wst.start_task(1, "J1", 20, BAD, now="2026-12-17T21:01:00+08:00")
conn = sqlite3.connect(str(BAD))
orig_payload = conn.execute("SELECT payload FROM plan_versions WHERE id=1").fetchone()[0]
conn.execute("UPDATE plan_versions SET payload=? WHERE id=1", ("{broken",))
conn.commit()
conn.close()
BAD_HASH = db_hash(BAD)

atb = make_at()
no_exc(atb, "坏库首屏")
enter_workshop(atb)
no_exc(atb, "坏库进入车间")
txt = all_text(atb)
assert "核验失败" in txt and "V000001" in txt and "任务区已清空" in txt, txt[:800]
assert not has_btn(atb, ws.KEY_DONE_BTN) and not has_btn(atb, ws.KEY_START_BTN)
assert not has_sb(atb, ws.KEY_DONE_SEL)
assert "task_completions" not in tables(BAD)
assert db_hash(BAD) == BAD_HASH
# 直接接口也拒绝
expect_error(lambda: wst.complete_task(1, "J1", 20, 3, 2, 1, db_path=BAD), "核验失败")

# 恢复正文后重试
conn = sqlite3.connect(str(BAD))
conn.execute("UPDATE plan_versions SET payload=? WHERE id=1", (orig_payload,))
conn.commit()
conn.close()
atb.run()
no_exc(atb, "修复后重跑")
assert has_sb(atb, ws.KEY_DONE_SEL)
sb(atb, ws.KEY_DONE_SEL).set_value("1|J1|20").run()
no_exc(atb, "修复后选完工")
set_done_inputs(atb, "3", "2", "1")
click_done(atb, "修复后完工")
success = success_text(atb)
assert "完工已记录" in success, success
assert count_rows(BAD, "task_completions") == 1
print("[F] 最新版损坏：页面显示版本号+核验失败、任务区与报工入口清空、接口拒绝、库文件不变；修复后重试完工成功 OK")

ps.DB_PATH = UI
assert CALLS["n"] == 0, CALLS
print("求解统计：接口库造数 %d + %d，UI 库造数 %d，旧页面库造数 %d + %d，事务库 %d，损坏库 %d，"
      "全部页面/接口报工阶段零求解" % (API_GEN, PUB2, UI_GEN, STALE_GEN, pub_calls, TXN_GEN, BAD_GEN))
print("ALL PASS (10b-2)")
