# -*- coding: utf-8 -*-
"""10b-1 回归：车间主管签收、工序开工报工、旧页面版本防护、损坏与事务回滚（独立临时 SQLite）。"""
import hashlib
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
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
import workshop_store as wst
import workshop_tasks as ws
from streamlit.testing.v1 import AppTest

OUT = ROOT / ".tmp" / "tools" / "out10b1"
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
    """发布记录中不得被签收/开工改写的内容（不含 sign_state）。"""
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


def cb(at, key):
    return next(c for c in at.checkbox if c.key == key)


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
    assert len(hit) == 1, (job, seq, df[["工单", "工序号", "版本号"]])
    return hit.iloc[0]


def candidate_ids(vid, db):
    rec = ps.read_version(vid, db)
    p = rec["payload"]
    df, probs = ws.build_tasks(p, vid)
    assert not probs, probs
    df = ws.attach_report_state(df, wst.starts_for_version(vid, db))
    cand = ws.eligible_candidates(df)
    return [f"{vid}|{r['工单']}|{int(r['工序号'])}" for _, r in cand.iterrows()]


def aware(s):
    d = datetime.fromisoformat(str(s))
    assert d.tzinfo is not None, s
    return d


# ================================================================ 0 造数（主库：V1/V2/V3）
TMPDB = fresh_db("plans_10b1_main.sqlite3")
ps.DB_PATH = TMPDB
CALLS["n"] = 0
publish_a(TMPDB, "run-a1", "A 仅借人员", "2026-12-17T20:00:00+08:00")
publish_b(TMPDB, "run-b1", "B 仅借设备", "2026-12-17T20:05:00+08:00")
publish_a_base(TMPDB, "run-a2", "A 原计划", "2026-12-17T20:10:00+08:00")
GEN_CALLS = CALLS["n"]
assert tables(TMPDB) == {"plan_versions"}, tables(TMPDB)
CORE0 = core_rows(TMPDB)
H0 = db_hash(TMPDB)
CALLS["n"] = 0
print(f"[0] 造数完成 V1/V2/V3（旧结构库仅 plan_versions）；造数求解 {GEN_CALLS} 次")

# ================================================================ A 未签收开工被拦
at = make_at()
no_exc(at, "首屏")
enter_workshop(at)
no_exc(at, "进入车间任务")
txt = all_text(at)
assert "合成案例 · 车间任务" in txt, txt[:400]
assert "最新发布版" in txt and "V000003" in txt, txt[:600]
assert "主管签收状态：待车间主管签收" in txt
assert "签收状态：待车间主管签收；待主管签收，仅供核对" in txt
assert has_btn(at, ws.KEY_SIGN)
assert btn(at, ws.KEY_SIGN).label == "模拟车间主管签收 V000003", btn(at, ws.KEY_SIGN).label

df4 = df_with_cols(at, ws.DISPLAY_COLS)
assert df4 is not None and len(df4) == 4, None if df4 is None else df4
assert set(df4["报工状态"]) == {wst.NOT_STARTED}
assert all(str(v).strip() in ("", "None", "nan") for v in df4["实际开工时间"])
assert int((df4["冻结"] == "冻结").sum()) == 2
assert set(zip(df4["工单"].astype(str), df4["工序号"].astype(int))) == {
    ("J1", 10), ("J1", 20), ("J2", 10), ("J2", 20)}

opts = list(sb(at, ws.KEY_START_SEL).options)
assert len(opts) == 2 and all("第 20 道" in o for o in opts), opts
assert all("第 10 道" not in o for o in opts), opts
for o in opts:
    assert "V000003" in o and "钻" in o and "设备 M3" in o and "计划人员 W1" in o, o
assert any("12:00–13:00" in o for o in opts) and any("13:00–14:30" in o for o in opts), opts

sb(at, ws.KEY_START_SEL).set_value("3|J1|20")
at.run()
no_exc(at, "选择 J1 #20")
assert sb(at, ws.KEY_START_SEL).value == "3|J1|20"
assert has_btn(at, ws.KEY_START_BTN)
assert btn(at, ws.KEY_START_BTN).label == "确认开工　V000003 · J1 第 20 道"
txt = all_text(at)
assert "开工核对" in txt and "设备 M3" in txt and "计划人员 W1" in txt, txt
assert "计划起止 12:00–13:00" in txt

btn(at, ws.KEY_START_BTN).click()
at.run()
no_exc(at, "未签收开工")
err = error_text(at)
assert "尚未签收" in err and "待车间主管签收" in err, err
assert wst.starts_for_version(3, TMPDB) == {}
assert tables(TMPDB) == {"plan_versions"}
assert db_hash(TMPDB) == H0
print("[A] 未签收开工被拦截；4 道工序可核对；候选只有 J1/J2 第 20 道；零写入 OK")

# ================================================================ B 签收 V000003 + 重复签收
t0 = datetime.now(timezone.utc) - timedelta(seconds=2)
btn(at, ws.KEY_SIGN).click()
at.run()
t1 = datetime.now(timezone.utc) + timedelta(seconds=2)
no_exc(at, "签收 V000003")
so = wst.get_signoff(3, TMPDB)
assert so is not None and so["role"] == wst.SIGN_ROLE, so
assert t0 <= aware(so["signed_at"]) <= t1, (so, t0, t1)
suc = success_text(at)
assert "已签收" in suc and "签收角色：模拟车间主管" in suc and so["signed_at"] in suc, suc
assert f"签收时间：{so['signed_at']}" in suc
assert not has_btn(at, ws.KEY_SIGN)
states = {s["version"]: s["sign_state"] for s in ps.list_summaries(TMPDB)}
assert states["V000003"] == wst.SIGN_SIGNED and states["V000001"] == ps.SIGN_PENDING \
    and states["V000002"] == ps.SIGN_PENDING, states
dup_sign = wst.signoff_version(3, TMPDB, now="2099-01-01T00:00:00+08:00")
assert dup_sign["duplicate"] is True and dup_sign["signed_at"] == so["signed_at"] \
    and dup_sign["role"] == so["role"], dup_sign
assert count_rows(TMPDB, "version_signoffs") == 1
assert tables(TMPDB) == {"plan_versions", "version_signoffs"}
assert core_rows(TMPDB) == CORE0
print("[B] V000003 签收成功（角色、时区时间）；重复签收仅 1 条且时间/角色一致；V1/V2 仍待签收；payload 未变 OK")

# ================================================================ C 候选核对 + 筛选
df4 = df_with_cols(at, ws.DISPLAY_COLS)
assert df4 is not None and len(df4) == 4
assert set(df4["报工状态"]) == {wst.NOT_STARTED}

sb(at, ws.KEY_PERSON).set_value("W2")
at.run()
no_exc(at, "筛选 W2")
df1 = df_with_cols(at, ws.DISPLAY_COLS)
assert df1 is not None and len(df1) == 1, None if df1 is None else df1
assert str(df1.iloc[0]["工单"]) == "J2" and int(df1.iloc[0]["工序号"]) == 10
assert not has_sb(at, ws.KEY_START_SEL)
inf = info_text(at)
assert "当前筛选结果中没有可开工工序" in inf, inf
assert "冻结 1 行" in inf and "计划状态非“待开工” 1 行" in inf, inf

sb(at, ws.KEY_PERSON).set_value(ws.FILTER_ALL)
at.run()
df4 = df_with_cols(at, ws.DISPLAY_COLS)
assert df4 is not None and len(df4) == 4
assert has_sb(at, ws.KEY_START_SEL)

sb(at, ws.KEY_STATUS).set_value("待开工")
at.run()
df2 = df_with_cols(at, ws.DISPLAY_COLS)
assert df2 is not None and len(df2) == 2 and set(df2["计划状态"]) == {"待开工"}, df2
sb(at, ws.KEY_STATUS).set_value(ws.FILTER_ALL)
at.run()
df4 = df_with_cols(at, ws.DISPLAY_COLS)
assert df4 is not None and len(df4) == 4
print("[C] 候选仅两道第 20 道；W2 筛选 1 行无候选并给出原因；待开工筛选 2 行 OK")

# ================================================================ D 选择 J1#20 并确认开工
sb(at, ws.KEY_START_SEL).set_value("3|J1|20")
at.run()
no_exc(at, "重选 J1 #20")
assert has_btn(at, ws.KEY_START_BTN)
t0 = datetime.now(timezone.utc) - timedelta(seconds=2)
btn(at, ws.KEY_START_BTN).click()
at.run()
t1 = datetime.now(timezone.utc) + timedelta(seconds=2)
no_exc(at, "开工 J1 #20")
starts = wst.starts_for_version(3, TMPDB)
assert set(starts.keys()) == {("J1", 20)}, starts
rec = starts[("J1", 20)]
assert rec["worker"] == "W1" and rec["machine"] == "M3", rec
assert t0 <= aware(rec["started_at"]) <= t1, (rec, t0, t1)
suc = success_text(at)
assert "开工已记录" in suc and "人员 W1" in suc and "设备 M3" in suc \
    and rec["started_at"] in suc, suc
df = df_with_cols(at, ws.DISPLAY_COLS)
r20 = task_row(df, "J1", 20)
assert r20["报工状态"] == wst.STARTED and r20["实际开工时间"] == rec["started_at"]
assert r20["计划开始"] == "12:00" and r20["计划结束"] == "13:00"
assert r20["设备"] == "M3" and r20["计划人员"] == "W1"
for job in ("J1", "J2"):
    r10 = task_row(df, job, 10)
    assert r10["冻结"] == "冻结" and r10["报工状态"] == wst.NOT_STARTED
opts = list(sb(at, ws.KEY_START_SEL).options)
assert len(opts) == 1 and "J2 第 20 道" in opts[0], opts
assert not has_btn(at, ws.KEY_START_BTN)
assert core_rows(TMPDB) == CORE0
H1 = db_hash(TMPDB)

btn(at, ws.KEY_REFRESH).click()
at.run()
no_exc(at, "刷新任务")
df = df_with_cols(at, ws.DISPLAY_COLS)
rc = task_row(df, "J1", 20)
assert rc["报工状态"] == wst.STARTED and rc["实际开工时间"] == rec["started_at"]
assert db_hash(TMPDB) == H1

at2 = make_at()
no_exc(at2, "新会话首屏")
enter_workshop(at2)
no_exc(at2, "新会话车间任务")
df2 = df_with_cols(at2, ws.DISPLAY_COLS)
rc2 = task_row(df2, "J1", 20)
assert rc2["报工状态"] == wst.STARTED and rc2["实际开工时间"] == rec["started_at"]
assert not has_btn(at2, ws.KEY_SIGN) and "已签收" in success_text(at2)
print("[D] J1#20 开工记录 (3,J1,20) M3/W1 与点击时刻一致；刷新/新会话可见；计划 12:00–13:00 保留；零求解 OK")

# ================================================================ E 重复提交 + 占用冲突
assert CALLS["n"] == 0
dup_start = wst.start_task(3, "J1", 20, TMPDB, now="2099-01-01T00:00:00+08:00")
assert dup_start["duplicate"] is True and dup_start["started_at"] == rec["started_at"], dup_start
assert dup_start["worker"] == "W1" and dup_start["machine"] == "M3"
assert count_rows(TMPDB, "task_starts") == 1

try:
    wst.start_task(3, "J2", 20, TMPDB)
    raise AssertionError("J2#20 应提示占用冲突")
except wst.WorkshopError as exc:
    msg = str(exc)
    assert "人机占用冲突" in msg, msg
    assert "设备 M3 已被工单 J1 第 20 道占用" in msg, msg
    assert "人员 W1 已被工单 J1 第 20 道占用" in msg, msg
assert set(wst.starts_for_version(3, TMPDB).keys()) == {("J1", 20)}

try:
    wst.start_task(3, "J1", 10, TMPDB)
    raise AssertionError("冻结工序应被拦截")
except wst.WorkshopError as exc:
    assert "冻结工序" in str(exc), str(exc)

sb(at2, ws.KEY_START_SEL).set_value("3|J2|20")
at2.run()
no_exc(at2, "选择 J2 #20")
assert has_btn(at2, ws.KEY_START_BTN)
btn(at2, ws.KEY_START_BTN).click()
at2.run()
no_exc(at2, "冲突开工")
err = error_text(at2)
assert "人机占用冲突" in err and "J1 第 20 道" in err, err
df2 = df_with_cols(at2, ws.DISPLAY_COLS)
assert task_row(df2, "J2", 20)["报工状态"] == wst.NOT_STARTED
assert set(wst.starts_for_version(3, TMPDB).keys()) == {("J1", 20)}
assert count_rows(TMPDB, "task_starts") == 1
assert core_rows(TMPDB) == CORE0
print("[E] 重复开工返回首次记录（时间不变）；J2#20 占用冲突（设备 M3 + 人员 W1 均提示）无记录；冻结/非待开工拦截 OK")

# ================================================================ F 历史当前计划按库重读签收状态（同一会话）
meta_cached = sget(at, hp.SS_CUR_META)
assert meta_cached and meta_cached.get("sign_state") == ps.SIGN_PENDING, meta_cached
radio(at, "sch_scene").set_value(hp.SCENE_HISTORY)
at.run()
no_exc(at, "历史页")
txt = all_text(at)
assert "当前计划" in txt and "签收状态 已签收" in txt, txt[:1500]
lst = None
for d in scene_tab(at).dataframe:
    if list(d.value.columns) == ["版本号", "工况", "方案", "发布时间", "同工况上一版", "签收状态"]:
        lst = d.value
assert lst is not None
assert lst[lst["版本号"] == "V000003"].iloc[0]["签收状态"] == "已签收"
assert lst[lst["版本号"] == "V000001"].iloc[0]["签收状态"] == "待车间主管签收"
fresh_meta = sget(at, hp.SS_CUR_META)
assert fresh_meta["sign_state"] == wst.SIGN_SIGNED, fresh_meta
print("[F] 会话缓存的旧“待签收”在历史页重绘后按库更新为“已签收”，列表同步 OK")

# 新版发布后：旧版签收/开工可按原键查回；新版独立待签收、无旧版报工记录
c0 = CALLS["n"]
publish_b(TMPDB, "run-b2", "B 新版", "2026-12-17T20:40:00+08:00")
main_pub_calls = CALLS["n"] - c0
assert wst.get_signoff(3, TMPDB)["signed_at"] == so["signed_at"]
assert wst.starts_for_version(3, TMPDB) == {("J1", 20): rec}
assert wst.get_signoff(4, TMPDB) is None
assert wst.starts_for_version(4, TMPDB) == {}
assert ps.list_summaries(TMPDB)[0]["version"] == "V000004"
assert ps.list_summaries(TMPDB)[0]["sign_state"] == ps.SIGN_PENDING
assert core_rows(TMPDB)[:3] == CORE0
print(f"[F2] 主库新发布 V000004（求解 {main_pub_calls} 次）：V3 签收/开工可查回，V4 待签收且无旧版报工 OK")
assert CALLS["n"] == main_pub_calls
print("报工 UI 阶段求解计数 = 0")

# ================================================================ G 损坏最新版：错误可见、无写入、修复后重试
BAD = fresh_db("plans_10b1_corrupt.sqlite3")
ps.DB_PATH = BAD
c0 = CALLS["n"]
publish_a(BAD, "run-c1", "A 仅借人员", "2026-12-17T21:00:00+08:00")
g_pub_calls = CALLS["n"] - c0
conn = sqlite3.connect(str(BAD))
orig_payload = conn.execute("SELECT payload FROM plan_versions WHERE id=1").fetchone()[0]
conn.execute("UPDATE plan_versions SET payload=? WHERE id=1", ("{broken",))
conn.commit()
conn.close()
BAD_HASH = db_hash(BAD)

atb = make_at()
no_exc(atb, "损坏库首屏")
enter_workshop(atb)
no_exc(atb, "损坏库车间任务")
txt = all_text(atb)
assert "V000001" in txt and "核验失败" in txt, txt[:600]
assert df_with_cols(atb, ws.DISPLAY_COLS) is None
assert not has_btn(atb, ws.KEY_SIGN) and not has_btn(atb, ws.KEY_START_BTN)
for call in (lambda: wst.signoff_version(1, BAD), lambda: wst.start_task(1, "J1", 20, BAD)):
    try:
        call()
        raise AssertionError("损坏版本应被拦截")
    except wst.WorkshopError as exc:
        assert "核验失败" in str(exc), str(exc)
assert tables(BAD) == {"plan_versions"}
assert db_hash(BAD) == BAD_HASH

conn = sqlite3.connect(str(BAD))
conn.execute("UPDATE plan_versions SET payload=? WHERE id=1", (orig_payload,))
conn.commit()
conn.close()
atb.run()
no_exc(atb, "修复后重跑")
assert has_btn(atb, ws.KEY_SIGN) and btn(atb, ws.KEY_SIGN).label == "模拟车间主管签收 V000001"
btn(atb, ws.KEY_SIGN).click()
atb.run()
no_exc(atb, "修复后签收")
assert wst.get_signoff(1, BAD)["role"] == wst.SIGN_ROLE
cid = candidate_ids(1, BAD)[0]
sb(atb, ws.KEY_START_SEL).set_value(cid)
atb.run()
no_exc(atb, "修复后选择工序")
btn(atb, ws.KEY_START_BTN).click()
atb.run()
no_exc(atb, "修复后开工")
assert len(wst.starts_for_version(1, BAD)) == 1
print("[G] 最新版损坏：错误可见、任务区清空、签收/开工被拦、零写入；修复后签收+开工可重试 OK")

# ================================================================ H 事务中途失败：整笔回滚、去故障后重试
TXN = fresh_db("plans_10b1_txn.sqlite3")
ps.DB_PATH = TXN
c0 = CALLS["n"]
publish_a(TXN, "run-t1", "A 仅借人员", "2026-12-17T21:10:00+08:00")
h_pub_calls = CALLS["n"] - c0
conn = sqlite3.connect(str(TXN))
conn.execute("CREATE TABLE version_signoffs (version_id INTEGER PRIMARY KEY,"
             " role TEXT NOT NULL, signed_at TEXT NOT NULL)")
conn.execute("CREATE TRIGGER fail_signoff BEFORE INSERT ON version_signoffs "
             "BEGIN SELECT RAISE(ABORT, '模拟签收写入失败'); END")
conn.commit()
conn.close()

att = make_at()
no_exc(att, "事务库首屏")
enter_workshop(att)
no_exc(att, "事务库车间")
btn(att, ws.KEY_SIGN).click()
att.run()
no_exc(att, "事务失败签收")
err = error_text(att)
assert "签收写入失败" in err and "模拟签收写入失败" in err, err
assert ps.list_summaries(TXN)[0]["sign_state"] == ps.SIGN_PENDING
assert wst.get_signoff(1, TXN) is None
assert count_rows(TXN, "version_signoffs") == 0

conn = sqlite3.connect(str(TXN))
conn.execute("DROP TRIGGER fail_signoff")
conn.commit()
conn.close()
btn(att, ws.KEY_SIGN).click()
att.run()
no_exc(att, "去故障后签收重试")
assert wst.get_signoff(1, TXN)["role"] == wst.SIGN_ROLE
assert ps.list_summaries(TXN)[0]["sign_state"] == wst.SIGN_SIGNED

conn = sqlite3.connect(str(TXN))
conn.execute("CREATE TABLE task_starts (version_id INTEGER NOT NULL, job TEXT NOT NULL,"
             " seq INTEGER NOT NULL, worker TEXT NOT NULL, machine TEXT NOT NULL,"
             " started_at TEXT NOT NULL, PRIMARY KEY (version_id, job, seq))")
conn.execute("CREATE TRIGGER fail_start BEFORE INSERT ON task_starts "
             "BEGIN SELECT RAISE(ABORT, '模拟开工写入失败'); END")
conn.commit()
conn.close()
cid = candidate_ids(1, TXN)[0]
sb(att, ws.KEY_START_SEL).set_value(cid)
att.run()
no_exc(att, "事务失败选择工序")
btn(att, ws.KEY_START_BTN).click()
att.run()
no_exc(att, "事务失败开工")
err = error_text(att)
assert "开工写入失败" in err and "模拟开工写入失败" in err, err
assert count_rows(TXN, "task_starts") == 0
assert wst.starts_for_version(1, TXN) == {}
assert wst.get_signoff(1, TXN) is not None

conn = sqlite3.connect(str(TXN))
conn.execute("DROP TRIGGER fail_start")
conn.commit()
conn.close()
cid = candidate_ids(1, TXN)[0]
sb(att, ws.KEY_START_SEL).set_value(cid)
att.run()
no_exc(att, "去故障后选择工序")
btn(att, ws.KEY_START_BTN).click()
att.run()
no_exc(att, "去故障后开工重试")
assert len(wst.starts_for_version(1, TXN)) == 1
print("[H] 签收/开工中途失败：整笔回滚（sign_state 仍待签收、无半条记录、错误可见）；去故障后重试成功 OK")

# ================================================================ I 旧页面遇到新发布：签收/开工均提示版本已更新
STALE = fresh_db("plans_10b1_stale.sqlite3")
ps.DB_PATH = STALE
c0 = CALLS["n"]
publish_a(STALE, "run-s1", "A 仅借人员", "2026-12-17T21:20:00+08:00")
publish_b(STALE, "run-s2", "B 仅借设备", "2026-12-17T21:21:00+08:00")
publish_a_base(STALE, "run-s3", "A 原计划", "2026-12-17T21:22:00+08:00")
stale_gen = CALLS["n"] - c0

s1 = make_at()
no_exc(s1, "旧页面首屏")
enter_workshop(s1)
no_exc(s1, "旧页面进入车间")
assert btn(s1, ws.KEY_SIGN).label == "模拟车间主管签收 V000003"

c1 = CALLS["n"]
publish_b(STALE, "run-s4", "B 新版", "2026-12-17T21:23:00+08:00")
v4_calls = CALLS["n"] - c1

# 旧页面（仍显示 V3 的签收按钮）提交签收
btn(s1, ws.KEY_SIGN).click()
s1.run()
no_exc(s1, "旧页面提交签收")
err = error_text(s1)
assert "版本已更新" in err and "V000004" in err and "V000003" in err, err
txt = all_text(s1)
assert "V000004" in txt and "主管签收状态：待车间主管签收" in txt, txt[:800]
assert btn(s1, ws.KEY_SIGN).label == "模拟车间主管签收 V000004"
assert wst.get_signoff(3, STALE) is None and wst.get_signoff(4, STALE) is None
assert tables(STALE) == {"plan_versions"}
assert {s["version"]: s["sign_state"] for s in ps.list_summaries(STALE)}["V000004"] \
    == ps.SIGN_PENDING
assert CALLS["n"] == c1 + v4_calls

# 历史页当前计划：发布回执外，另一会话（s_hist）先读到 V4 待签收
s_hist = make_at()
no_exc(s_hist, "历史会话首屏")
radio(s_hist, "sch_scene").set_value(hp.SCENE_HISTORY)
s_hist.run()
no_exc(s_hist, "历史会话")
assert "签收状态 待车间主管签收" in all_text(s_hist), all_text(s_hist)[:1200]

# 当前页（已刷新到 V4）签收 V4
btn(s1, ws.KEY_SIGN).click()
s1.run()
no_exc(s1, "签收 V4")
so4 = wst.get_signoff(4, STALE)
assert so4 is not None and so4["role"] == wst.SIGN_ROLE
assert wst.get_signoff(3, STALE) is None
success_text_4 = success_text(s1)
assert "已签收" in success_text_4 and so4["signed_at"] in success_text_4, success_text_4

s_hist.run()
no_exc(s_hist, "历史会话重绘")
txt_h = all_text(s_hist)
assert "签收状态 已签收" in txt_h, txt_h[:1200]
meta_h = sget(s_hist, hp.SS_CUR_META)
assert meta_h["sign_state"] == wst.SIGN_SIGNED and meta_h["version_id"] == 4, meta_h

# 旧页面（V4 已签收）选定工序并显示确认按钮，随后另一会话发布 V5
cid4 = candidate_ids(4, STALE)[0]
sb(s1, ws.KEY_START_SEL).set_value(cid4)
s1.run()
no_exc(s1, "旧页面选择 V4 工序")
assert has_btn(s1, ws.KEY_START_BTN)

c2 = CALLS["n"]
publish_a_base(STALE, "run-s5", "A 再发布", "2026-12-17T21:24:00+08:00")
v5_calls = CALLS["n"] - c2
assert ps.list_summaries(STALE)[0]["version"] == "V000005"

btn(s1, ws.KEY_START_BTN).click()
s1.run()
no_exc(s1, "旧页面提交开工")
err = error_text(s1)
assert "版本已更新" in err and "V000005" in err and "V000004" in err, err
txt = all_text(s1)
assert "V000005" in txt and "主管签收状态：待车间主管签收" in txt, txt[:800]
assert btn(s1, ws.KEY_SIGN).label == "模拟车间主管签收 V000005"
assert wst.starts_for_version(4, STALE) == {} and wst.starts_for_version(5, STALE) == {}
assert "task_starts" not in tables(STALE) or count_rows(STALE, "task_starts") == 0
assert wst.get_signoff(4, STALE) is not None and wst.get_signoff(5, STALE) is None
assert ps.list_summaries(STALE)[0]["sign_state"] == ps.SIGN_PENDING
assert core_rows(STALE)[:5]  # 记录未损
assert CALLS["n"] == c2 + v5_calls
print(f"[I] 旧页面签收/开工均提示版本已更新（V4/V5 待签收、旧版签收可查、新版无报工）；"
      f"历史当前计划跨会话重绘同步；造数 {stale_gen} 次、V4 {v4_calls} 次、V5 {v5_calls} 次 OK")

# ================================================================ J 发布回执重绘：另一会话签收后重读状态
REC = fresh_db("plans_10b1_receipt.sqlite3")
ps.DB_PATH = REC
c0 = CALLS["n"]
atr = make_at()
no_exc(atr, "回执会话首屏")
radio(atr, "sch_scene").set_value("方案对比")
atr.run()
no_exc(atr, "进入方案对比")
btn(atr, dp.BTN_KEY).click()
atr.run()
no_exc(atr, "一键对比")
receipt_solves = CALLS["n"] - c0
assert receipt_solves > 0 and sget(atr, dp.SS_BASE) is not None

ti(atr, dp.SS_PUB_REASON).set_value("测试发布：A 工况")
atr.run()
cb(atr, dp.SS_PUB_OK).set_value(True)
atr.run()
btn(atr, dp.SS_PUB_SUBMIT).click()
atr.run()
no_exc(atr, "确认发布")
rec_pub = sget(atr, dp.SS_PUB_RECEIPT)
assert rec_pub is not None and rec_pub["version"] == "V000001", rec_pub
suc = success_text(atr)
assert "已发布：版本号 V000001" in suc and "待车间主管签收" in suc, suc

ats = make_at()
no_exc(ats, "签收会话首屏")
enter_workshop(ats)
no_exc(ats, "签收会话车间")
btn(ats, ws.KEY_SIGN).click()
ats.run()
no_exc(ats, "另一会话签收 V1")

c1 = CALLS["n"]
atr.run()
no_exc(atr, "回执页重绘")
suc = success_text(atr)
assert "已发布：版本号 V000001" in suc and "已签收" in suc, suc
assert "待车间主管签收" not in suc, suc
assert CALLS["n"] == c1
print(f"[J] 发布回执重绘按版本重读签收状态（另一会话签收后显示已签收）；对比造数求解 {receipt_solves} 次 OK")

ps.DB_PATH = TMPDB
assert CALLS["n"] == (stale_gen + v4_calls + v5_calls + main_pub_calls + receipt_solves + g_pub_calls + h_pub_calls), CALLS
print("求解统计：主库造数 %d，报工/查看 UI 阶段 0，主库新版 %d，旧页面造数 %d，V4 %d，V5 %d，回执对比 %d，损坏库造数 %d，事务库造数 %d"
      % (GEN_CALLS, main_pub_calls, stale_gen, v4_calls, v5_calls, receipt_solves, g_pub_calls, h_pub_calls))
print("ALL PASS (10b-1)")
