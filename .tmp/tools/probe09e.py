import sys, os
sys.path.insert(0, r"D:\精密加工AI智能排产与进度管控系统2\决赛\software")
import json
import run_step08a as s08, plan_compare as pc, sched_core as sc
import load_panel as lp
print("jinja2:", end=" ")
try:
    import jinja2; print(jinja2.__version__)
except Exception as e:
    print("MISSING", type(e).__name__, e)
snap = s08.base_snapshot(); frozen = s08.frozen_rows(snap)
plan = pc.build_plan(snap, frozen, "设备调配前")
rep = lp.build_report(plan, frozen)
print("ok:", rep.get("ok"), "shifts:", lp.shift_options(rep))
for s in rep["shifts"][:1]:
    print("shift1", s["label"], "cap", s.get("window"))
    for side in ("machines","workers"):
        for b in s[side]:
            print(" ", side, b["resource"], b["capacity_min"], b["used_min"], b["free_min"], b["load_pct"], "|", lp.gaps_text(b), "|", lp.ops_text(b))
    print("used", s.get("machine_used_min"), s.get("worker_used_min"))
s1 = rep["shifts"][0]
import schedule_page as sp
df_op = sp.op_table(plan)
for mb in lp.ranking(s1["machines"]):
    print("TOP M", mb["resource"])
    checks = lp.machine_wait_checks(snap, df_op, mb, s1, (plan.get("metrics") or {}).get("per_job") or {})
    for c in checks:
        print("  ", c["job"], c["seq"], c["wait_min"], c["unavail_min"], c["occupied_min"], c["idle_min"], c["tardiness"], c["occupied"])
    for line in lp.wait_check_lines(snap, checks):
        print("  L:", line)
print("TOP W", [b["resource"] for b in lp.ranking(s1["workers"])])
print(lp.top_line("设备", s1["machines"]))
print(lp.top_line("人员", s1["workers"]))
s2 = rep["shifts"][1] if len(rep["shifts"]) > 1 else None
if s2:
    print("shift2", s2["label"], [(b["resource"], b.get("load_rate"), b["load_pct"]) for b in s2["machines"] + s2["workers"]])
    print("rank2", lp.ranking(s2["machines"]), lp.ranking(s2["workers"]))
    print(lp.top_line("设备", s2["machines"]))
    print(lp.top_line("人员", s2["workers"]))
dfm, rm = lp.resource_table(s1["machines"])
print("cols", list(dfm.columns))
st = lp.style_table(dfm, rm)
html = st.to_html()
print("html len", len(html), "has bg", "background-color" in html)
print("color none", lp.load_color(None), "0", lp.load_color(0), "1", lp.load_color(1.0), "0.8333", lp.load_color(0.8333))
