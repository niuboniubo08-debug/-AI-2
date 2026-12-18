import sys, os
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")
from streamlit.testing.v1 import AppTest
at = AppTest.from_file(str(HERE / "app.py"), default_timeout=300)
at.run()
next(b for b in at.button if b.key == "sch_run_btn").click().run()
print("exc:", [e.value for e in at.exception])
sched = at.tabs[-1]
print("attrs:", [a for a in dir(sched) if not a.startswith("_")])
if hasattr(sched, "table"):
    tbls = sched.table
    print("tables:", len(tbls))
    for t in tbls:
        print("type:", type(t), "proto fields:", [f.name for f in t.proto.DESCRIPTOR.fields])
        v = t.value
        print("value type:", type(v))
        try:
            print(v.head(8).to_string())
        except Exception as e:
            print("value err", e)
            print(str(t.proto)[:600])
print("selectboxes:", [(s.key, s.options, s.value) for s in at.selectbox])
print("markdown sample:")
for m in sched.markdown[-16:]:
    print("  |", m.value[:160])
