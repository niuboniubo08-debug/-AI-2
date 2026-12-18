# -*- coding: utf-8 -*-
"""09g-2 回归：已发布计划历史查看与恢复（独立临时 SQLite，零求解、零写入）。"""
import copy
import json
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
import machine_trial as mt
import plan_compare as pc
import plan_history as hp
import plan_store as ps
import sched_core as sc
from streamlit.testing.v1 import AppTest

OUT = ROOT / ".tmp" / "tools" / "out09g2"
OUT.mkdir(parents=True, exist_ok=True)


def fresh_db(name):
    p = OUT / name
    if p.exists():
        p.unlink()
    return p


TMPDB = fresh_db("plans_g2.sqlite3")
ps.DB_PATH = TMPDB

CALLS = {"n": 0}
_orig_build = pc.build_plan


def counted(*args, **kwargs):
    CALLS["n"] += 1
    return _orig_build(*args, **kwargs)


pc.build_plan = counted

CASE_A, CASE_B = dp.CASE_A, dp.CASE_B


def build_three(db):
    outA = dp.run_compare(CASE_A)
    row_w = next(r for r in outA["rows"] if r["kind"] == "worker" and r["usable"])
    ps.publish_version(case_code="A", case_label=CASE_A, run_id="run-a1",
                       row=row_w, base=outA["base"], reason="A 首次借人员",
                       db_path=db, now="2026-12-17T12:00:00+08:00")
    outB = dp.run_compare(CASE_B)
    row_d = next(r for r in outB["rows"] if r["kind"] == "device" and r["usable"])
    ps.publish_version(case_code="B", case_label=CASE_B, run_id="run-b1",
                       row=row_d, base=outB["base"], reason="B 首次借设备",
                       db_path=db, now="2026-12-17T12:05:00+08:00")
    outA2 = dp.run_compare(CASE_A)
    base_r = dp.base_row(outA2["base"])
    ps.publish_version(case_code="A", case_label=CASE_A, run_id="run-a2",
                       row=base_r, base=outA2["base"], reason="A 重新对比后发布原计划",
                       db_path=db, now="2026-12-17T12:10:00+08:00")


def dump_db(db):
    conn = sqlite3.connect(str(db))
    rows = conn.execute(
        "SELECT id, case_code, case_label, run_id, plan_kind, plan_name, published_at,"
        " role, reason, sign_state, prev_version_id, payload"
        " FROM plan_versions ORDER BY id").fetchall()
    conn.close()
    return rows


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


def df_with_cols(at, cols):
    for d in scene_tab(at).dataframe:
        v = d.value
        if list(v.columns) == list(cols):
            return v
    return None


LIST_COLS = ["版本号", "工况", "方案", "发布时间", "同工况上一版", "签收状态"]
JOB_COLS = ["工单", "权重", "要求交期", "预计完工", "延期分钟", "按时状态"]
OP_COLS = ["工单", "工序号", "工种", "设备", "人员", "开始", "结束", "工时分钟",
           "开始分钟", "结束分钟", "状态", "冻结"]
CHANGE_COLS = mt.CHANGE_COLS


def op_row(df_op, job, seq):
    hit = df_op[(df_op["工单"] == job) & (df_op["工序号"].astype(int) == int(seq))]
    assert len(hit) == 1, (job, seq)
    return hit.iloc[0]


def enter_history(at):
    radio(at, "sch_scene").set_value(hp.SCENE_HISTORY)
    at.run()
    no_exc(at, "切到已发布计划")


# ================================================================ 准备三版
build_three(TMPDB)
DB_MAIN = dump_db(TMPDB)
assert [r[0] for r in DB_MAIN] == [1, 2, 3]
assert DB_MAIN[0][10] is None and DB_MAIN[1][10] is None and DB_MAIN[2][10] == 1
print("[0] 三版准备 OK（V1 A 仅借人员 / V2 B 仅借设备 / V3 A 原计划）")

# ================================================================ A 纯函数
sums = ps.list_summaries(TMPDB)
assert [s["version"] for s in sums] == ["V000003", "V000002", "V000001"]
assert [s["case_code"] for s in sums] == ["A", "B", "A"]
assert sums[0]["prev_version"] == "V000001" and sums[1]["prev_version"] is None
assert all("payload" not in s for s in sums), "摘要查询不应解析正文"
assert len(ps.list_versions(TMPDB)) == 3, "原有 list_versions 接口保持可用"

exp = {
    1: ("2/2", 0.0, "13:30", 2, "M3", "W3"),
    2: ("2/2", 0.0, "14:30", 2, "M4", "W1"),
    3: ("0/2", 240.0, "14:30", 0, "M3", "W1"),
}
for vid, (ot, wt, mk, ch, mach, wrk) in exp.items():
    ok, info, err = hp.load_and_verify(vid, TMPDB)
    assert ok and info and not err, (vid, err)
    p = info["plan"]
    m = p["metrics"]
    assert m["on_time"] == ot and m["weighted_tardiness"] == wt and m["makespan_hhmm"] == mk
    assert len(p["snapshot"]["orders"]) == 2 and len(p["rows"]) == 4
    assert len(info["frozen"]) == 2
    j = next(r for r in p["rows"] if r["job"] == "J1" and int(r["seq"]) == 20)
    assert j["machine"] == mach and j["worker"] == wrk, (vid, j)
    assert len(info["record"]["payload"]["changes"]) == ch

# 身份/冻结/指标篡改均能拦截
ok, info, err = hp.load_and_verify(999, TMPDB)
assert not ok and "不存在" in err
rec1 = ps.read_version(1, TMPDB)
bad = copy.deepcopy(rec1)
bad["version_id"] = 2
ok, _, err = hp.verify_record(bad, version_id=1)
assert not ok and "版本号与请求不一致" in err
bad = copy.deepcopy(rec1)
for op in bad["payload"]["frozen_rows"]:
    if op["job"] == "J1" and int(op["seq"]) == 10:
        op["machine"] = "M9"
ok, _, err = hp.verify_record(bad, version_id=1)
assert not ok and "冻结工序" in err and "被改动" in err, err
bad = copy.deepcopy(rec1)
bad["payload"]["metrics"]["weighted_tardiness"] = 7
ok, _, err = hp.verify_record(bad, version_id=1)
assert not ok and "已存交期与重算不一致" in err, err
bad = copy.deepcopy(rec1)
bad["payload"]["state"]["usable"] = False
ok, _, err = hp.verify_record(bad, version_id=1)
assert not ok and "不可用" in err, err
bad = copy.deepcopy(rec1)
bad["payload"].pop("base_snapshot")
ok, _, err = hp.verify_record(bad, version_id=1)
assert not ok and "缺少字段" in err and "base_snapshot" in err, err

# sync_receipt：旧回执不得把当前计划回退
ss_u = {hp.SS_CUR_ID: 2, hp.SS_CUR_PLAN: {"x": 2}, hp.SS_CUR_META: {"version": "V000002"},
        hp.SS_SEEN: [], hp.SS_ERR: ""}
ss_u[dp.SS_PUB_RECEIPT] = rec1
hp.sync_receipt(ss_u)
assert ss_u[hp.SS_CUR_ID] == 2 and ss_u[hp.SS_CUR_PLAN] == {"x": 2}
assert 1 in ss_u[hp.SS_SEEN]
print("[A] 纯函数核验 OK")

# ================================================================ B 新会话：启动恢复与筛选
before = CALLS["n"]
at = make_at()
no_exc(at, "首屏")
assert CALLS["n"] == before, "启动初始化不应求解"
r = radio(at, "sch_scene")
assert r.value == "备用设备调配"
assert r.options == ["备用设备调配", "人员调配", "方案对比", "已发布计划", "车间任务"], r.options
assert sget(at, hp.SS_CUR_ID) == 3 and sget(at, hp.SS_CUR_META)["version"] == "V000003"

enter_history(at)
assert CALLS["n"] == before
txt = all_text(at)
assert "合成案例 · 已发布计划" in txt
assert "当前计划" in txt and "版本 V000003" in txt and "工况 A" in txt and "方案 原计划" in txt
assert "按时单数 0/2" in txt and "加权延期 240.0" in txt and "最晚完工 14:30" in txt
assert "待车间主管签收" in txt, txt

flt = sb(at, hp.SS_FILTER_W)
assert flt.options == ["全部", "A", "B"] and flt.value == "全部"
vsb = sb(at, hp.SS_VIEW_W)
assert vsb.options == ["V000003", "V000002", "V000001"], vsb.options
assert vsb.value == "V000003"
lst = df_with_cols(at, LIST_COLS)
assert lst is not None and list(lst["版本号"]) == ["V000003", "V000002", "V000001"]
assert list(lst["工况"]) == ["A", "B", "A"]
assert list(lst["方案"]) == ["原计划", "仅借设备", "仅借人员"]
assert list(lst["同工况上一版"]) == ["V000001", "—", "—"]
assert set(lst["签收状态"]) == {"待车间主管签收"}
assert all(len(str(x)) > 0 for x in lst["发布时间"])
job = df_with_cols(at, JOB_COLS)
op = df_with_cols(at, OP_COLS)
assert job is not None and len(job) == 2
assert op is not None and len(op) == 4 and int((op["冻结"] == "冻结").sum()) == 2
assert "没有工序变动" in txt
assert not has_btn(at, hp.BTN_RESTORE), "已是当前版本不应出现恢复按钮"

flt.set_value("A")
at.run()
no_exc(at, "筛选 A")
assert list(sb(at, hp.SS_VIEW_W).options) == ["V000003", "V000001"]
assert sb(at, hp.SS_VIEW_W).value == "V000003"
assert list(df_with_cols(at, LIST_COLS)["版本号"]) == ["V000003", "V000001"]

flt = sb(at, hp.SS_FILTER_W)
flt.set_value("B")
at.run()
no_exc(at, "筛选 B")
assert list(sb(at, hp.SS_VIEW_W).options) == ["V000002"]
assert sb(at, hp.SS_VIEW_W).value == "V000002", "原选择失效应选筛选结果中最新一版"
assert len(df_with_cols(at, LIST_COLS)) == 1
assert sget(at, hp.SS_CUR_ID) == 3, "仅浏览不应改变当前计划"
txt = all_text(at)
assert "版本详情　V000002" in txt
op = df_with_cols(at, OP_COLS)
j1_20 = op_row(op, "J1", 20)
assert j1_20["设备"] == "M4" and j1_20["人员"] == "W1"
assert CALLS["n"] == before and dump_db(TMPDB) == DB_MAIN
print("[B] 新会话自动载入 V000003、倒序列表、工况筛选 OK")

# ================================================================ C 查看与恢复
sb(at, hp.SS_FILTER_W).set_value("全部")
at.run()
no_exc(at, "筛选全部")
sb(at, hp.SS_VIEW_W).set_value("V000001")
at.run()
no_exc(at, "查看 V000001")
assert sget(at, hp.SS_CUR_ID) == 3
txt = all_text(at)
assert "版本详情　V000001" in txt and "A 首次借人员" in txt and "模拟生产副总" in txt
assert "变动道数 2" in txt
op = df_with_cols(at, OP_COLS)
j1_20 = op_row(op, "J1", 20)
assert j1_20["设备"] == "M3" and j1_20["人员"] == "W3"
assert j1_20["开始"] == "11:00" and j1_20["结束"] == "12:00"
assert df_with_cols(at, CHANGE_COLS) is not None and len(df_with_cols(at, CHANGE_COLS)) == 2
assert has_btn(at, hp.BTN_RESTORE)

btn(at, hp.BTN_RESTORE).click()
at.run()
no_exc(at, "恢复 V000001")
assert sget(at, hp.SS_CUR_ID) == 1, "恢复未切换当前计划"
assert CALLS["n"] == before and dump_db(TMPDB) == DB_MAIN, "恢复不应求解或写库"
txt = all_text(at)
assert "版本 V000001" in txt and "方案 仅借人员" in txt and "按时单数 2/2" in txt
assert "加权延期 0.0" in txt and "最晚完工 13:30" in txt
assert "该版本已是当前计划" in txt and not has_btn(at, hp.BTN_RESTORE)

# 切到 B 查看 V2，再切场景返回：当前仍 V1
sb(at, hp.SS_FILTER_W).set_value("B")
at.run()
no_exc(at, "B 查看 V2")
assert sb(at, hp.SS_VIEW_W).value == "V000002"
assert sget(at, hp.SS_CUR_ID) == 1
radio(at, "sch_scene").set_value("备用设备调配")
at.run()
no_exc(at, "切备用设备调配")
radio(at, "sch_scene").set_value(hp.SCENE_HISTORY)
at.run()
no_exc(at, "切回已发布计划")
assert sget(at, hp.SS_CUR_ID) == 1, "切场景后手动恢复的版本丢失"
assert CALLS["n"] == before and dump_db(TMPDB) == DB_MAIN
assert sb(at, hp.SS_VIEW_W).value == "V000002"

# 查看当前计划：回到 A 的 V1
assert has_btn(at, hp.BTN_CURRENT)
btn(at, hp.BTN_CURRENT).click()
at.run()
no_exc(at, "查看当前计划")
assert sget(at, hp.SS_CUR_ID) == 1
assert sb(at, hp.SS_FILTER_W).value == "全部"
assert sb(at, hp.SS_VIEW_W).value == "V000001"
txt = all_text(at)
assert "版本详情　V000001" in txt and "该版本已是当前计划" in txt
assert CALLS["n"] == before and dump_db(TMPDB) == DB_MAIN
print("[C] 查看/恢复/切场景保留/查看当前计划 OK")

# ================================================================ D 新会话重新自动载入最新版
at2 = make_at()
no_exc(at2, "新会话")
assert CALLS["n"] == before
assert sget(at2, hp.SS_CUR_ID) == 3, "新会话应按最新发布版本初始化"
enter_history(at2)
assert sb(at2, hp.SS_VIEW_W).value == "V000003"
txt = all_text(at2)
assert "当前计划" in txt and "版本 V000003" in txt
assert dump_db(TMPDB) == DB_MAIN
print("[D] 新会话再次自动载入 V000003 OK")

# ================================================================ E 空库首次发布后立即可见且成为当前计划
EMPTYDB = fresh_db("plans_g2_empty.sqlite3")
ps.DB_PATH = EMPTYDB
at3 = make_at()
no_exc(at3, "空库首屏")
assert sget(at3, hp.SS_CUR_ID) is None
enter_history(at3)
txt = all_text(at3)
assert "尚无当前计划" in txt and "还没有已发布计划" in txt, txt
assert not at3.exception

radio(at3, "sch_scene").set_value("方案对比")
at3.run()
no_exc(at3, "空库切方案对比")
btn(at3, "sch_decision_btn").click()
at3.run()
no_exc(at3, "空库对比 A")
ti(at3, dp.SS_PUB_REASON).input("空库首版 A 借人")
at3.run()
cb(at3, dp.SS_PUB_OK).check()
at3.run()
btn(at3, dp.SS_PUB_SUBMIT).click()
at3.run()
no_exc(at3, "空库首次发布")
assert [r[0] for r in dump_db(EMPTYDB)] == [1]
n_pub = CALLS["n"]
enter_history(at3)
no_exc(at3, "发布后进历史页")
assert CALLS["n"] == n_pub, "进入历史页不应求解"
assert sget(at3, hp.SS_CUR_ID) == 1, "本会话新发布应成为当前计划"
lst = df_with_cols(at3, LIST_COLS)
assert lst is not None and list(lst["版本号"]) == ["V000001"]
assert sb(at3, hp.SS_VIEW_W).value == "V000001"
assert "版本 V000001" in all_text(at3) and "方案 仅借人员" in all_text(at3)

# 再发布一版（B 借设备）→ 当前计划更新为新版，列表出现新记录
radio(at3, "sch_scene").set_value("方案对比")
at3.run()
no_exc(at3, "切方案对比发布第二版")
radio(at3, dp.SS_CASE).set_value(CASE_B)
at3.run()
no_exc(at3, "切工况 B")
btn(at3, "sch_decision_btn").click()
at3.run()
no_exc(at3, "对比 B")
ti(at3, dp.SS_PUB_REASON).input("空库第二版 B 借设备")
at3.run()
cb(at3, dp.SS_PUB_OK).check()
at3.run()
btn(at3, dp.SS_PUB_SUBMIT).click()
at3.run()
no_exc(at3, "发布第二版")
assert [r[0] for r in dump_db(EMPTYDB)] == [1, 2]
enter_history(at3)
no_exc(at3, "第二版后进历史页")
assert sget(at3, hp.SS_CUR_ID) == 2, "新发布版本应成为当前计划"
lst = df_with_cols(at3, LIST_COLS)
assert list(lst["版本号"]) == ["V000002", "V000001"]
print("[E] 空库首次发布/再发布：立即可见并成为当前计划 OK")

# ================================================================ F 损坏与恢复失败
BADDB = fresh_db("plans_g2_bad.sqlite3")
shutil.copyfile(TMPDB, BADDB)
# 篡改 V1 冻结行、V2 正文
conn = sqlite3.connect(str(BADDB))
row = conn.execute("SELECT payload FROM plan_versions WHERE id=1").fetchone()
p = json.loads(row[0])
for op in p["frozen_rows"]:
    if op["job"] == "J1" and int(op["seq"]) == 10:
        op["machine"] = "M9"
conn.execute("UPDATE plan_versions SET payload=? WHERE id=1", (json.dumps(p, ensure_ascii=False),))
conn.execute("UPDATE plan_versions SET payload=? WHERE id=2", ("{not json",))
conn.commit()
conn.close()
BAD_DUMP = dump_db(BADDB)

ps.DB_PATH = BADDB
at4 = make_at()
no_exc(at4, "坏库首屏")
assert sget(at4, hp.SS_CUR_ID) == 3, "最新版有效时应正常载入 V3"
enter_history(at4)
# 选 V1：核验失败提示版本号+原因，当前仍 V3，其他版本可查
sb(at4, hp.SS_VIEW_W).set_value("V000001")
at4.run()
no_exc(at4, "查看损坏 V1")
txt = all_text(at4)
assert "版本 V000001 核验失败" in txt and "冻结工序" in txt, txt
assert sget(at4, hp.SS_CUR_ID) == 3 and "版本 V000003" in txt
assert not has_btn(at4, hp.BTN_RESTORE)
sb(at4, hp.SS_VIEW_W).set_value("V000002")
at4.run()
no_exc(at4, "查看损坏 V2")
txt = all_text(at4)
assert "版本 V000002 核验失败" in txt and "正文读取失败" in txt, txt
assert sget(at4, hp.SS_CUR_ID) == 3
# V3 仍可正常查看
sb(at4, hp.SS_VIEW_W).set_value("V000003")
at4.run()
no_exc(at4, "查看 V3")
assert "版本详情　V000003" in all_text(at4) and df_with_cols(at4, OP_COLS) is not None
assert dump_db(BADDB) == BAD_DUMP

# 手动恢复时单版被篡改：先选有效 V1 显示，再在点击前篡改，恢复失败保留当前 V3
OKDB = fresh_db("plans_g2_ok.sqlite3")
shutil.copyfile(TMPDB, OKDB)
ps.DB_PATH = OKDB
at5 = make_at()
no_exc(at5, "好库首屏")
enter_history(at5)
sb(at5, hp.SS_VIEW_W).set_value("V000001")
at5.run()
no_exc(at5, "查看有效 V1")
assert has_btn(at5, hp.BTN_RESTORE)
# 点击前篡改 V1 冻结行
conn = sqlite3.connect(str(OKDB))
row = conn.execute("SELECT payload FROM plan_versions WHERE id=1").fetchone()
p = json.loads(row[0])
for op in p["frozen_rows"]:
    if op["job"] == "J1" and int(op["seq"]) == 10:
        op["machine"] = "M9"
conn.execute("UPDATE plan_versions SET payload=? WHERE id=1", (json.dumps(p, ensure_ascii=False),))
conn.commit()
conn.close()
btn(at5, hp.BTN_RESTORE).click()
at5.run()
no_exc(at5, "恢复失败")
txt = all_text(at5)
assert "恢复 V000001 失败" in txt and "冻结工序" in txt, txt
assert sget(at5, hp.SS_CUR_ID) == 3, "恢复失败不应改变当前有效计划"
assert "版本 V000003" in txt
assert "版本 V000001 核验失败" in txt

# 最新版本本身损坏：首次载入失败提示手动选择，其他版本可查并可恢复
LATESTBAD = fresh_db("plans_g2_latestbad.sqlite3")
shutil.copyfile(TMPDB, LATESTBAD)
conn = sqlite3.connect(str(LATESTBAD))
row = conn.execute("SELECT payload FROM plan_versions WHERE id=3").fetchone()
p = json.loads(row[0])
p["frozen_rows"][0]["machine"] = "M9"
conn.execute("UPDATE plan_versions SET payload=? WHERE id=3", (json.dumps(p, ensure_ascii=False),))
conn.commit()
conn.close()
ps.DB_PATH = LATESTBAD
at6 = make_at()
no_exc(at6, "最新版坏首屏")
assert sget(at6, hp.SS_CUR_ID) is None
enter_history(at6)
txt = all_text(at6)
assert "V000003 载入失败" in txt and "手动选择有效版本" in txt, txt
assert "尚无当前计划" in txt
sb(at6, hp.SS_VIEW_W).set_value("V000001")
at6.run()
no_exc(at6, "坏最新版下查看 V1")
assert "版本详情　V000001" in all_text(at6)
btn(at6, hp.BTN_RESTORE).click()
at6.run()
no_exc(at6, "坏最新版下恢复 V1")
assert sget(at6, hp.SS_CUR_ID) == 1
assert "版本 V000001" in all_text(at6) and "版本 V000003 核验失败" not in all_text(at6).split("当前计划")[-1]
print("[F] 单版损坏/恢复失败/最新版损坏手动恢复 OK")

# ================================================================ 收尾：主库未被历史操作修改
ps.DB_PATH = TMPDB
assert dump_db(TMPDB) == DB_MAIN, "历史页面改动了数据库"
print("[G] 主库三行前后一致 OK")
assert CALLS["n"] == before + 6, CALLS["n"]
print("ALL PASS (09g-2)")
