# -*- coding: utf-8 -*-
r"""决赛第 08b 步运行入口：人员调配与交期对比（合成案例）

运行（项目根目录）
    .\.venv\Scripts\python.exe .\决赛\software\run_step08b.py

场景：10:30 得知合格钻工 W3 可支援一小时。比较「11:00 到岗」与「12:00 到岗」，
看两张工单能否按时、工序怎么动、W1/W3 与 M3 的占用如何变化。

数据来源：run_step08a.base_snapshot() / frozen_rows()，本文件只加场景常量；
求解、校验、指标、负荷全部走 plan_compare / resource_load / sched_core。

输出：决赛/software/step08b_compare_results.json
合成案例，交期按末道工序预计完工核算；人员资格在样例中显式给定。
"""

from __future__ import annotations

import copy
import json
import platform
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (HERE, ROOT / "02-急单插入实验"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import plan_compare as pc                       # noqa: E402
import run_step08a as a08                       # noqa: E402  复用 base_snapshot()/frozen_rows()
import sched_core as sc                         # noqa: E402

OUT = HERE / "step08b_compare_results.json"
J2_DUE = 330
WINDOWS = [("W3 11:00–12:00 支援", [[180, 240]]),
           ("W3 12:00–13:00 支援", [[240, 300]])]
LOAD = {"machines": ("M3",), "workers": ("W1", "W2", "W3")}


def snapshot_base() -> dict:
    snap = a08.base_snapshot()
    snap["orders"]["J2"]["due"] = J2_DUE
    # 仅 M3 可承担钻工序：M4 在三组设备日历中均省略
    snap["availability"]["machines"]["M3"] = [[180, 480]]
    snap["availability"]["machines"].pop("M4", None)
    # W1 中断 10:00–12:00（120–240）；W2 仍只具备铣工技能
    snap["availability"]["workers"]["W1"] = [[0, 120], [240, 480]]
    snap["availability"]["workers"].pop("W3", None)      # 基准：W3 未到岗
    snap["workers"]["W3"] = ["钻"]
    assert "W3" not in snap["availability"]["workers"]
    assert "M4" not in snap["availability"]["machines"]
    return snap


def main() -> int:
    snap0 = snapshot_base()
    frozen = a08.frozen_rows(snap0)

    base = pc.build_plan(snap0, frozen, "基准（无支援）",
                         machines=LOAD["machines"], workers=LOAD["workers"])
    if not base["state"]["usable"]:
        raise SystemExit("基准方案不可用：" + base["state"]["reason"])

    cands = []
    for label, wins in WINDOWS:
        snap = copy.deepcopy(snap0)
        snap["availability"]["workers"]["W3"] = [list(w) for w in wins]
        plan = pc.build_plan(snap, frozen, label, change_basis=base["rows"],
                             machines=LOAD["machines"], workers=LOAD["workers"])
        plan["w3_window"] = [list(w) for w in wins]
        plan["compare"] = pc.compare(base, plan) if plan["state"]["usable"] else None
        cands.append(plan)

    c11, c12 = cands
    cmp11, cmp12 = c11["compare"], c12["compare"]

    def w(plan, name):
        return plan["load"]["workers"].get(name, {})

    def op_of(plan, job, seq):
        return next((r for r in plan["rows"] if r["job"] == job and int(r["seq"]) == seq), None)

    checks = {
        "base_usable": base["state"]["usable"],
        "base_j1_300_60": base["metrics"]["per_job"]["J1"]["end"] == 300
        and base["metrics"]["per_job"]["J1"]["tardiness"] == 60,
        "base_j2_390_60": base["metrics"]["per_job"]["J2"]["end"] == 390
        and base["metrics"]["per_job"]["J2"]["tardiness"] == 60,
        "base_on_time_0_of_2": base["metrics"]["on_time"] == "0/2",
        "base_weighted_240": base["metrics"]["weighted_tardiness"] == 240,
        "base_w1_used_270": w(base, "W1")["used_min"] == 270,
        "base_w3_absent": w(base, "W3")["calendar_listed"] is False
        and w(base, "W3")["used_min"] == 0,
        "c11_usable": c11["state"]["usable"] and not c11["state"]["problems"],
        "c11_j1_240_0": c11["metrics"]["per_job"]["J1"]["end"] == 240
        and c11["metrics"]["per_job"]["J1"]["tardiness"] == 0,
        "c11_j2_330_0": c11["metrics"]["per_job"]["J2"]["end"] == 330
        and c11["metrics"]["per_job"]["J2"]["tardiness"] == 0,
        "c11_on_time_2_of_2": c11["metrics"]["on_time"] == "2/2",
        "c11_weighted_0": c11["metrics"]["weighted_tardiness"] == 0,
        "c11_w1_210": w(c11, "W1")["used_min"] == 210,
        "c11_w3_60": w(c11, "W3")["used_min"] == 60,
        "c11_w3_does_j1": w(c11, "W3")["ops"] == [("J1", 20)],
        "c11_w1_does_j2": w(c11, "W1")["ops"] == [("J1", 10), ("J2", 20)],
        "c11_two_changes": cmp11["summary"]["changed_ops"] == 2
        and {(m["job"], m["seq"]) for m in cmp11["changes"]} == {("J1", 20), ("J2", 20)},
        "c11_advance_60_60": cmp11["jobs"]["J1"]["advance_min"] == 60
        and cmp11["jobs"]["J2"]["advance_min"] == 60,
        "c12_usable": c12["state"]["usable"],
        "c12_weighted_240": c12["metrics"]["weighted_tardiness"] == 240,
        "c12_no_change": cmp12["summary"]["changed_ops"] == 0,
        "c12_w3_60_cap_0_used": w(c12, "W3")["calendar_listed"] is True
        and w(c12, "W3")["capacity_min"] == 60 and w(c12, "W3")["used_min"] == 0,
        "c12_w1_270": w(c12, "W1")["used_min"] == 270,
        "m3_used_150_all": all(p["load"]["machines"]["M3"]["used_min"] == 150
                               for p in [base] + cands),
        "w2_used_180_all": all(w(p, "W2")["used_min"] == 180 for p in [base] + cands),
        "frozen_kept": all(
            sum(1 for r in p["rows"] if r["frozen"]) == 2
            and all((op_of(p, f["job"], f["seq"])["start"], op_of(p, f["job"], f["seq"])["end"])
                    == (f["start"], f["end"]) for f in frozen)
            for p in [base] + cands),
        "all_load_ok": all(p["load"]["ok"] for p in [base] + cands),
    }
    ok = all(checks.values())

    payload = {
        "meta": {
            "step": "决赛第 08b 步 · 人员调配与交期对比",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "synthetic_data": True,
            "notice": "合成案例，交期按末道工序预计完工核算；人员资格在样例中显式给定",
            "source": "run_step08a.base_snapshot() 的深拷贝 + 本步常量"
                      "（J2 交期 330、M3[[180,480]]、W1[[0,120],[240,480]]、新增钻工 W3）",
            "calendar_axis": "首日 08:00 = 0；半开区间；第 k 班窗口 = [k*1440, k*1440+480)",
            "event_at": snap0["event_at"], "event_at_hhmm": sc.hhmm(snap0, snap0["event_at"]),
            "due": {j: snap0["orders"][j]["due"] for j in snap0["orders"]},
            "weights": {j: snap0["orders"][j]["weight"] for j in snap0["orders"]},
            "skills": snapshot_skills(snap0),
            "solver_params": pc.DEFAULT_SOLVER,
            "python": platform.python_version(),
            "ortools": __import__("ortools").__version__,
        },
        "inputs": {
            "availability_machines": snap0["availability"]["machines"],
            "availability_workers": snap0["availability"]["workers"],
            "workers_skills": snap0["workers"],
            "frozen_rows": frozen,
            "candidates": [{"label": l, "availability.workers.W3": w} for l, w in WINDOWS],
            "input_diff": "基准 availability.workers 省略 W3（未到岗）；候选仅把 "
                          "availability.workers.W3 设为 [[180,240]] / [[240,300]]，"
                          "设备日历、人员技能、冻结行与其余输入完全一致",
        },
        "plans": [{
            "label": p["label"], "w3_window": p.get("w3_window"),
            "state": p["state"], "rows": p["rows_brief"],
            "metrics": p["metrics"], "load": p["load"],
            "compare_to_base": p.get("compare"),
        } for p in [base] + cands],
        "checks": checks,
        "checks_ok": ok,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------------------------------------------------------------- 控制台
    print("== 决赛第 08b 步 · 人员调配与交期对比（合成案例） ==")
    print(f"事件时刻 {sc.hhmm(snap0, 150)}；J1 交期 {sc.hhmm(snap0, 240)}、"
          f"J2 交期 {sc.hhmm(snap0, J2_DUE)}；M3 仅 11:00–16:00 可钻；"
          f"W1 12:00 才返岗；W3 为合成钻工")
    print()
    print(f"{'方案':<20}{'J1完工/延期':>14}{'J2完工/延期':>14}{'按时':>7}{'加权延期':>9}"
          f"{'变动':>5}{'W1/W3 占用':>13}")
    for p in [base] + cands:
        m = p["metrics"]
        j1, j2 = m["per_job"]["J1"], m["per_job"]["J2"]
        nchg = 0 if p is base else p["compare"]["summary"]["changed_ops"]
        print(f"{p['label']:<20}{j1['end_hhmm'] + '/' + str(j1['tardiness']):>14}"
              f"{j2['end_hhmm'] + '/' + str(j2['tardiness']):>14}"
              f"{m['on_time']:>7}{m['weighted_tardiness']:>9.0f}{nchg:>5}"
              f"{(str(w(p, 'W1')['used_min']) + '/' + str(w(p, 'W3')['used_min'])):>13}")
    print()
    print("逐单对比（提前分钟 = 基准完工 − 候选完工）")
    for p in cands:
        cmp = p["compare"]
        print(f"  [{p['label']}] 变动 {cmp['summary']['changed_ops']} 道；"
              f"加权延期 {cmp['summary']['base_weighted']} → {cmp['summary']['cand_weighted']}；"
              f"全部完工 {cmp['summary']['base_makespan_hhmm']} → {cmp['summary']['cand_makespan_hhmm']}")
        for job, v in cmp["jobs"].items():
            print(f"    {job}：交期 {v['due_hhmm']}，{v['base_end_hhmm']} → {v['cand_end_hhmm']}，"
                  f"延期 {v['base_tardiness']} → {v['cand_tardiness']} 分钟，"
                  f"提前 {v['advance_min']} 分钟，按时 {v['base_on_time']} → {v['cand_on_time']}")
        for mv in cmp["changes"]:
            print(f"    变动 {mv['job']}#{mv['seq']}（{','.join(mv.get('fields', []))}）："
                  f"{mv['from']['worker']} {sc.hhmm(p['snapshot'], mv['from']['start'])} → "
                  f"{mv['to']['worker']} {sc.hhmm(p['snapshot'], mv['to']['start'])}")
    print()
    print("首班负荷（分钟）：资源 可用/已占/负荷率")
    for p in [base] + cands:
        parts = []
        for name, blk in (("M3", p["load"]["machines"].get("M3", {})),
                          ("W1", w(p, "W1")), ("W2", w(p, "W2")), ("W3", w(p, "W3"))):
            note = ""
            if name == "W3" and not blk.get("calendar_listed"):
                note = "（未到岗）"
            elif name == "W3" and blk.get("used_min") == 0:
                note = "（到岗未分配任务）"
            parts.append(f"{name} {blk.get('capacity_min')}/{blk.get('used_min')}/"
                         f"{blk.get('load_pct')}{note}")
        print(f"  {p['label']:<20}" + "；".join(parts))
    print()
    print("结论：")
    print("  · 基准：M3 11:00 才可钻，W1 12:00 前不在岗，J1#20 只能排 12:00 起，"
          "J2#20 顺延到 13:00；J1 13:00（延期 60）、J2 14:30（延期 60），0/2 按时。")
    print(f"  · 11:00 到岗：W3 在 M3 上做 J1#20（11:00–12:00），W1 12:00 返岗接 J2#20"
          f"（12:00–13:30），两单各提前 {cmp11['jobs']['J1']['advance_min']} 分钟并全部按时；"
          f"M3 仍只占 150 分钟，W3 60 分钟没有浪费。")
    print(f"  · 12:00 到岗：W1 已返岗，M3 同一时刻只能跑一道，W3 的 60 分钟窗口"
          f"（12:00–13:00）内已无可用钻工序，实际占用 {w(c12, 'W3')['used_min']} 分钟，"
          f"工序变动 {cmp12['summary']['changed_ops']} 道，交期无改善。")
    print()
    failed = [k for k, v in checks.items() if not v]
    print(f"硬校验：{'全部通过' if ok else '未通过 -> ' + ', '.join(failed)}")
    print(f"输出：{OUT.relative_to(ROOT)}")
    return 0 if ok else 1


def snapshot_skills(snap):
    return {p: sorted(kinds) for p, kinds in snap["workers"].items()}


if __name__ == "__main__":
    raise SystemExit(main())
