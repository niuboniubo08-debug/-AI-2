# -*- coding: utf-8 -*-
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "决赛" / "software"))
sys.stdout.reconfigure(encoding="utf-8")

from streamlit.testing.v1 import AppTest

at = AppTest.from_file(str(ROOT / "决赛" / "software" / "app.py"), default_timeout=300)
at.run()
print("tabs", type(at.tabs), len(at.tabs))
t = at.tabs[1]
print("tab type", type(t))
print([a for a in dir(t) if not a.startswith("_")])
next(b for b in at.button if b.key == "res_load_btn").click()
at.run()
print("exc", [e.value for e in at.exception])
print("tabs2 len", len(at.tabs))
print("tab0 metrics", [(m.label, m.value) for m in at.tabs[0].metric])
print("tab1 metrics", [(m.label, m.value) for m in at.tabs[1].metric])
print("tab1 df", [d.value.shape for d in at.tabs[1].dataframe])
print("tab1 select", [(s.label, s.value, s.options) for s in at.tabs[1].selectbox])
print("tab1 button", [(b.label, b.key) for b in at.tabs[1].button])
print("tab1 texts", [getattr(e, "value", "")[:40] for e in at.tabs[1].caption])
print("tab1 md", [m.value[:60] for m in at.tabs[1].markdown])
try:
    print("tab1 bar", [type(e).__name__ for e in at.tabs[1].get("bar_chart")])
except Exception as e:
    print("bar err", e)
