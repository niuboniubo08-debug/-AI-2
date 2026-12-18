import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "决赛" / "software"))
sys.stdout.reconfigure(encoding="utf-8")
from streamlit.testing.v1 import AppTest
at = AppTest.from_file(str(ROOT / "决赛" / "software" / "app.py"), default_timeout=600)
at.run()
print("exc", [e.value for e in at.exception])
r = next(r for r in at.radio if r.key == "sch_scene")
r.set_value("方案对比"); at.run()
print("exc2", [e.value for e in at.exception])
sch = at.tabs[-1]
print("markdown:", [m.value for m in sch.markdown][:6])
print("caption:", [c.value for c in sch.caption][:4])
print("info:", [i.value for i in sch.info])
print("button:", [(b.key, b.label) for b in sch.button])
print("radio:", [(r.key, r.options, r.value) for r in sch.radio])
b = next(b for b in at.button if b.key == "sch_decision_btn")
b.click(); at.run()
print("exc3", [e.value for e in at.exception])
sch = at.tabs[-1]
print("markdown:", [m.value for m in sch.markdown])
print("success:", [s.value for s in sch.success])
print("caption:", [c.value for c in sch.caption])
print("expander:", [(e.label, e.expanded) for e in sch.expander])
print("tables0 cols:", [list(t.value.columns) for t in sch.table])
print("dataframes0 cols:", [list(d.value.columns) for d in sch.dataframe])
# 展开第一个折叠区
print("has expander attr on at:", hasattr(at, "expander"))
