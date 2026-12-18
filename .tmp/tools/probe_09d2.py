import sys
from pathlib import Path

sys.path.insert(0, r"决赛\software")
from streamlit.testing.v1 import AppTest
import plan_compare as pc

orig = pc.build_plan
calls = {"n": 0}


def build(a, b, c):
    calls["n"] += 1
    return orig(a, b, c)


pc.build_plan = build
at = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "决赛" / "software" / "app.py"), default_timeout=300)
at.run()
print("buttons", [(b.key, b.label) for b in at.button])
next(b for b in at.button if b.key == "sch_run_btn").click().run()
sel = next(s for s in at.selectbox if s.key == "sch_gantt_job")
sel.set_value("J2").run()
print("after J2", calls, len(at.get("vega_lite_chart")),
      [(s.key, s.value) for s in at.selectbox if s.key == "sch_gantt_job"],
      [e.value for e in at.exception])
next(b for b in at.button if b.key == "res_load_btn").click().run()
print("after res load", calls, len(at.get("vega_lite_chart")),
      [(s.key, s.value) for s in at.selectbox if s.key == "sch_gantt_job"],
      [e.value for e in at.exception])
print("tabs", len(at.tabs), "metrics", [(m.label, m.value) for m in at.tabs[-1].metric],
      "dfs", [d.value.shape for d in at.tabs[-1].dataframe])
print("info", [i.value for i in at.info][-3:], "success", [i.value for i in at.success][-3:])
print("per tab charts", [len(t.get("vega_lite_chart")) for t in at.tabs])
specs = at.get("vega_lite_chart")
print("has layer", [("layer" in s.proto.spec) for s in specs])
