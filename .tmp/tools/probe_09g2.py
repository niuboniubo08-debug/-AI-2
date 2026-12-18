# -*- coding: utf-8 -*-
"""探针：用 09g-1 发布接口生成三版并核对 plan_history 的纯函数。"""
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
sys.path.insert(0, str(ROOT / "决赛" / "software"))

import decision_panel as dp
import plan_history as ph
import plan_store as ps

DB = ROOT / ".tmp" / "tools" / "out09g2" / "probe.sqlite3"
DB.parent.mkdir(parents=True, exist_ok=True)
if DB.exists():
    DB.unlink()

outA = dp.run_compare(dp.CASE_A)
row_w = next(r for r in outA["rows"] if r["kind"] == "worker" and r["usable"])
r1 = ps.publish_version(case_code="A", case_label=dp.CASE_A, run_id="probe-a1",
                        row=row_w, base=outA["base"], reason="A 借人员", db_path=DB,
                        now="2026-12-17T12:00:00+08:00")
print("V1", r1["version"], r1["plan_name"], r1["case_code"])

outB = dp.run_compare(dp.CASE_B)
row_d = next(r for r in outB["rows"] if r["kind"] == "device" and r["usable"])
r2 = ps.publish_version(case_code="B", case_label=dp.CASE_B, run_id="probe-b1",
                        row=row_d, base=outB["base"], reason="B 借设备", db_path=DB,
                        now="2026-12-17T12:05:00+08:00")
print("V2", r2["version"], r2["plan_name"], r2["case_code"])

outA2 = dp.run_compare(dp.CASE_A)
base_r = dp.base_row(outA2["base"])
r3 = ps.publish_version(case_code="A", case_label=dp.CASE_A, run_id="probe-a2",
                        row=base_r, base=outA2["base"], reason="A 原计划", db_path=DB,
                        now="2026-12-17T12:10:00+08:00")
print("V3", r3["version"], r3["plan_name"], r3["case_code"], "prev", r3["prev_version"])

sums = ps.list_summaries(DB)
print("summaries:", [(s["version"], s["case_code"], s["plan_name"], s["prev_version"]) for s in sums])

for vid in (1, 2, 3):
    ok, info, err = ph.load_and_verify(vid, DB)
    print(vid, ok, err)
    if ok:
        p = info["plan"]
        m = p["metrics"]
        j1_20 = next(r for r in p["rows"] if r["job"] == "J1" and int(r["seq"]) == 20)
        print("   ", m.get("on_time"), m.get("weighted_tardiness"), m.get("makespan_hhmm"),
              "J1#20", j1_20["machine"], j1_20["worker"])
        print("   changes", len(info["record"]["payload"].get("changes") or []),
              "frozen", len(info["record"]["payload"].get("frozen_rows") or []))

# 篡改：冻结行被改动
import copy, json, sqlite3
rec = ps.read_version(1, DB)
p = copy.deepcopy(rec["payload"])
for op in p["frozen_rows"]:
    if op["job"] == "J1" and int(op["seq"]) == 10:
        op["machine"] = "M9"
conn = sqlite3.connect(str(DB))
conn.execute("UPDATE plan_versions SET payload=? WHERE id=1",
             (json.dumps(p, ensure_ascii=False),))
conn.commit()
conn.close()
ok1, _, err1 = ph.load_and_verify(1, DB)
print("tamper frozen ->", ok1, err1)
sums = ps.list_summaries(DB)
print("after tamper summaries:", [(s["version"]) for s in sums])

# 篡改：正文损坏
conn = sqlite3.connect(str(DB))
conn.execute("UPDATE plan_versions SET payload=? WHERE id=2", ("{not json",))
conn.commit()
conn.close()
try:
    ok2, _, err2 = ph.load_and_verify(2, DB)
except Exception as exc:
    print("corrupt raised", type(exc).__name__, exc)
else:
    print("corrupt ->", ok2, err2)
