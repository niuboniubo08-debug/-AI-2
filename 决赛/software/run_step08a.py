# -*- coding: utf-8 -*-
r"""决赛第 08a 步运行入口：备用设备调配与交期对比（合成案例）

运行（项目根目录）
    .\.venv\Scripts\python.exe .\决赛\software\run_step08a.py

场景：10:30（事件时刻 150 分钟）两张工单已判定延期，计划员临时借用一台合格
钻床 M4，试算 60 分钟 / 50 分钟两种开放窗口对交期、工序变动与设备负荷的影响。

数据来源：复用第 06 步 `snap_with(CAL)`（M1/M2/M3 与 W1/W2 的日历），
本文件只做案例常量与三组组装；求解、校验、指标、负荷全部调用现有内核。

输出：决赛/software/step08a_compare_results.json
合成案例，交期按末道工序预计完工核算；不读企业工作簿，不用第 05 步候选关系。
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
import run_step06 as s06                        # noqa: E402  仅复用 snap_with()/CAL
import sched_core as sc                         # noqa: E402

OUT = HERE / "step08a_compare_results.json"
EVENT_AT = 150
DUE = {"J1": 240, "J2": 390}
SPARE = "M4"
WINDOWS = [("M4 开放 11:00–12:00", [[180, 240]]),
           ("M4 开放 11:00–11:50", [[180, 230]])]
FROZEN = [
    {"job": "J1", "seq": 10, "kind": "铣", "min": 120, "machine": "M1", "worker": "W1",
     "start": 0, "end": 120, "frozen": True, "note": "已完成"},
    {"job": "J2", "seq": 10, "kind": "铣", "min": 180, "machine": "M2", "worker": "W2",
     "start": 0, "end": 180, "frozen": True, "note": "正在进行"},
]


def base_snapshot() -> dict:
    """snap_with(CAL) 的独立深拷贝 + 本步场景修改（事件时刻/交期/备用机登记）。"""
    snap = copy.deepcopy(s06.snap_with(s06.CAL))
    snap["event_at"] = EVENT_AT
    for job, due in DUE.items():
        snap["orders"][job]["due"] = due
    # 备用机加入合格钻床列表；availability.machines 仍不列 M4 => 未开放
    snap["machines"]["钻"] = sorted(set(snap["machines"]["钻"]) | {SPARE})
    assert SPARE not in snap["availability"]["machines"], "基准中 M4 不应有可用时段"
    return snap


def frozen_rows(snap):
    rows = []
    for f in FROZEN:
        r = dict(f)
        r["start_hhmm"] = sc.hhmm(snap, r["start"])
        r["end_hhmm"] = sc.hhmm(snap, r["end"])
        rows.append(r)
    return rows


def main() -> int:
    snap0 = base_snapshot()
    frozen = frozen_rows(snap0)

    base = pc.build_plan(snap0, frozen, "基准（M4 未开放）")
    if not base["state"]["usable"]:
        raise SystemExit("基准方案不可用：" + base["state"]["reason"])

    cands = []
    for label, wins in WINDOWS:
        snap = copy.deepcopy(snap0)
        snap["availability"]["machines"][SPARE] = [list(w) for w in wins]
        plan = pc.build_plan(snap, frozen, label, change_basis=base["rows"])
        plan["m4_window"] = [list(w) for w in wins]
        plan["compare"] = (pc.compare(base, plan) if plan["state"]["usable"] else None)
        cands.append(plan)

    def op_of(plan, job, seq):
        return next((r for r in plan["rows"] if r["job"] == job and int(r["seq"]) == seq), None)

    c60, c50 = cands
    cmp60, cmp50 = c60["compare"], c50["compare"]

    checks = {
        "base_usable": base["state"]["usable"],
        "base_j1_360_120": base["metrics"]["per_job"]["J1"]["end"] == 360
        and base["metrics"]["per_job"]["J1"]["tardiness"] == 120,
        "base_j2_450_60": base["metrics"]["per_job"]["J2"]["end"] == 450
        and base["metrics"]["per_job"]["J2"]["tardiness"] == 60,
        "base_on_time_0_of_2": base["metrics"]["on_time"] == "0/2",
        "base_weighted_420": base["metrics"]["weighted_tardiness"] == 420,
        "c60_usable": c60["state"]["usable"] and not c60["state"]["problems"],
        "c60_weighted_0": c60["metrics"]["weighted_tardiness"] == 0,
        "c60_on_time_2_of_2": c60["metrics"]["on_time"] == "2/2",
        "c60_j1_240": c60["metrics"]["per_job"]["J1"]["end"] == 240,
        "c60_j2_390": c60["metrics"]["per_job"]["J2"]["end"] == 390,
        "c60_j1_op_on_m4": (op_of(c60, "J1", 20) or {}).get("machine") == SPARE,
        "c60_j2_op_on_m3": (op_of(c60, "J2", 20) or {}).get("machine") == "M3",
        "c60_m3_used_90": c60["load"]["machines"]["M3"]["used_min"] == 90,
        "c60_m4_used_60": c60["load"]["machines"]["M4"]["used_min"] == 60,
        "c60_changed_two": cmp60["summary"]["changed_ops"] == 2
        and {(m["job"], m["seq"]) for m in cmp60["changes"]} == {("J1", 20), ("J2", 20)},
        "c60_j1_advance_120": cmp60["jobs"]["J1"]["advance_min"] == 120,
        "c60_j2_advance_60": cmp60["jobs"]["J2"]["advance_min"] == 60,
        "c50_usable": c50["state"]["usable"],
        "c50_weighted_420": c50["metrics"]["weighted_tardiness"] == 420,
        "c50_no_change": cmp50["summary"]["changed_ops"] == 0,
        "c50_no_advance": all(v["advance_min"] == 0 for v in cmp50["jobs"].values()),
        "frozen_kept_two": sum(1 for r in c60["rows"] if r["frozen"]) == 2
        and all(op_of(c60, f["job"], f["seq"])["frozen"] for f in FROZEN),
        "frozen_times_kept": all(
            (op_of(c60, f["job"], f["seq"])["start"], op_of(c60, f["job"], f["seq"])["end"])
            == (f["start"], f["end"]) for f in FROZEN),
        "base_m4_not_listed": base["load"]["machines"][SPARE]["calendar_listed"] is False,
        "load_reports_ok": base["load"]["ok"] and c60["load"]["ok"] and c50["load"]["ok"],
    }
    ok = all(checks.values())

    payload = {
        "meta": {
            "step": "决赛第 08a 步 · 备用设备调配与交期对比",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "synthetic_data": True,
            "notice": "合成案例，交期按末道工序预计完工核算；不读企业工作簿，不用第 05 步候选关系",
            "source": "run_step06.snap_with(CAL) 的深拷贝 + 本步常量（event_at=150, "
                      "due J1=240/J2=390, 备用机 M4 入合格钻床列表）",
            "calendar_axis": "首日 08:00 = 0；半开区间；第 k 班窗口 = [k*1440, k*1440+480)",
            "event_at": EVENT_AT, "event_at_hhmm": sc.hhmm(snap0, EVENT_AT),
            "due": DUE,
            "solver_params": pc.DEFAULT_SOLVER,
            "weights": {j: snap0["orders"][j]["weight"] for j in snap0["orders"]},
            "python": platform.python_version(),
            "ortools": __import__("ortools").__version__,
        },
        "inputs": {
            "base_snapshot": {k: snap0[k] for k in ("machines", "workers", "shift", "event_at")},
            "base_availability": snap0["availability"],
            "orders": {j: {"due": od["due"], "weight": od["weight"]} for j, od in snap0["orders"].items()},
            "frozen_rows": frozen,
            "candidates": [{"label": l, "availability.machines.M4": w} for l, w in WINDOWS],
            "input_diff": "基准 availability.machines 省略 M4（备用机未开放）；候选仅把 "
                          "availability.machines.M4 设为 [[180,240]] / [[180,230]]，其余输入完全一致",
        },
        "plans": [{
            "label": p["label"],
            "m4_window": p.get("m4_window"),
            "state": p["state"],
            "rows": p["rows_brief"],
            "metrics": p["metrics"],
            "load": p["load"],
            "compare_to_base": p.get("compare"),
        } for p in [base] + cands],
        "checks": checks,
        "checks_ok": ok,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------------------------------------------------------------- 控制台
    print("== 决赛第 08a 步 · 备用设备调配与交期对比（合成案例） ==")
    print(f"事件时刻 {sc.hhmm(snap0, EVENT_AT)}；J1 交期 {sc.hhmm(snap0, DUE['J1'])}、"
          f"J2 交期 {sc.hhmm(snap0, DUE['J2'])}；备用机 {SPARE} 两种开放窗口")
    print()
    hdr = f"{'方案':<22}{'J1完工/延期':>14}{'J2完工/延期':>14}{'按时':>7}{'加权延期':>9}{'变动':>5}"
    print(hdr)
    for p in [base] + cands:
        m = p["metrics"]
        j1, j2 = m["per_job"]["J1"], m["per_job"]["J2"]
        nchg = 0 if p is base else p["compare"]["summary"]["changed_ops"]
        print(f"{p['label']:<22}{j1['end_hhmm'] + '/' + str(j1['tardiness']):>14}"
              f"{j2['end_hhmm'] + '/' + str(j2['tardiness']):>14}"
              f"{m['on_time']:>7}{m['weighted_tardiness']:>9.0f}{nchg:>5}"
              f"   [{p['state']['status_zh']}]")
    print()
    print("逐单对比（提前分钟 = 基准完工 − 候选完工，负值表示推迟）")
    for p in cands:
        cmp = p["compare"]
        print(f"  [{p['label']}] 变动工序 {cmp['summary']['changed_ops']} 道；"
              f"总加权延期 {cmp['summary']['base_weighted']} → {cmp['summary']['cand_weighted']}；"
              f"全部完工 {cmp['summary']['base_makespan_hhmm']} → {cmp['summary']['cand_makespan_hhmm']}")
        for job, v in cmp["jobs"].items():
            print(f"    {job}：交期 {v['due_hhmm']}，{v['base_end_hhmm']} → {v['cand_end_hhmm']}，"
                  f"延期 {v['base_tardiness']} → {v['cand_tardiness']} 分钟，"
                  f"提前 {v['advance_min']} 分钟，按时 {v['base_on_time']} → {v['cand_on_time']}")
        for mv in cmp["changes"]:
            print(f"    变动 {mv['job']}#{mv['seq']}（{','.join(mv.get('fields', []))}）："
                  f"{mv['from']['machine']}/{mv['from']['worker']} {sc.hhmm(p['snapshot'], mv['from']['start'])}"
                  f" → {mv['to']['machine']}/{mv['to']['worker']} {sc.hhmm(p['snapshot'], mv['to']['start'])}")
    print()
    print("首班 M3 / M4 占用（分钟）")
    for p in [base] + cands:
        load = p["load"]["machines"]
        m3, m4 = load.get("M3", {}), load.get(SPARE, {})
        m4_note = "" if m4.get("calendar_listed") else "（未开放，无可用时段）"
        print(f"  {p['label']:<22} M3 已占 {m3.get('used_min')} / 可用 {m3.get('capacity_min')}"
              f"；M4 已占 {m4.get('used_min')} / 可用 {m4.get('capacity_min')}{m4_note}")
    print()
    print("结论：")
    print(f"  · 基准 0/2 按时、总加权延期 {base['metrics']['weighted_tardiness']}："
          f"J1 卡在 M3 于 {sc.hhmm(snap0, 300)} 才能开工，J2 排在其后。")
    print(f"  · 60 分钟窗口（11:00–12:00）：J1#20 转 M4、J2#20 留在 M3 并提前 60 分钟，"
          f"两张工单全部按时，M3 占用 {base['load']['machines']['M3']['used_min']} → "
          f"{c60['load']['machines']['M3']['used_min']} 分钟，M4 占用 "
          f"{c60['load']['machines'][SPARE]['used_min']} 分钟——两张工单同时受益。")
    print(f"  · 50 分钟窗口（11:00–11:50）：容纳不了 J1#20（60 分钟）与 J2#20（90 分钟）任一道，"
          f"原计划照旧执行，变动 {cmp50['summary']['changed_ops']} 道，交期无改善。")
    print()
    failed = [k for k, v in checks.items() if not v]
    print(f"硬校验：{'全部通过' if ok else '未通过 -> ' + ', '.join(failed)}")
    print(f"输出：{OUT.relative_to(ROOT)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
