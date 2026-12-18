# -*- coding: utf-8 -*-
"""10c-2 探针：验收时间线（真实报工接口 + 工时偏差纯函数）。"""
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

import decision_panel as dp
import plan_compare as pc
import plan_history as hp
import plan_store as ps
import schedule_page as sp
import workshop_monitor as wm
import workshop_store as wst
import workshop_tasks as ws

OUT = ROOT / ".tmp" / "tools" / "out10c2"
OUT.mkdir(parents=True, exist_ok=True)
DB = OUT / "probe_plans.sqlite3"
if DB.exists():
    DB.unlink()
ps.DB_PATH = DB


def publish(case, kind, run_id, reason, now, db):
    out = dp.run_compare(case)
    row = dp.base_row(out["base"]) if kind == "base" else next(
        r for r in out["rows"] if r["kind"] == kind and r["usable"])
    return ps.publish_version(
        case_code="A" if case == dp.CASE_A else "B", case_label=case,
        run_id=run_id, row=row, base=out["base"], reason=reason, db_path=db, now=now)


publish(dp.CASE_A, "worker", "r1", "r1", "2026-12-17T10:00:00+08:00", DB)
publish(dp.CASE_B, "device", "r2", "r2", "2026-12-17T10:01:00+08:00", DB)
publish(dp.CASE_A, "base", "r3", "r3", "2026-12-17T10:02:00+08:00", DB)

T = lambda hm: f"2026-12-17T{hm}:00+08:00"

wst.signoff_version(3, DB, now=T("11:50"))
wst.start_task(3, "J1", 20, db_path=DB, now=T("12:00"))


def show(tag, now):
    ok, info, err = hp.load_and_verify(3, DB)
    assert ok, err
    raw, probs = ws.build_tasks(info["plan"], 3, ops=sp.op_table(info["plan"]))
    assert not probs
    df = ws.attach_report_state(raw, wst.starts_for_version(3, DB),
                                wst.completions_for_version(3, DB),
                                wst.pauses_for_version(3, DB), now)
    pauses = wst.pauses_for_version(3, DB)
    wt = wm.worktime_analysis(df, pauses, now)
    fmt = wm.format_worktime(wt)
    row = fmt[(fmt["工单"] == "J1") & (fmt["工序号"] == 20)].iloc[0].to_dict()
    print(f"--- {tag} @ {now}")
    print(row)
    return wt, fmt


show("发布后尚无报工", T("11:00"))
wst.pause_task(3, "J1", 20, wst.FAULT_REASON, done_qty=1, expected_pause_id=None,
               db_path=DB, now=T("12:10"))
show("12:15 故障暂停中", T("12:15"))
show("12:18 故障暂停中", T("12:18"))
p1 = wst.pauses_for_version(3, DB)[-1]["pause_id"]
wst.resume_task(3, "J1", 20, p1, fault_checked=True, db_path=DB, now=T("12:20"))
show("12:20 恢复后", T("12:20"))
wst.pause_task(3, "J1", 20, wst.OTHER_REASON, done_qty=2, expected_pause_id=p1,
               db_path=DB, now=T("12:30"))
show("12:32 其他暂停中", T("12:32"))
p2 = wst.pauses_for_version(3, DB)[-1]["pause_id"]
wst.resume_task(3, "J1", 20, p2, db_path=DB, now=T("12:35"))
show("12:35 恢复后", T("12:35"))
wst.complete_task(3, "J1", 20, 3, 2, 1, db_path=DB, now=T("13:30"))
show("13:30 完工", T("13:45"))
show("完工后再次刷新", T("14:05"))

# 独立样例：负偏差 / 跨日零偏差 / 计划 0 / 时间倒序
import pandas as pd
base = {"版本ID": 3, "工单": "X1", "工序号": 10, "计划工时（分钟）": 60,
        "报工状态": wst.NOT_STARTED, "实际开工时间": "", "实际完工时间": ""}
syn = pd.DataFrame([
    {**base, "工单": "N1", "实际开工时间": "2026-12-17T09:00:00+08:00",
     "实际完工时间": "2026-12-17T10:10:00+08:00", "报工状态": wst.COMPLETED},
    {**base, "工单": "N2", "实际开工时间": "2026-12-17T23:30:00+08:00",
     "实际完工时间": "2026-12-18T00:30:00+08:00", "报工状态": wst.COMPLETED},
    {**base, "工单": "N3", "计划工时（分钟）": 0, "实际开工时间": "2026-12-17T09:00:00+08:00",
     "实际完工时间": "2026-12-17T10:00:00+08:00", "报工状态": wst.COMPLETED},
    {**base, "工单": "N4", "实际开工时间": "2026-12-17T10:00:00+08:00",
     "实际完工时间": "2026-12-17T09:00:00+08:00", "报工状态": wst.COMPLETED},
])
syn_pauses = [
    {"version_id": 3, "job": "N1", "seq": 10, "reason": wst.OTHER_REASON,
     "paused_at": "2026-12-17T09:20:00+08:00", "resumed_at": "2026-12-17T09:35:00+08:00"},
]
wt = wm.worktime_analysis(syn, syn_pauses, "2026-12-18T12:00:00+08:00")
print(wm.format_worktime(wt).to_string())
print(wm.worktime_analysis(syn, syn_pauses, "2026-12-18T12:00:00+08:00").to_string())
