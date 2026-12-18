# -*- coding: utf-8 -*-
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")

import time
import run_step08a
import plan_compare as pc

t0 = time.time()
snap = run_step08a.base_snapshot()
frozen = run_step08a.frozen_rows(snap)
plan = pc.build_plan(snap, frozen, "设备调配前")
print("elapsed %.2fs" % (time.time() - t0))
print("state:", {k: plan["state"][k] for k in ("usable", "status", "status_zh", "optimal_proven", "problems", "reason", "row_count")})
m = plan["metrics"]
print("metrics:", {k: m[k] for k in ("on_time", "on_time_num", "on_time_den", "weighted_tardiness", "makespan", "makespan_hhmm")})
for j, v in m["per_job"].items():
    print(" job", j, v, "weight", snap["orders"][j]["weight"])
print("event_at", snap["event_at"], "avail M3/M4:", snap["availability"]["machines"].get("M3"), snap["availability"]["machines"].get("M4"))
for r in plan["rows"]:
    print(" row", r["job"], r["seq"], r["kind"], r["machine"], r["worker"], r["start_hhmm"], r["end_hhmm"], r["start"], r["end"], r["min"], r["frozen"])
