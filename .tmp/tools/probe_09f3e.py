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
e0 = at.get("expander")[0]
print("attrs:", [x for x in dir(e0) if not x.startswith("_")])
print("label:", getattr(e0, "label", None), "| expanded:", getattr(e0, "expanded", None))
print("tab expander count:", len(at.tabs[-1].expander))
