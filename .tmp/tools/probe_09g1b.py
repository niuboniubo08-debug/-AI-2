# -*- coding: utf-8 -*-
import sys
from pathlib import Path
ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
import plan_compare as pc
import plan_store as ps
import decision_panel as dp
from streamlit.testing.v1 import AppTest

TMPDB = ROOT / ".tmp" / "tools" / "out09g1" / "probe2.sqlite3"
TMPDB.parent.mkdir(parents=True, exist_ok=True)
if TMPDB.exists():
    TMPDB.unlink()
ps.DB_PATH = TMPDB
print("DB_PATH", ps.DB_PATH, dp.ps is ps, dp.ps.DB_PATH)

CALLS = {"n": 0}
_orig = pc.build_plan
def counted(*a, **k):
    CALLS["n"] += 1
    return _orig(*a, **k)
pc.build_plan = counted

at = AppTest.from_file(str(HERE / "app.py"), default_timeout=600)
at.run()
at.radio(key="sch_scene").set_value("方案对比")
at.run()
print("calls after scene", CALLS["n"])
at.button(key="sch_decision_btn").click()
at.run()
print("calls after compare", CALLS["n"])
t = at.tabs[-1]
print("sched errors:", [e.value for e in t.error])
print("sched successes:", [s.value for s in t.success])
print("sched captions:", [c.value for c in t.caption][:12])
print("buttons:", [(b.key, b.label) for b in at.button][:20])
print("radios:", [(r.key, r.value, list(r.options)) for r in at.radio])
print("text_inputs:", [(x.key, repr(x.value)) for x in at.text_input])
print("receipt", at.session_state["sch_publish_receipt"])
b = at.button(key="sch_publish_submit")
b.click()
at.run()
t = at.tabs[-1]
print("after click: errors:", [e.value for e in t.error])
print("successes:", [s.value for s in t.success])
print("records:", ps.list_versions(TMPDB))
print("calls", CALLS["n"])
print("receipt", at.session_state["sch_publish_receipt"])
