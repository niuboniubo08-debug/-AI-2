# -*- coding: utf-8 -*-
"""09f-3 数据探针：两工况 × 三方案实算核对（不写正式产物）。"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "决赛" / "software", ROOT / "02-急单插入实验"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import plan_compare as pc
import run_step08a as a
import run_step08b as b
import resource_load as rl
import sched_core as sc

LOAD = dict(machines=("M3", "M4"), workers=b.LOAD["workers"])
CASE_A = "A · M3 11:00 开放，W1 12:00 返岗"
CASE_B = "B · M3 13:00 开放，W1 在岗"
WIN = [[180, 240]]


def snap_for(case):
    if case == CASE_A:
        return b.snapshot_base()
    snap = a.base_snapshot()
    snap["workers"]["W3"] = ["钻"]
    return snap


def show(plan, tag):
    st = plan["state"]
    m = plan["metrics"]
    ld = plan.get("load") or {}
    m4 = (ld.get("machines") or {}).get("M4") or {}
    w3 = (ld.get("workers") or {}).get("W3") or {}
    pj = (m or {}).get("per_job") or {}
    print(f"  [{tag}] usable={st['usable']} status={st['status']} opt={st.get('optimal_proven')} "
          f"problems={len(st['problems'])}")
    if m:
        print(f"      jobs: " + "; ".join(f"{j} {pj[j]['end_hhmm']}/{pj[j]['tardiness']}" for j in sorted(pj))
              + f" | on_time={m['on_time']} wt={m['weighted_tardiness']} makespan={m['makespan_hhmm']}({m['makespan']})")
    print(f"      load.ok={ld.get('ok')} M4={ {k: m4.get(k) for k in ('calendar_listed','open','capacity_min','used_min','ops')} } "
          f"W3={ {k: w3.get(k) for k in ('calendar_listed','open','capacity_min','used_min','ops')} }")
    for r in sorted(plan.get("rows") or [], key=lambda r: (r["start"], r["job"], r["seq"])):
        print(f"      row {r['job']}#{r['seq']} {r['kind']} {r['machine']}/{r['worker']} "
              f"{r['start_hhmm']}-{r['end_hhmm']} frozen={r.get('frozen')}")
    return plan


for case in (CASE_A, CASE_B):
    print("=" * 78)
    print(case)
    snap = snap_for(case)
    frozen = a.frozen_rows(snap)
    base = show(pc.build_plan(snap, frozen, "原计划", **LOAD), "原计划")
    if not base["state"]["usable"]:
        continue
    m1, w1 = sc.eligible(snap, "钻")
    print(f"  eligible 钻: machines={m1} workers={w1}")
    lo, hi = 180, 240
    print(f"  in window: machines " + ", ".join(
        f"{n}:{rl.available_intervals(snap,'machines',n,lo,hi)}" for n in sorted(
            sc.resource_names(snap, "machines"))) + " | workers " + ", ".join(
        f"{n}:{rl.available_intervals(snap,'workers',n,lo,hi)}" for n in sorted(
            sc.resource_names(snap, "workers"))))
    for label, side, target in (("仅借设备", "machines", a.SPARE), ("仅借人员", "workers", "W3")):
        trial = copy.deepcopy(base["snapshot"])
        trial["availability"][side][target] = copy.deepcopy(WIN)
        cand = show(pc.build_plan(trial, frozen, label, change_basis=base["rows"], **LOAD), label)
        if cand["state"]["usable"]:
            cmp = pc.compare(base, cand)
            s = cmp["summary"]
            print(f"      compare: changed={s['changed_ops']} wt_red={s['weighted_reduction']} "
                  f"mk_adv={s['makespan_advance_min']} jobs="
                  + "; ".join(f"{j} adv={cmp['jobs'][j]['advance_min']}" for j in sorted(cmp["jobs"])))
            for mv in cmp["changes"]:
                print(f"        move {mv['job']}#{mv['seq']} fields={mv.get('fields')} from={mv['from']} to={mv['to']}")
    print("  base frozen:", [(r['job'], r['seq'], r['machine'], r['worker'], r['start_hhmm'], r['end_hhmm']) for r in frozen])
