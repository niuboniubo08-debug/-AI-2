# -*- coding: utf-8 -*-
"""10b-1 存储层探针：临时库造三版，验证签收/开工/重复/冲突/旧版。"""
import json
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

import decision_panel as dp
import plan_history as hp
import plan_store as ps
import workshop_store as wst

OUT = ROOT / ".tmp" / "tools" / "out10b1"
OUT.mkdir(parents=True, exist_ok=True)
db = OUT / "probe_plans.sqlite3"
if db.exists():
    db.unlink()
ps.DB_PATH = db

CASE_A, CASE_B = dp.CASE_A, dp.CASE_B

for i, (case, kind) in enumerate([(CASE_A, "worker"), (CASE_B, "device"), (CASE_A, None)], start=1):
    out = dp.run_compare(case)
    if kind:
        row = next(r for r in out["rows"] if r["kind"] == kind and r["usable"])
    else:
        row = dp.base_row(out["base"])
    rec = ps.publish_version(case_code="A" if case == CASE_A else "B", case_label=case,
                             run_id=f"probe-{i}", row=row, base=out["base"], reason="探针",
                             db_path=db, now=f"2026-12-17T10:0{i}:00+08:00")
    print("published", rec["version"], rec["case_code"], rec["plan_name"], rec["sign_state"])

print("summaries", [(s["version"], s["sign_state"]) for s in ps.list_summaries(db)])

# unsigned start blocked
try:
    wst.start_task(3, "J1", 20, db)
    print("FAIL unsigned start allowed")
except wst.WorkshopError as e:
    print("unsigned start blocked:", e)

# sign V3
r = wst.signoff_version(3, db)
print("sign:", r)
r2 = wst.signoff_version(3, db)
print("sign duplicate:", r2)
print("signoff read:", wst.get_signoff(3, db))
print("signoff V1:", wst.get_signoff(1, db))
print("summary states:", [(s["version"], s["sign_state"]) for s in ps.list_summaries(db)])

# start J1 #20
r = wst.start_task(3, "J1", 20, db)
print("start J1#20:", r)
print("starts:", wst.starts_for_version(3, db))

# duplicate
r_dup = wst.start_task(3, "J1", 20, db)
print("dup:", r_dup, "same time:", r_dup["started_at"] == r["started_at"])

# conflict J2 #20
try:
    wst.start_task(3, "J2", 20, db)
    print("FAIL conflict allowed")
except wst.WorkshopError as e:
    print("conflict:", e)

# non eligible state
try:
    wst.start_task(3, "J1", 10, db)
    print("FAIL frozen allowed")
except wst.WorkshopError as e:
    print("non eligible:", e)

# stale version: publish V4, then try signoff V3? Already signed; try start J2#20 on V3
out = dp.run_compare(CASE_A)
row = dp.base_row(out["base"])
ps.publish_version(case_code="A", case_label=CASE_A, run_id="probe-4", row=row,
                   base=out["base"], reason="探针4", db_path=db, now="2026-12-17T10:04:00+08:00")
try:
    wst.start_task(3, "J2", 20, db)
    print("FAIL stale allowed")
except wst.WorkshopError as e:
    print("stale:", e)
try:
    wst.signoff_version(3, db)
    print("FAIL stale sign allowed")
except wst.WorkshopError as e:
    print("stale sign:", e)

# new V4 can be signed, old V3 record kept
print("sign V4:", wst.signoff_version(4, db))
print("V4 starts:", wst.starts_for_version(4, db))
print("V3 starts:", wst.starts_for_version(3, db))
