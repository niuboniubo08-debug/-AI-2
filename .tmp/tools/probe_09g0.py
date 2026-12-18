import sys, json
sys.path.insert(0, r"D:\精密加工AI智能排产与进度管控系统2\决赛\software")
import decision_panel as dp
for case in (dp.CASE_A, dp.CASE_B):
    out = dp.run_compare(case)
    print("=== CASE", case[:1])
    for name, row in [("base", dp.base_row(out["base"]))] + [(r["label"], r) for r in out["rows"]]:
        m = row.get("metrics")
        print(name, "usable", row["usable"], "metrics", None if not m else {k: m.get(k) for k in ("on_time","weighted_tardiness","makespan","makespan_hhmm")}, "changed_ops", row.get("changed_ops"))
        if row.get("plan"):
            for r in row["plan"]["rows"]:
                print("   ", {k: r.get(k) for k in ("job","seq","kind","min","machine","worker","start","end","start_hhmm","end_hhmm","frozen")})
            print("   per_job", {j: {k: v.get(k) for k in ("due","end","end_hhmm","tardiness","on_time")} for j, v in m["per_job"].items()})
