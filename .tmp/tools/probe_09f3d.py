import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "决赛" / "software"))
sys.stdout.reconfigure(encoding="utf-8")
from streamlit.testing.v1 import AppTest
at = AppTest.from_file(str(ROOT / "决赛" / "software" / "app.py"), default_timeout=600)
at.run()
next(r for r in at.radio if r.key == "sch_scene").set_value("方案对比"); at.run()
next(b for b in at.button if b.key == "sch_decision_btn").click(); at.run()
sch = at.tabs[-1]
print("sch attrs:", [x for x in dir(sch) if not x.startswith("_")][:60])
print("tables:", len(sch.table))
for i, t in enumerate(sch.table):
    print(i, list(t.value.columns), len(t.value))
ex = at.get("expander")
print("expander elems:", len(ex), [type(e).__name__ for e in ex])
for e in ex:
    print(" proto:", e.proto)
print("at attrs sample:", [x for x in dir(at) if "expand" in x.lower()])
