# -*- coding: utf-8 -*-
"""09f-2 AppTest 结构探针：确认 radio/selectbox/table 等元素挂在哪。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")

from streamlit.testing.v1 import AppTest

at = AppTest.from_file(str(HERE / "app.py"), default_timeout=300)
at.run()
print("exc:", [e.value for e in at.exception])
print("at.radio:", [(r.key, r.label, r.value, r.options) for r in at.radio])
print("at.tabs count:", len(at.tabs))
for i, t in enumerate(at.tabs):
    try:
        radios = [(r.key, r.label, r.value) for r in t.radio]
    except Exception as e:  # noqa: BLE001
        radios = f"ERR {e}"
    print("tab", i, "radio:", radios)
print("btn keys:", [b.key for b in at.button])
print("select keys:", [s.key for s in at.selectbox])

# 切到人员调配
r = next(r for r in at.radio if r.key == "sch_scene")
r.set_value("人员调配").run()
print("after switch exc:", [e.value for e in at.exception])
print("at.radio:", [(r.key, r.value) for r in at.radio])
print("select keys:", [(s.key, s.value, s.options) for s in at.selectbox])
print("btn keys:", [(b.key, b.label) for b in at.button])
sched = at.tabs[-1]
print("markdown count:", len(sched.markdown))
for m in sched.markdown[:6]:
    print("MD:", m.value[:120])
print("caption count:", len(sched.caption))
for c in sched.caption[:6]:
    print("CAP:", c.value[:160])
print("info:", [i.value[:60] for i in sched.info])
