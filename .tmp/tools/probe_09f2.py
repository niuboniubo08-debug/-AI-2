# -*- coding: utf-8 -*-
"""09f-2 纯函数探针：核对人员调配表格与说明。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "决赛" / "software"))

import machine_trial as mt  # noqa: E402
import worker_trial as wt  # noqa: E402

ss = {}
wt.init_state(ss)
labels = [lb for lb, _ in wt.window_catalog()]
print("时段选项：", labels)

for label in labels:
    wins = wt.find_window(label)
    wt.clear_trial(ss)
    wt._run_trial(ss, label, wins)
    print("=" * 30, label, "=" * 30)
    print("err:", ss[wt.SS_ERR])
    base, cand, cmp = ss[wt.SS_BASE], ss[wt.SS_CAND], ss[wt.SS_CMP]
    print("base usable:", base["state"]["usable"], base["state"]["status"], base["state"]["optimal_proven"])
    print("base metrics:", base["metrics"]["on_time"], base["metrics"]["weighted_tardiness"],
          base["metrics"]["makespan_hhmm"])
    for job, info in base["metrics"]["per_job"].items():
        print("  base", job, info["end_hhmm"], info["tardiness"])
    print("cand usable:", cand["state"]["usable"], cand["state"]["status"], cand["state"]["optimal_proven"])
    print("cand metrics:", cand["metrics"]["on_time"], cand["metrics"]["weighted_tardiness"],
          cand["metrics"]["makespan_hhmm"])
    for job, info in cand["metrics"]["per_job"].items():
        print("  cand", job, info["end_hhmm"], info["tardiness"])
    print("cand rows:")
    for r in cand["rows"]:
        print("  ", r["job"], r["seq"], r["kind"], r["machine"], r["worker"], r["start_hhmm"], r["end_hhmm"],
              r["min"], "frozen" if r["frozen"] else "")
    print("\nmt.summary_table:")
    print(mt.summary_table(cmp).to_string())
    print("\nmt.jobs_table:")
    print(mt.jobs_table(cmp).to_string())
    print("\nmt.changes_table:")
    print(mt.changes_table(cmp, cand["snapshot"]).to_string())
    print("\nworker_load_table:")
    print(wt.worker_load_table(cmp).to_string())
    print("\nmachine_load_table:")
    print(wt.machine_load_table(cmp).to_string())
    print("\n说明:")
    for line in wt.explanation_lines(base, cand, cmp):
        print("  •", line)
    print("\n冻结:", wt.frozen_text(cand))
    print("状态文案:", mt.state_texts(base["state"]), mt.state_texts(cand["state"]))
print("DONE")
