# -*- coding: utf-8 -*-
"""探针：监控筛选在视图往返后的状态。"""
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

from streamlit.testing.v1 import AppTest

import decision_panel as dp
import plan_store as ps
import workshop_monitor as wm
import workshop_store as wst
import workshop_tasks as ws

OUT = ROOT / ".tmp" / "tools" / "out10c2"
OUT.mkdir(parents=True, exist_ok=True)
DB = OUT / "probe_ui.sqlite3"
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
wst.complete_task(3, "J1", 20, 3, 2, 1, db_path=DB, now=T("13:30"))

at = AppTest.from_file(str(HERE / "app.py"), default_timeout=600).run()


def radio(at, key):
    return next(r for r in at.radio if r.key == key)


def sb(at, key):
    return next(s for s in at.selectbox if s.key == key)


def btn(at, key):
    return next(b for b in at.button if b.key == key)


def tab(at):
    return at.tabs[-1]


def df_el(at, cols):
    for d in tab(at).dataframe:
        if list(d.value.columns) == list(cols):
            return d
    return None


radio(at, "sch_scene").set_value(ws.SCENE_WORKSHOP).run()
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
print("initial:", df_el(at, wm.WORKTIME_COLS).value[["工单", "工序号", "报工状态"]].to_dict("records"))
sb(at, wm.KEY_MON_JOB).set_value("J1").run()
sb(at, wm.KEY_MON_STATUS).set_value("已完工").run()
print("after filter:", len(df_el(at, wm.WORKTIME_COLS).value),
      sb(at, wm.KEY_MON_JOB).value, sb(at, wm.KEY_MON_STATUS).value)
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_REPORT).run()
print("report view, has_sb:", [s.key for s in at.selectbox])
radio(at, wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
print("back:", len(df_el(at, wm.WORKTIME_COLS).value),
      sb(at, wm.KEY_MON_JOB).value, sb(at, wm.KEY_MON_STATUS).value)
print("session state keys:", [k for k in at.session_state.filtered_state.keys()] if hasattr(at.session_state, "filtered_state") else "n/a")
print("exceptions:", [str(e.value) for e in at.exception])
