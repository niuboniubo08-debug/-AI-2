# -*- coding: utf-8 -*-
"""10b-2 快速探针：完工写入、资源释放、页面流程。"""
import sqlite3
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

import decision_panel as dp
import plan_store as ps
import workshop_store as wst
import workshop_tasks as ws
from streamlit.testing.v1 import AppTest

OUT = ROOT / ".tmp" / "tools" / "out10b2"
OUT.mkdir(parents=True, exist_ok=True)
DB = OUT / "probe_plans.sqlite3"
if DB.exists():
    DB.unlink()
ps.DB_PATH = DB

out = dp.run_compare(dp.CASE_A)
row = next(r for r in out["rows"] if r["kind"] == "worker" and r["usable"])
rec = ps.publish_version(case_code="A", case_label=dp.CASE_A, run_id="probe", row=row,
                         base=out["base"], reason="A 仅借人员", db_path=DB,
                         now="2026-12-17T20:00:00+08:00")
print("pub", rec["version"], rec["plan_name"])
print("sign", wst.signoff_version(1, DB, now="2026-12-17T21:00:00+08:00"))
print("start", wst.start_task(1, "J1", 20, DB, now="2026-12-17T21:01:00+08:00"))

# 页面流程
at = AppTest.from_file(str(HERE / "app.py"), default_timeout=600).run()
sc = next(r for r in at.radio if r.key == "sch_scene")
sc.set_value(ws.SCENE_WORKSHOP).run()
print("exceptions", [e.value for e in at.exception][:3])

tab = at.tabs[-1]
# 选中 J1#20 完工
sel = next(s for s in at.selectbox if s.key == ws.KEY_DONE_SEL)
print("done options", list(sel.options), "value", sel.value)
sel.set_value("1|J1|20").run()
print("after sel exceptions", [e.value for e in at.exception][:3])
for k, v in ((ws.KEY_DONE_TOTAL, "3"), (ws.KEY_DONE_QUAL, "2"), (ws.KEY_DONE_BAD, "1")):
    next(t for t in at.text_input if t.key == k).set_value(v)
at.run()
bt = next(b for b in at.button if b.key == ws.KEY_DONE_BTN)
print("btn", bt.label)
bt.click().run()
print("exceptions", [e.value for e in at.exception][:3])
tab = at.tabs[-1]
print("success", [e.value for e in tab.success])
print("error", [e.value for e in tab.error])
print("info", [e.value for e in tab.info])
print("completions", wst.completions_for_version(1, DB))
print("active starts", wst.active_starts_for_version(1, DB))
df = next(d.value for d in tab.dataframe if "报工状态" in list(d.value.columns))
print(df[["工单", "工序号", "报工状态", "实际开工时间", "实际完工时间", "完成数量", "合格数量", "不合格数量"]].to_string())
sb = next(s for s in at.selectbox if s.key == ws.KEY_START_SEL)
print("start options after done", list(sb.options))
sb.set_value("1|J2|20").run()
next(b for b in at.button if b.key == ws.KEY_START_BTN).click().run()
print("start J2 errors", [e.value for e in at.tabs[-1].error])
print("starts", wst.starts_for_version(1, DB))
