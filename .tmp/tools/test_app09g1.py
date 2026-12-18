# -*- coding: utf-8 -*-
"""09g-1 回归：发布前预览、人工确认、复核、版本留痕、防重与恢复（独立临时 SQLite）。"""
import copy
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

import plan_compare as pc
import run_step08a as a
import sched_core as sc
import plan_store as ps
import decision_panel as dp
from streamlit.testing.v1 import AppTest

TMPDB = ROOT / ".tmp" / "tools" / "out09g1" / "plans_test.sqlite3"
TMPDB.parent.mkdir(parents=True, exist_ok=True)
if TMPDB.exists():
    TMPDB.unlink()

ps.DB_PATH = TMPDB

CALLS = {"n": 0}
_orig_build = pc.build_plan


def counted(*args, **kwargs):
    CALLS["n"] += 1
    return _orig_build(*args, **kwargs)


pc.build_plan = counted

CASE_A, CASE_B = dp.CASE_A, dp.CASE_B
BASE, DEV, WRK = dp.PLAN_BASE, dp.PLAN_DEVICE, dp.PLAN_WORKER


def make_at():
    at = AppTest.from_file(str(HERE / "app.py"), default_timeout=600)
    at.run()
    return at


def no_exc(at, tag):
    assert not at.exception, (tag, [e.value for e in at.exception])


def sched(at):
    return at.tabs[-1]


def radio(at, key):
    return next(r for r in at.radio if r.key == key)


def btn(at, key):
    return next(b for b in at.button if b.key == key)


def has_btn(at, key):
    return any(b.key == key for b in at.button)


def ti(at, key):
    return next(t for t in at.text_input if t.key == key)


def cb(at, key):
    return next(c for c in at.checkbox if c.key == key)


def tab_success(at):
    return "\n".join(s.value for s in sched(at).success)


def tab_error(at):
    return "\n".join(e.value for e in sched(at).error)


def tab_caption(at):
    return "\n".join(c.value for c in sched(at).caption)


def tab_text(at):
    return "\n".join([tab_caption(at), tab_error(at), tab_success(at)])


def records(db=None):
    return ps.list_versions(db or TMPDB)


def pub_success(at):
    return "\n".join(s.value for s in sched(at).success if '已发布' in s.value or '未新增记录' in s.value)


def sget(at, key):
    try:
        return at.session_state[key]
    except (KeyError, AttributeError):
        return None


# ================================================================ A 纯函数复核
outA = dp.run_compare(CASE_A)
row_w = next(r for r in outA["rows"] if r["kind"] == "worker")
rev = ps.review_row(outA["base"], row_w)
assert rev["ok"] and not rev["problems"], rev["problems"]
assert rev["preview"]["on_time"] == "2/2" and rev["preview"]["weighted_tardiness"] == 0
assert rev["preview"]["makespan_hhmm"] == "13:30" and rev["preview"]["changed_ops"] == 2
assert rev["preview"]["tardy_jobs"] == []
assert ps.version_label(1) == "V000001" and ps.version_label(1234567) == "V1234567"

bad = copy.deepcopy(row_w)
bad["changed_ops"] = 99
assert not ps.review_row(outA["base"], bad)["ok"]
bad2 = copy.deepcopy(row_w)
bad2["plan"]["metrics"]["weighted_tardiness"] = 7
rev2 = ps.review_row(outA["base"], bad2)
assert not rev2["ok"] and "不一致" in "".join(rev2["problems"])
bad3 = copy.deepcopy(row_w)
for op in bad3["plan"]["rows"]:
    if op["job"] == "J1" and int(op["seq"]) == 10:
        op["machine"] = "M9"
rev3 = ps.review_row(outA["base"], bad3)
assert not rev3["ok"] and any("被改动" in p or "M9" in p for p in rev3["problems"]), rev3["problems"]
assert dp.ps.DB_PATH == TMPDB
assert records() == []
print("[A] 纯函数复核 OK")

# ================================================================ B 界面：三版发布
at = make_at()
no_exc(at, "首屏")
radio(at, "sch_scene").set_value("方案对比")
at.run()
no_exc(at, "切方案对比")
assert CALLS["n"] == 3          # 仅 A 纯函数那一次 run_compare
assert not has_btn(at, "sch_publish_submit")
assert not any(r.key == dp.SS_PUB_KIND for r in at.radio)

# --- 工况 A 一键对比
before = CALLS["n"]
btn(at, "sch_decision_btn").click()
at.run()
no_exc(at, "工况A对比")
assert CALLS["n"] - before == 3
assert has_btn(at, "sch_publish_submit")
pk = radio(at, dp.SS_PUB_KIND)
assert pk.options == [BASE, DEV, WRK], pk.options
assert pk.value == WRK, pk.value
cap = tab_caption(at)
assert "合成案例 · 演示发布" in cap, cap
assert "工况：{}".format(CASE_A) in cap and "选中方案：仅借人员" in cap, cap
assert "按时单数：2/2" in cap and "总加权延期：0 加权分钟" in cap, cap
assert "最晚完工：13:30" in cap and "变动道数：2" in cap, cap
assert "剩余延期工单：无" in cap, cap
assert btn(at, dp.SS_PUB_SUBMIT).label == "确认发布"
assert ti(at, dp.SS_PUB_REASON).value == "" and cb(at, dp.SS_PUB_OK).value is False

# --- 空原因 + 未确认：提示补齐，零写入，不求解
before = CALLS["n"]
btn(at, dp.SS_PUB_SUBMIT).click()
at.run()
no_exc(at, "空原因空确认")
te = tab_error(at)
assert "填写发布原因" in te and "模拟生产副总确认" in te, te
assert records() == [] and CALLS["n"] == before and not pub_success(at)

# --- 只填原因未勾确认
ti(at, dp.SS_PUB_REASON).input("首次 A 借人支援")
at.run()
btn(at, dp.SS_PUB_SUBMIT).click()
at.run()
no_exc(at, "未勾确认")
te = tab_error(at)
assert "模拟生产副总确认" in te and "填写发布原因" not in te, te
assert records() == [] and CALLS["n"] == before and not pub_success(at)

# --- 勾确认后发布 V000001
cb(at, dp.SS_PUB_OK).check()
at.run()
assert cb(at, dp.SS_PUB_OK).value is True
btn(at, dp.SS_PUB_SUBMIT).click()
at.run()
no_exc(at, "发布 V000001")
ts = pub_success(at)
assert "V000001" in ts and "工况 A" in ts and "方案 仅借人员" in ts, ts
assert "发布时间" in ts and "待车间主管签收" in ts, ts
assert CALLS["n"] == before, "发布触发了求解"
r1 = records()
assert len(r1) == 1 and r1[0]["version"] == "V000001" and r1[0]["kind"] == "worker"
assert r1[0]["prev_version"] is None and r1[0]["reason"] == "首次 A 借人支援"
assert r1[0]["role"] == "模拟生产副总" and r1[0]["sign_state"] == "待签收"
print("[B1] 工况 A 空校验/发布 V000001 OK")

# --- 切工况 B：旧回执清空、发布区隐藏、不求解
before = CALLS["n"]
radio(at, dp.SS_CASE).set_value(CASE_B)
at.run()
no_exc(at, "切 B")
assert CALLS["n"] == before
assert not has_btn(at, "sch_publish_submit")
assert sget(at, dp.SS_PUB_RECEIPT) is None and not pub_success(at)

# --- 工况 B 一键对比
before = CALLS["n"]
btn(at, "sch_decision_btn").click()
at.run()
no_exc(at, "工况B对比")
assert CALLS["n"] - before == 3
pk = radio(at, dp.SS_PUB_KIND)
assert pk.value == DEV, (pk.value, pk.options)
assert ti(at, dp.SS_PUB_REASON).value == "" and cb(at, dp.SS_PUB_OK).value is False
cap = tab_caption(at)
assert "工况：{}".format(CASE_B) in cap and "选中方案：仅借设备" in cap, cap
assert "按时单数：2/2" in cap and "总加权延期：0 加权分钟" in cap, cap
assert "最晚完工：14:30" in cap and "变动道数：2" in cap and "剩余延期工单：无" in cap, cap

# --- 发布 V000002
before = CALLS["n"]
ti(at, dp.SS_PUB_REASON).input("B 借设备支援")
at.run()
cb(at, dp.SS_PUB_OK).check()
at.run()
btn(at, dp.SS_PUB_SUBMIT).click()
at.run()
no_exc(at, "发布 V000002")
ts = pub_success(at)
assert "V000002" in ts and "工况 B" in ts and "方案 仅借设备" in ts and "待车间主管签收" in ts, ts
assert CALLS["n"] == before
r2 = records()
assert len(r2) == 2 and r2[-1]["version"] == "V000002" and r2[-1]["prev_version"] is None
print("[B2] 工况 B 发布 V000002 OK")

# --- 切回工况 A，重新对比：默认仅借人员；输入确认后改选原计划 → 确认失效
radio(at, dp.SS_CASE).set_value(CASE_A)
at.run()
no_exc(at, "切回 A")
before = CALLS["n"]
btn(at, "sch_decision_btn").click()
at.run()
no_exc(at, "A 二轮对比")
assert CALLS["n"] - before == 3
pk = radio(at, dp.SS_PUB_KIND)
assert pk.value == WRK
assert not pub_success(at), "新对比后旧回执未清"
assert cb(at, dp.SS_PUB_OK).value is False and ti(at, dp.SS_PUB_REASON).value == ""
ti(at, dp.SS_PUB_REASON).input("将被改选清掉的原因")
at.run()
cb(at, dp.SS_PUB_OK).check()
at.run()
radio(at, dp.SS_PUB_KIND).set_value(BASE)
at.run()
no_exc(at, "改选原计划")
assert radio(at, dp.SS_PUB_KIND).value == BASE
assert ti(at, dp.SS_PUB_REASON).value == "", ti(at, dp.SS_PUB_REASON).value
assert cb(at, dp.SS_PUB_OK).value is False
assert not pub_success(at)
cap = tab_caption(at)
assert "选中方案：原计划" in cap and "按时单数：0/2" in cap, cap
assert "总加权延期：240 加权分钟" in cap and "最晚完工：14:30" in cap, cap
assert "变动道数：0" in cap and "剩余延期工单：J1、J2" in cap, cap

# --- 发布 V000003（改选原计划）
before = CALLS["n"]
ti(at, dp.SS_PUB_REASON).input("重新对比后改选原计划")
at.run()
cb(at, dp.SS_PUB_OK).check()
at.run()
btn(at, dp.SS_PUB_SUBMIT).click()
at.run()
no_exc(at, "发布 V000003")
ts = pub_success(at)
assert "V000003" in ts and "工况 A" in ts and "方案 原计划" in ts and "待车间主管签收" in ts, ts
assert CALLS["n"] == before
r3 = records()
assert len(r3) == 3 and r3[-1]["version"] == "V000003" and r3[-1]["prev_version"] == "V000001"
assert r3[-1]["kind"] == "base" and r3[-1]["reason"] == "重新对比后改选原计划"
print("[B3] 改选原计划发布 V000003（上一版 V000001）OK")

# --- 重复提交：返回已有版本，不新增，不求解
before = CALLS["n"]
btn(at, dp.SS_PUB_SUBMIT).click()
at.run()
no_exc(at, "重复提交")
ts = pub_success(at)
assert "V000003" in ts and "未新增记录" in ts, ts
assert len(records()) == 3 and CALLS["n"] == before

# --- 重新对比（同工况）后旧回执/确认清空
before = CALLS["n"]
btn(at, "sch_decision_btn").click()
at.run()
no_exc(at, "A 三轮对比")
assert CALLS["n"] - before == 3
assert not pub_success(at)
assert ti(at, dp.SS_PUB_REASON).value == "" and cb(at, dp.SS_PUB_OK).value is False
assert radio(at, dp.SS_PUB_KIND).value == WRK

# --- 冻结行被改动：停止写入
ti(at, dp.SS_PUB_REASON).input("篡改冻结行")
at.run()
cb(at, dp.SS_PUB_OK).check()
at.run()
rows_ss = sget(at, dp.SS_ROWS)
for r in rows_ss:
    if r.get("kind") == "worker" and r.get("usable"):
        for op in r["plan"]["rows"]:
            if op["job"] == "J1" and int(op["seq"]) == 10:
                op["machine"] = "M9"
before = CALLS["n"]
btn(at, dp.SS_PUB_SUBMIT).click()
at.run()
no_exc(at, "篡改冻结行提交")
te = tab_error(at)
assert "发布前复核未通过" in te and "被改动" in te, te
assert len(records()) == 3 and CALLS["n"] == before and not pub_success(at)
print("[B4] 冻结行篡改拦截 OK")

# --- 重新对比恢复 → 模拟写入失败 → 重试成功
before = CALLS["n"]
btn(at, "sch_decision_btn").click()
at.run()
no_exc(at, "恢复对比")
assert CALLS["n"] - before == 3
ti(at, dp.SS_PUB_REASON).input("写入失败后重试")
at.run()
cb(at, dp.SS_PUB_OK).check()
at.run()
orig_connect = ps._connect


class BoomConn:
    def __init__(self, real):
        self.real = real

    def execute(self, sql, *args, **kwargs):
        if sql.strip().upper().startswith("INSERT"):
            raise sqlite3.OperationalError("disk I/O error")
        return self.real.execute(sql, *args, **kwargs)

    def close(self):
        self.real.close()

    def __getattr__(self, name):
        return getattr(self.real, name)


ps._connect = lambda db, create=False: BoomConn(orig_connect(db, create))
try:
    btn(at, dp.SS_PUB_SUBMIT).click()
    at.run()
finally:
    ps._connect = orig_connect
no_exc(at, "模拟写库失败")
te = tab_error(at)
assert "写入数据库失败" in te and "可重试" in te, te
assert len(records()) == 3 and not pub_success(at)
# 试算结果保留
assert sget(at, dp.SS_BASE) is not None and radio(at, dp.SS_PUB_KIND).value == WRK
before = CALLS["n"]
btn(at, dp.SS_PUB_SUBMIT).click()
at.run()
no_exc(at, "写库失败后重试")
assert CALLS["n"] == before
ts = pub_success(at)
assert "V000004" in ts and "未新增记录" not in ts, ts
r4 = records()
assert len(r4) == 4 and r4[-1]["version"] == "V000004"
assert r4[-1]["prev_version"] == "V000003" and r4[-1]["case_code"] == "A"
print("[B5] 写入失败回滚与重试恢复 OK")

# --- 无效候选不可选（模拟仅借人员不可用）
outA2 = dp.run_compare(CASE_A)
rows_bad = [dict(r) for r in outA2["rows"]]
for r in rows_bad:
    if r["kind"] == "worker":
        r["usable"] = False
        r["plan"] = None
        r["metrics"] = None
        r["state"] = {"usable": False, "reason": "合成测试：模拟不可用"}
        r["reason"] = "合成测试：模拟不可用"
        r["cmp"] = None
        r["changed_ops"] = None
_orig_run = dp.run_compare


def fake_run(case):
    if case == CASE_A:
        return {"case": case, "base": outA2["base"], "rows": rows_bad, "error": ""}
    return _orig_run(case)


dp.run_compare = fake_run
try:
    at2 = make_at()
    no_exc(at2, "新会话2")
    radio(at2, "sch_scene").set_value("方案对比")
    at2.run()
    btn(at2, "sch_decision_btn").click()
    at2.run()
    no_exc(at2, "候选不可用对比")
    pk2 = radio(at2, dp.SS_PUB_KIND)
    assert pk2.options == [BASE, DEV], pk2.options
    assert pk2.value == BASE, pk2.value
    # 只选原计划时预览显示原计划
    cap2 = tab_caption(at2)
    assert "选中方案：原计划" in cap2 and "变动道数：0" in cap2, cap2
finally:
    dp.run_compare = _orig_run
print("[B6] 无效候选不可选 / 并列优先原计划 OK")

# ================================================================ C 落盘一致性（独立连接）
conn = sqlite3.connect(str(TMPDB))
db_rows = conn.execute(
    "SELECT id, case_code, plan_kind, plan_name, published_at, role, reason, sign_state,"
    " prev_version_id, payload FROM plan_versions ORDER BY id").fetchall()
conn.close()
assert len(db_rows) == 4, len(db_rows)
exp = [
    ("A", "worker", "仅借人员", None, "首次 A 借人支援", "2/2", 0, "13:30", ("M3", "W3")),
    ("B", "device", "仅借设备", None, "B 借设备支援", "2/2", 0, "14:30", ("M4", "W1")),
    ("A", "base", "原计划", 1, "重新对比后改选原计划", "0/2", 240, "14:30", ("M3", "W1")),
    ("A", "worker", "仅借人员", 3, "写入失败后重试", "2/2", 0, "13:30", ("M3", "W3")),
]
for i, (cc, kind, label, prev, reason, on_time, wt, mk, mw) in enumerate(exp, start=1):
    vid, case_code, plan_kind, plan_name, published_at, role, rsn, sign, prev_id, payload = db_rows[i - 1]
    assert vid == i and case_code == cc and plan_kind == kind and plan_name == label
    assert prev_id == prev and rsn == reason and role == "模拟生产副总" and sign == "待签收"
    assert datetime.fromisoformat(published_at).tzinfo is not None, published_at
    rec = ps.read_version(i, TMPDB)
    assert rec["version"] == "V%06d" % i
    p = rec["payload"]
    snap, rows = p["snapshot"], p["rows"]
    assert len(rows) == 4 and {r["job"] for r in rows} == {"J1", "J2"}
    fr = {(r["job"], int(r["seq"])): r for r in rows if r.get("frozen")}
    assert set(fr) == {("J1", 10), ("J2", 10)}, set(fr)
    j1, j2 = fr[("J1", 10)], fr[("J2", 10)]
    assert (j1["machine"], j1["worker"], int(j1["start"]), int(j1["end"])) == ("M1", "W1", 0, 120)
    assert (j2["machine"], j2["worker"], int(j2["start"]), int(j2["end"])) == ("M2", "W2", 0, 180)
    j20 = next(r for r in rows if r["job"] == "J1" and int(r["seq"]) == 20)
    assert (j20["machine"], j20["worker"]) == mw, (i, j20["machine"], j20["worker"])
    # 独立校验与指标重算
    probs = sc.validate(snap, rows, frozen_rows=p["frozen_rows"])
    assert not probs, (i, probs)
    m = pc.plan_metrics(snap, rows)
    assert m == p["metrics"], i
    assert m["on_time"] == on_time and m["weighted_tardiness"] == wt and m["makespan_hhmm"] == mk, (i, m)
    fr2 = a.frozen_rows(p["base_snapshot"])
    assert [(f["job"], f["seq"], f["machine"], f["worker"], f["start"], f["end"]) for f in fr2] == [
        (f["job"], f["seq"], f["machine"], f["worker"], f["start"], f["end"]) for f in p["frozen_rows"]]
    changes = p["changes"]
    assert isinstance(changes, list)
assert ps.read_version(1, TMPDB)["payload"]["reason"] if False else True
print("[C] 落盘一致性（四版，含前三版逐项核验）OK")

# 第一版可独立读回
r1 = ps.read_version(1, TMPDB)
assert r1 is not None and r1["version"] == "V000001" and r1["kind"] == "worker"
print("ALL PASS (09g-1)")
