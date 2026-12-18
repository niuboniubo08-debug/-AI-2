# -*- coding: utf-8 -*-
"""probe 09g-1：plan_store 三版发布直接调用探测（临时库）。"""
import sys, json, copy, tempfile, os
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

import decision_panel as dp
import plan_store as ps
import sched_core as sc
import plan_compare as pc
import run_step08a as a

def check_plan(rec):
    p = rec["payload"]
    snap, rows = p["snapshot"], p["rows"]
    fr = a.frozen_rows(p["base_snapshot"]) if False else p["frozen_rows"]
    probs = sc.validate(snap, rows, frozen_rows=fr)
    assert not probs, probs
    m = pc.plan_metrics(snap, rows)
    assert m == p["metrics"], "metrics mismatch"
    return m

tmpdb = Path(tempfile.gettempdir()) / "probe_09g1.sqlite3"
try:
    os.remove(tmpdb)
except OSError:
    pass

# 1) A worker
outA = dp.run_compare(dp.CASE_A)
rows = {r["kind"]: r for r in outA["rows"]}
print("A worker usable:", rows["worker"]["usable"], rows["worker"]["metrics"]["on_time"],
      rows["worker"]["metrics"]["weighted_tardiness"], rows["worker"]["metrics"]["makespan_hhmm"],
      rows["worker"]["changed_ops"])
rec1 = ps.publish_version(case_code="A", case_label=dp.CASE_A, run_id="run-1",
                          row=rows["worker"], base=outA["base"], reason="首次 A 借人支援", db_path=tmpdb)
print("rec1:", rec1["version"], rec1["kind"], rec1["plan_name"], rec1["prev_version"], rec1["published_at"], rec1["sign_state"])

# 2) B device
outB = dp.run_compare(dp.CASE_B)
rowsB = {r["kind"]: r for r in outB["rows"]}
rec2 = ps.publish_version(case_code="B", case_label=dp.CASE_B, run_id="run-2",
                          row=rowsB["device"], base=outB["base"], reason="B 借设备支援", db_path=tmpdb)
print("rec2:", rec2["version"], rec2["kind"], rec2["prev_version"])

# 3) A base again
outA2 = dp.run_compare(dp.CASE_A)
rec3 = ps.publish_version(case_code="A", case_label=dp.CASE_A, run_id="run-3",
                          row=dp.base_row(outA2["base"]), base=outA2["base"], reason="A 改选原计划", db_path=tmpdb)
print("rec3:", rec3["version"], rec3["kind"], rec3["prev_version"])

# read back
for vid, exp_prev, kind, m4 in ((1, None, "worker", "W3"), (2, None, "device", "M4"), (3, "V000001", "base", "M3")):
    r = ps.read_version(vid, tmpdb)
    assert r is not None and r["prev_version"] == exp_prev, (vid, r["prev_version"] if r else None)
    chk = check_plan(r)
    job20 = [x for x in r["payload"]["rows"] if x["job"] == "J1" and int(x["seq"]) == 20][0]
    print(vid, r["version"], kind, chk["on_time"], chk["weighted_tardiness"], chk["makespan_hhmm"],
          "J1#20 machine/worker", job20["machine"], job20["worker"])

# duplicate submit
dup = ps.publish_version(case_code="A", case_label=dp.CASE_A, run_id="run-1",
                         row=rows["worker"], base=outA["base"], reason="再次提交", db_path=tmpdb)
print("dup:", dup["version"], dup["duplicate"], len(ps.list_versions(tmpdb)))
assert dup["version"] == "V000001" and dup["duplicate"] and len(ps.list_versions(tmpdb)) == 3

# rejected: empty reason
try:
    ps.publish_version(case_code="A", case_label=dp.CASE_A, run_id="run-9",
                       row=rows["worker"], base=outA["base"], reason="  ", db_path=tmpdb)
    raise AssertionError("should reject")
except ps.PublishRejected as e:
    print("reject empty reason:", e)

# rejected: tampered metrics in row copy
bad = copy.deepcopy(rows["worker"])
bad["metrics"]["weighted_tardiness"] = 7
try:
    ps.publish_version(case_code="A", case_label=dp.CASE_A, run_id="run-9",
                       row=bad, base=outA["base"], reason="tamper", db_path=tmpdb)
    raise AssertionError("should reject")
except ps.PublishRejected as e:
    print("reject tampered metrics:", str(e)[:80])

# rejected: tampered frozen in candidate rows
bad2 = copy.deepcopy(rows["worker"])
for x in bad2["plan"]["rows"]:
    if x["job"] == "J1" and int(x["seq"]) == 10:
        x["machine"] = "M9"
try:
    ps.publish_version(case_code="A", case_label=dp.CASE_A, run_id="run-9",
                       row=bad2, base=outA["base"], reason="tamper", db_path=tmpdb)
    raise AssertionError("should reject")
except ps.PublishRejected as e:
    print("reject tampered frozen:", str(e)[:120])
assert len(ps.list_versions(tmpdb)) == 3

# write failure simulation
class FakeConn:
    def __init__(self, *a, **k): pass
    def execute(self, sql, *a):
        if sql.strip().upper().startswith("INSERT"):
            raise __import__("sqlite3").OperationalError("disk I/O error")
        return self
    def close(self): pass
    def cursor(self): return self
    def fetchone(self): return None

orig_connect = ps._connect
class ConnWrap:
    def __init__(self, real): self.real = real
    def execute(self, sql, *a):
        if sql.strip().upper().startswith("INSERT"):
            raise __import__("sqlite3").OperationalError("disk I/O error")
        return self.real.execute(sql, *a)
    def close(self): self.real.close()
    def __getattr__(self, n): return getattr(self.real, n)

ps._connect = lambda db, create=False: ConnWrap(orig_connect(db, create))
try:
    ps.publish_version(case_code="B", case_label=dp.CASE_B, run_id="run-fail", row=rowsB["device"],
                       base=outB["base"], reason="again", db_path=tmpdb)
    raise AssertionError("should fail")
except ps.PlanStoreError as e:
    print("write fail:", str(e)[:60])
ps._connect = orig_connect
assert len(ps.list_versions(tmpdb)) == 3
rec4 = ps.publish_version(case_code="B", case_label=dp.CASE_B, run_id="run-fail", row=rowsB["device"],
                          base=outB["base"], reason="again", db_path=tmpdb)
print("retry after fail:", rec4["version"], rec4["prev_version"], len(ps.list_versions(tmpdb)))

print("ALL PROBE OK")
