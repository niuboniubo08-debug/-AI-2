# -*- coding: utf-8 -*-
r"""决赛第 1 步运行入口：样例适配器 + A/B 对照 + CP-SAT 候选 C + 扰动检查

职责边界：
- 本文件只做「适配与对照」：从 02-急单插入实验/experiment.py 的常量与函数取出
  合成数据、基准计划、策略 A/B，拼成快照交给 sched_core.solve()。
- 求解逻辑全部在 sched_core.py，本文件不建模、不写死任何工单号或时长。
- 不调用 experiment.run() / main()，以免覆盖初赛 results.json。

运行（项目根目录）：
    .\.venv\Scripts\python.exe .\决赛\software\run_step1.py
输出：
    决赛/software/step1_results.json
"""

from __future__ import annotations

import json
import platform
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent          # 决赛/software
ROOT = HERE.parents[1]                          # 项目根
EXP_DIR = ROOT / "02-急单插入实验"

for p in (HERE, EXP_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import ortools                                   # noqa: E402
import experiment as ex                          # noqa: E402  只按函数调用
import sched_core as sc                          # noqa: E402

TIME_LIMIT = 30.0
STAGE2_TIME_LIMIT = 10.0
SEED = 0
WORKERS = 8
U_TURN_PERTURBED = 35                            # 仅改 U 末道车削：25 -> 35


# ------------------------------------------------------------------ 适配器

def snapshot_from_experiment(u_turn_min: int | None = None) -> dict:
    """把初赛常量拼成快照；u_turn_min 非空时只替换 U 的车削时长。"""
    orders = {}
    for job, od in ex.ORDERS.items():
        ops = []
        for seq, kind, dur in ex.ops_of(job):
            if u_turn_min is not None and job == "U" and kind == "车":
                dur = int(u_turn_min)
            ops.append({"seq": seq, "kind": kind, "min": int(dur)})
        orders[job] = {"arrive": od["arrive"], "ready": od["ready"],
                       "due": od["due"], "weight": od["w"], "ops": ops}
    return {
        "orders": orders,
        "machines": {k: list(v) for k, v in ex.MACHINES.items()},
        "workers": {k: list(v) for k, v in ex.WORKERS.items()},
        "shift": {"day": ex.DAY, "span": ex.SPAN, "days": ex.MAX_DAYS},
        "event_at": ex.FREEZE_AT,
    }


def rows_brief(rows) -> list:
    """裁成 JSON 友好的工序行（保留判定所需的全部字段）。"""
    keep = ("job", "seq", "kind", "min", "machine", "worker",
            "start", "start_hhmm", "end", "end_hhmm", "frozen", "held",
            "hold_reason")
    return [{k: r.get(k) for k in keep} for r in rows]


def metrics_brief(m: dict) -> dict:
    return {"per_job": m["per_job"], "weighted_tardiness": m["weighted_tardiness"],
            "on_time": m["on_time"], "makespan": m["makespan"],
            "makespan_hhmm": m["makespan_hhmm"],
            "wait": m["wait"], "processing": m["processing"]}


# ------------------------------------------------------------------ 主流程

def main() -> int:
    snap = snapshot_from_experiment()
    snap_problems = sc.check_snapshot(snap)

    # 初赛三份排程：只调函数
    baseline = ex.build_baseline()
    a_rows = ex.build_strategy_a(baseline)
    best_b, b_cands = ex.build_strategy_b(baseline)
    b_rows = best_b["rows"]

    frozen = [dict(r, frozen=True) for r in baseline if r["start"] < ex.FREEZE_AT]

    # 候选 C：从快照建模求解，冻结照原计划，其余最早从事件时刻开始
    c = sc.solve(snap, frozen_rows=frozen, change_basis=baseline, seed=SEED,
                 time_limit=TIME_LIMIT, stage2_time_limit=STAGE2_TIME_LIMIT,
                 workers=WORKERS)
    c_rows = c["rows"]

    # 指标：同一口径分别用内核与初赛函数复算，互相对照
    base_m = sc.metrics(snap, baseline)
    a_m = sc.metrics(snap, a_rows)
    b_m = sc.metrics(snap, b_rows)
    c_m = sc.metrics(snap, c_rows) if c_rows else None
    c_m_exp = ex.metrics(c_rows) if c_rows else None

    # 变动明细：相对原计划 7 行
    c_changes = sc.changes(snap, baseline, c_rows) if c_rows else []
    c_added = sc.added_count(baseline, c_rows) if c_rows else 0

    # 校验：初赛校验器（显式传三工单/冻结行/事件时刻）+ 快照驱动校验
    c_problems_exp = ex.validate(c_rows, frozen_rows=frozen,
                                 freeze_at=ex.FREEZE_AT,
                                 jobs=("J1", "J2", "U"), label="C") if c_rows else ["无工序行"]
    c_problems_snap = sc.validate(snap, c_rows, frozen_rows=frozen, label="C") if c_rows else ["无工序行"]

    # 扰动检查：仅把 U 末道车削 25 -> 35，用同一求解函数
    snap_p = snapshot_from_experiment(U_TURN_PERTURBED)
    c_p = sc.solve(snap_p, frozen_rows=frozen, change_basis=baseline, seed=SEED,
                   time_limit=TIME_LIMIT, stage2_time_limit=STAGE2_TIME_LIMIT,
                   workers=WORKERS)
    p_rows = c_p["rows"]
    u_turn = next((r for r in p_rows if r["job"] == "U" and r["kind"] == "车"), None)
    u_ops_p = [r for r in p_rows if r["job"] == "U"]
    u_end_p = max((r["end"] for r in u_ops_p), default=None)
    # 初赛校验器绑定原始常量（U 车削 25 分钟），用于扰动例时只能指出「与路线不符」，
    # 这正说明它没有跟着参数走；故按「问题全部是时长不符」判定，而不是要求零问题。
    p_problems_exp = ex.validate(p_rows, frozen_rows=frozen, freeze_at=ex.FREEZE_AT,
                                 jobs=("J1", "J2", "U"), label="P") if p_rows else ["无工序行"]
    p_exp_only_duration = bool(p_problems_exp) and all(
        "≠ 路线" in s and "U#20" in s for s in p_problems_exp)
    p_problems_snap = sc.validate(snap_p, p_rows, frozen_rows=frozen, label="P") if p_rows else ["无工序行"]

    # ---------------------------------------------------------------- 硬校验
    def hh(m):
        return sc.hhmm(snap, m)

    checks = {
        "snapshot_valid": not snap_problems,
        "c_feasible": bool(c_rows) and c["status"] in ("OPTIMAL", "FEASIBLE"),
        "c_status": c["status"],
        "c_optimal_proven": c["optimal_proven"],
        "a_u_end_1235": a_m["per_job"]["U"]["end_hhmm"] == "12:35",
        "a_weighted_480": abs(a_m["weighted_tardiness"] - 480) < 1e-9,
        "b_u_end_1135": b_m["per_job"]["U"]["end_hhmm"] == "11:35",
        "b_weighted_300": abs(b_m["weighted_tardiness"] - 300) < 1e-9,
        "c_weighted_le_300": bool(c_m) and c_m["weighted_tardiness"] <= 300 + 1e-9,
        "c_rows_7": len(c_rows) == 7,
        "c_metric_matches_experiment": bool(c_m and c_m_exp) and
        abs(c_m["weighted_tardiness"] - c_m_exp["weighted_tardiness"]) < 1e-9,
        "c_validate_experiment_clean": not c_problems_exp,
        "c_validate_snapshot_clean": not c_problems_snap,
        "c_frozen_two_rows": sum(1 for r in c_rows if r["frozen"]) == 2,
        "perturb_feasible": bool(p_rows) and c_p["status"] in ("OPTIMAL", "FEASIBLE"),
        "perturb_u_turn_35": bool(u_turn) and int(u_turn["min"]) == U_TURN_PERTURBED
        and u_turn["end"] - u_turn["start"] == U_TURN_PERTURBED,
        "perturb_u_end_ge_1145": bool(u_end_p) and u_end_p >= 225,
        "perturb_validate_experiment_only_duration_mismatch": p_exp_only_duration,
        "perturb_validate_snapshot_clean": not p_problems_snap,
    }
    # 求解结果与求解状态自洽：只有 OPTIMAL 才允许写「最优」
    statement_ok = ("最优" in c.get("optimality_statement", "")) == c["optimal_proven"]
    checks["statement_matches_status"] = statement_ok
    ok = all(v for k, v in checks.items() if isinstance(v, bool))

    result = {
        "meta": {
            "step": "决赛第 1 步 · 急单排程内核（OR-Tools CP-SAT）",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "synthetic_data": True,
            "data_source": "02-急单插入实验/experiment.py 的 ORDERS/MACHINES/WORKERS/"
                           "DAY/SPAN/MAX_DAYS/FREEZE_AT（合成案例，非企业真实数据）",
            "calendar": "首日 08:00 = 0；第 k 班窗口 = [k*1440, k*1440+480)",
            "event_at": ex.FREEZE_AT, "event_at_hhmm": hh(ex.FREEZE_AT),
            "weights": {k: v["w"] for k, v in ex.ORDERS.items()},
            "python": platform.python_version(),
            "ortools": ortools.__version__,
            "platform": platform.platform(),
            "solver_params": {"stage1_time_limit_s": TIME_LIMIT,
                              "stage2_time_limit_s": STAGE2_TIME_LIMIT,
                              "seed": SEED, "num_search_workers": WORKERS},
            "objective_note": "阶段 1 最小化总加权延期；阶段 2 锁定该值后最小化"
                              "(horizon+1)×原工序变动数 + 全部完工时刻",
        },
        "snapshot": snap,
        "baseline": {"rows": rows_brief(baseline), "metrics": metrics_brief(base_m)},
        "strategy_a": {"rows": rows_brief(a_rows), "metrics": metrics_brief(a_m),
                       "source": "experiment.build_strategy_a（五道原位保留）"},
        "strategy_b": {"rows": rows_brief(b_rows), "metrics": metrics_brief(b_m),
                       "chosen": {k: best_b[k] for k in
                                  ("order", "source", "weighted_tardiness",
                                   "changes", "makespan_hhmm")},
                       "candidates": [{k: v for k, v in cand.items() if k != "rows"}
                                      for cand in b_cands]},
        "candidate_c": {
            "status": c["status"], "status_zh": c["status_zh"],
            "optimal_proven": c["optimal_proven"],
            "optimality_statement": c["optimality_statement"],
            "weighted_tardiness": c["weighted_tardiness"],
            "weighted_tardiness_from_rows": c_m["weighted_tardiness"] if c_m else None,
            "n_changed": c["n_changed"], "changed_detail": c_changes,
            "added": c_added,
            "makespan": c["makespan"], "makespan_hhmm": c["makespan_hhmm"],
            "metrics": metrics_brief(c_m) if c_m else None,
            "stages": c["stages"],
            "rows": rows_brief(c_rows),
            "validation": {"experiment_validate": c_problems_exp,
                           "snapshot_validate": c_problems_snap},
            "frozen": [f"{r['job']}#{r['seq']}" for r in c_rows if r["frozen"]],
        },
        "perturbation": {
            "what": f"仅把 U 末道车削从 25 分钟改为 {U_TURN_PERTURBED} 分钟，"
                    f"其余输入、冻结行、求解参数不变",
            "status": c_p["status"], "status_zh": c_p["status_zh"],
            "weighted_tardiness": c_p["weighted_tardiness"],
            "u_turn_row": rows_brief([u_turn]) if u_turn else None,
            "u_end": u_end_p,
            "u_end_hhmm": sc.hhmm(snap_p, u_end_p) if u_end_p is not None else None,
            "expect": "车削实际占用 35 分钟；U 完工不早于 11:45（坐标 225）",
            "validation": {"experiment_validate": p_problems_exp,
                           "experiment_validate_note": "初赛校验器绑定原始常量（U 车削 25 分钟），"
                                                       "本扰动例中它按 25 分钟判「≠ 路线」，"
                                                       "属预期；快照驱动校验用扰动后的快照，结果应为零问题",
                           "snapshot_validate": p_problems_snap},
            "rows": rows_brief(p_rows),
        },
        "checks": checks,
        "checks_ok": ok,
    }

    out = HERE / "step1_results.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------------------------------------------------------------- 控制台摘要
    print("== 决赛第 1 步 · 急单排程内核 ==")
    print(f"ortools {ortools.__version__} / Python {platform.python_version()}")
    print(f"快照自检：{'通过' if not snap_problems else snap_problems}")
    print()
    print(f"{'方案':<10}{'U完工':>8}{'U延期':>7}{'J2延期':>7}{'加权延期':>9}"
          f"{'变动':>5}{'新增':>5}{'全部完工':>11}")
    for name, m, ch, ad in (("A", a_m, 0, 2), ("B", b_m, best_b["changes"], 2)):
        pj = m["per_job"]
        print(f"{name:<10}{pj['U']['end_hhmm']:>8}{pj['U']['tardiness']:>7}"
              f"{pj['J2']['tardiness']:>7}{m['weighted_tardiness']:>9.0f}"
              f"{ch:>5}{ad:>5}{m['makespan_hhmm']:>11}")
    pj = c_m["per_job"]
    print(f"{'C(CP-SAT)':<10}{pj['U']['end_hhmm']:>8}{pj['U']['tardiness']:>7}"
          f"{pj['J2']['tardiness']:>7}{c['weighted_tardiness']:>9.0f}"
          f"{c['n_changed']:>5}{c_added:>5}{c['makespan_hhmm']:>11}")
    print()
    print("C 逐工序：")
    print(f"{'工单':<6}{'序':<4}{'工序':<5}{'设备':<5}{'人员':<5}{'开始':>7}{'结束':>7}"
          f"{'分钟':>5}{'冻结':>5}")
    for r in c_rows:
        print(f"{r['job']:<6}{r['seq']:<4}{r['kind']:<5}{r['machine']:<5}{r['worker']:<5}"
              f"{r['start_hhmm']:>7}{r['end_hhmm']:>7}{r['min']:>5}"
              f"{'是' if r['frozen'] else '否':>5}")
    print()
    print(f"求解状态：{c['status']} / {c['status_zh']}；最优性表述：{c['optimality_statement']}")
    print(f"C 校验：初赛校验器 {len(c_problems_exp)} 项 / 快照校验 {len(c_problems_snap)} 项")
    for p in c_problems_exp + c_problems_snap:
        print("  -", p)
    print()
    print(f"扰动（U 车削 25→{U_TURN_PERTURBED}）：状态 {c_p['status']}，"
          f"U 车削 {u_turn['start_hhmm']}-{u_turn['end_hhmm']} "
          f"占用 {u_turn['end'] - u_turn['start']} 分钟，"
          f"U 完工 {sc.hhmm(snap_p, u_end_p)}；快照校验 "
          f"{len(p_problems_snap)} 项问题；初赛校验器 {len(p_problems_exp)} 项"
          f"（预期：仅 U#20 时长与原始常量 25 分钟不符）")
    for p in p_problems_snap:
        print("  -", p)
    print()
    failed = [k for k, v in checks.items() if v is False]
    print(f"硬校验：{'全部通过' if ok else '未通过 -> ' + ', '.join(failed)}")
    print(f"输出：{out.relative_to(ROOT)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())