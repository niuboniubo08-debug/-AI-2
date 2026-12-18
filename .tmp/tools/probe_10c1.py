# -*- coding: utf-8 -*-
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

import pandas as pd
import decision_panel as dp
import plan_history as hp
import plan_store as ps
import schedule_page as sp
import workshop_monitor as wm
import workshop_store as wst
import workshop_tasks as ws

OUT = ROOT / ".tmp" / "tools" / "out10c1"
OUT.mkdir(parents=True, exist_ok=True)
db = OUT / "probe_plans.sqlite3"
if db.exists():
    db.unlink()
ps.DB_PATH = db


def publish(case, kind, run_id, reason, now):
    out = dp.run_compare(case)
    if kind == "base":
        row = dp.base_row(out["base"])
    else:
        row = next(r for r in out["rows"] if r["kind"] == kind and r["usable"])
    return ps.publish_version(
        case_code="A" if case == dp.CASE_A else "B", case_label=case,
        run_id=run_id, row=row, base=out["base"], reason=reason,
        db_path=db, now=now,
    )


v1 = publish(dp.CASE_A, "worker", "run-1", "r1", "2026-12-17T10:00:00+08:00")
v2 = publish(dp.CASE_B, "device", "run-2", "r2", "2026-12-17T10:01:00+08:00")
v3 = publish(dp.CASE_A, "base", "run-3", "r3", "2026-12-17T10:02:00+08:00")
print("versions", v1["version"], v2["version"], v3["version"], v3["version_id"])

wst.signoff_version(3, db, now="2026-12-17T11:00:00+08:00")
wst.start_task(3, "J1", 20, db, now="2026-12-17T12:00:00+08:00")
wst.pause_task(3, "J1", 20, "设备故障", 1, None, db, now="2026-12-17T12:10:00+08:00")


def state(now):
    ok, info, err = hp.load_and_verify(3, db)
    assert ok, err
    plan = info["plan"]
    df, probs = ws.build_tasks(plan, 3, ops=sp.op_table(plan))
    assert not probs, probs
    starts = wst.starts_for_version(3, db)
    comps = wst.completions_for_version(3, db)
    pauses = wst.pauses_for_version(3, db)
    all_df = ws.attach_report_state(df, starts, comps, pauses, now)
    return all_df, pauses


def show(title, now, job="全部", stt="全部"):
    all_df, pauses = state(now)
    print("=" * 20, title, now)
    print("counts", wm.status_counts(all_df))
    pnow = wm.paused_now(all_df, pauses, now)
    print("paused_now")
    print(pnow.to_string())
    print("faults", wm.fault_devices(pnow))
    occ = wm.occupancy(all_df)
    print("occ")
    print(occ.to_string())
    print("occ_counts", wm.occupancy_counts(occ))
    print("job_progress")
    print(wm.job_progress(all_df).to_string())
    print("detail", job, stt)
    print(wm.monitor_detail(all_df, job, stt).to_string())
    print("detail_all")
    print(wm.monitor_detail(all_df).to_string())


show("开始前", "2026-12-17T11:30:00+08:00")
show("开工后", "2026-12-17T12:05:00+08:00")
show("故障暂停后", "2026-12-17T12:15:00+08:00")

pauses = wst.pauses_for_version(3, db)
pid = pauses[-1]["pause_id"]
wst.resume_task(3, "J1", 20, pid, True, db, now="2026-12-17T12:20:00+08:00")
pauses = wst.pauses_for_version(3, db)
pid_last = pauses[-1]["pause_id"]
wst.pause_task(3, "J1", 20, "其他暂停", 2, pid_last, db, now="2026-12-17T12:30:00+08:00")
show("其他暂停后", "2026-12-17T12:32:00+08:00")

pauses = wst.pauses_for_version(3, db)
pid = pauses[-1]["pause_id"]
wst.resume_task(3, "J1", 20, pid, False, db, now="2026-12-17T12:35:00+08:00")
wst.complete_task(3, "J1", 20, 3, 2, 1, db, now="2026-12-17T12:50:00+08:00")
show("完工后", "2026-12-17T12:55:00+08:00")

wst.start_task(3, "J2", 20, db, now="2026-12-17T12:51:00+08:00")
show("J2 开工后", "2026-12-17T12:55:00+08:00", "J1", "已完工")

print("pauses", wst.pauses_for_version(3, db))
print("PROBE DONE")
