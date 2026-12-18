import sys, time
sys.path.insert(0, r"D:\精密加工AI智能排产与进度管控系统2\决赛\software")
import decision_panel as dp
for case in dp.CASES:
    t=time.time()
    out = dp.run_compare(case)
    print("==", case, "err=", repr(out["error"]), "%.2fs" % (time.time()-t))
    base = out["base"]
    print("base usable", base["state"]["usable"], base["metrics"]["on_time"], base["metrics"]["weighted_tardiness"], base["metrics"]["makespan_hhmm"])
    df = dp.summary_table(base, out["rows"])
    import pandas as pd
    pd.set_option("display.width", 250); pd.set_option("display.max_columns", 20)
    print(df.to_string())
    tied = dp.best_rows(base, out["rows"])
    print("BEST:", [r["label"] for r in tied])
    print(dp.recommendation_text(base, tied))
    for r in out["rows"]:
        print(" -", r["label"], "usable", r["usable"], "changed", r["changed_ops"], "|", r.get("cmp",{}) and dp.mt.conclusion_text(r["cmp"]))
        if r["usable"] and not r["changed_ops"]:
            print("   GAP:", dp.gap_text(r["plan"]))
