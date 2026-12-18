# -*- coding: utf-8 -*-
"""09f-1 纯函数探针：基准 + 两个窗口候选 + compare + 表格/说明。"""
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "决赛" / "software"))
sys.stdout.reconfigure(encoding="utf-8")

import machine_trial as mt
import plan_compare as pc
import run_step08a as s8

snap = s8.base_snapshot()
frozen = s8.frozen_rows(snap)
base = pc.build_plan(snap, frozen, "设备调配前")
print("base usable", base["state"]["usable"], base["metrics"]["on_time"], base["metrics"]["weighted_tardiness"])
for label, wins in mt.window_catalog():
    s2 = copy.deepcopy(snap)
    s2["availability"]["machines"][s8.SPARE] = [list(w) for w in wins]
    cand = pc.build_plan(s2, frozen, "试算后 · " + label, change_basis=base["rows"])
    print("=" * 70)
    print(label, "cont", mt.continuous_minutes(wins), "span", mt.span_text(snap, wins))
    print("cand usable", cand["state"]["usable"], cand["state"]["status"], cand["state"]["optimal_proven"])
    cmp = pc.compare(base, cand)
    print("conclusion:", mt.conclusion_text(cmp))
    print(mt.summary_table(cmp).to_dict("records"))
    print(mt.jobs_table(cmp).to_dict("records"))
    print(mt.changes_table(cmp, cand["snapshot"]).to_dict("records"))
    lb, lc, reasons = mt._load_pair(cmp)
    print("reasons", reasons)
    if not reasons:
        print(mt.load_table(cmp).to_dict("records"))
    print("explain22", mt.explanation_lines(base, cand, cmp))
    print("base M4 open", ((cmp["load"]["base"] or {}).get("machines") or {}).get("M4"))
    print("cand M4 open", ((cmp["load"]["cand"] or {}).get("machines") or {}).get("M4"))
