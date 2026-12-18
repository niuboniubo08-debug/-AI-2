# -*- coding: utf-8 -*-
r"""决赛第 06 步运行入口：设备与人员可用时段（全部为合成数据）

运行（项目根目录）
    .\.venv\Scripts\python.exe .\决赛\software\run_step06.py

演示项
  A 合成日历：同一组工单分别在「无日历」与「有资源日历」下求解，后者出现
    因设备/人员可用窗口而整段延后的工序；两解都过独立校验。
  B 旧快照兼容：不带 availability 的快照交给同一求解函数，逐行复现第 01 步
    `step1_results.json` 的候选 C（工单/工序/设备/人员/起止）。
  C 冻结工序违反日历：冻结行落在设备不可用时段 -> CP-SAT 实际状态 INFEASIBLE，
    独立 validate() 指出具体工单、工序与资源。
  D 日历输入错误：结束不晚于开始、非整数、越界、重叠、空区间、未知资源，
    由 check_snapshot() 分别报出。
  E 资源未列出：给出 availability 却漏掉某资源 -> 视为无可用时段 => 不可行，
    不回退「全天可用」。

输出：决赛/software/step06_calendar_results.json（合成数据，不含企业标识）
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
EXP_DIR = ROOT / "02-急单插入实验"
for p in (HERE, EXP_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import ortools                                   # noqa: E402
import sched_core as sc                          # noqa: E402

OUT = HERE / "step06_calendar_results.json"
SOLVER = {"time_limit": 30.0, "stage2_time_limit": 10.0, "seed": 0, "workers": 8}

# ------------------------------------------------------------------ 合成快照

BASE = {
    "orders": {
        "J1": {"arrive": 0, "ready": 0, "due": 600, "weight": 3,
               "ops": [{"seq": 10, "kind": "铣", "min": 120},
                       {"seq": 20, "kind": "钻", "min": 60}]},
        "J2": {"arrive": 0, "ready": 0, "due": 900, "weight": 1,
               "ops": [{"seq": 10, "kind": "铣", "min": 180},
                       {"seq": 20, "kind": "钻", "min": 90}]},
    },
    "machines": {"铣": ["M1", "M2"], "钻": ["M3"]},
    "workers": {"W1": ["铣", "钻"], "W2": ["铣"]},
    "shift": {"day": 480, "span": 1440, "days": 2},
    "event_at": 0,
}

CAL = {
    "machines": {"M1": [[0, 480]], "M2": [[0, 960]], "M3": [[300, 900]]},
    "workers": {"W1": [[0, 960]], "W2": [[0, 960]]},
}


def snap_with(avail=None, mutate=None) -> dict:
    s = copy.deepcopy(BASE)
    if avail is not None:
        s["availability"] = copy.deepcopy(avail)
    if mutate:
        mutate(s)
    return s


def rows_brief(rows) -> list:
    keep = ("job", "seq", "kind", "min", "machine", "worker",
            "start", "start_hhmm", "end", "end_hhmm", "frozen")
    return [{k: r.get(k) for k in keep} for r in rows]


def _solve(snap):
    return sc.solve(snap, **SOLVER)


def _pick(rows, job, seq):
    return next((r for r in rows if r["job"] == job and int(r["seq"]) == seq), None)


# ------------------------------------------------------------------ A 合成日历

def case_a():
    plain = _solve(snap_with())
    cal = _solve(snap_with(CAL))
    rows0, rows1 = plain["rows"], cal["rows"]

    drill0 = _pick(rows0, "J1", 20)
    drill1 = _pick(rows1, "J1", 20)
    delay = (drill1["start"] - drill0["start"]) if (drill0 and drill1) else None
    # 日历下 M3 最早 300 分钟（13:00）才可用
    forced = [r for r in rows1 if r["kind"] == "钻"]
    return {
        "what": "同一合成工单，无日历 vs 有资源日历（M3 于 300 分钟才对钻工序开放）",
        "plain": {"status": plain["status"], "status_zh": plain["status_zh"],
                  "weighted_tardiness": plain["weighted_tardiness"],
                  "makespan_hhmm": plain["makespan_hhmm"], "rows": rows_brief(rows0),
                  "validate": sc.validate(snap_with(), rows0, label="A0")},
        "calendar": {"status": cal["status"], "status_zh": cal["status_zh"],
                     "weighted_tardiness": cal["weighted_tardiness"],
                     "makespan_hhmm": cal["makespan_hhmm"], "rows": rows_brief(rows1),
                     "validate": sc.validate(snap_with(CAL), rows1, label="A1")},
        "delayed_op": {"job": "J1", "seq": 20, "kind": "钻",
                       "plain_start": drill0["start"] if drill0 else None,
                       "calendar_start": drill1["start"] if drill1 else None,
                       "delay_min": delay,
                       "machine": drill1["machine"] if drill1 else None,
                       "reason": "设备 M3 的可用区间从 300 分钟开始，钻工序无法整段落在更早的窗口"},
        "calendar_ops": [{"job": r["job"], "seq": r["seq"], "machine": r["machine"],
                          "worker": r["worker"], "start": r["start"], "end": r["end"]}
                         for r in forced],
    }


# ------------------------------------------------------------------ B 旧快照兼容

def case_b():
    import run_step1 as rs                     # 不调用 main()，不会覆盖 step1_results.json
    ex = rs.ex
    snap = rs.snapshot_from_experiment()
    baseline = ex.build_baseline()
    frozen = [dict(r, frozen=True) for r in baseline if r["start"] < ex.FREEZE_AT]
    res = sc.solve(snap, frozen_rows=frozen, change_basis=baseline, **SOLVER)
    ref_path = HERE / "step1_results.json"
    ref = json.loads(ref_path.read_text(encoding="utf-8")) if ref_path.exists() else {}
    ref_c = ref.get("candidate_c", {})
    key = lambda r: (r["job"], int(r["seq"]))   # noqa: E731
    now = {key(r): (r["machine"], r["worker"], r["start"], r["end"]) for r in res["rows"]}
    old = {key(r): (r["machine"], r["worker"], r["start"], r["end"])
           for r in ref_c.get("rows", [])}
    same_rows = bool(old) and now == old
    return {
        "what": "不带 availability 的旧快照仍走全局班次路径，复现第 01 步候选 C",
        "status": res["status"], "status_zh": res["status_zh"],
        "weighted_tardiness": res["weighted_tardiness"],
        "makespan_hhmm": res["makespan_hhmm"],
        "ref_weighted_tardiness": ref_c.get("weighted_tardiness"),
        "ref_makespan_hhmm": ref_c.get("makespan_hhmm"),
        "rows_match_step1": same_rows,
        "rows_now": rows_brief(res["rows"]),
        "validate": sc.validate(snap, res["rows"], frozen_rows=frozen, label="B"),
        "ref_path": str(ref_path),
        "ref_found": bool(ref_c),
    }


# ------------------------------------------------------------------ C 冻结违反日历

def case_c():
    snap = snap_with(CAL)
    frozen = [{"job": "J1", "seq": 20, "kind": "钻", "min": 60,
               "machine": "M3", "worker": "W1", "start": 120, "end": 180,
               "start_hhmm": sc.hhmm(snap, 120), "end_hhmm": sc.hhmm(snap, 180),
               "frozen": True}]
    res = sc.solve(snap, frozen_rows=frozen, **SOLVER)
    # 独立校验：把冻结行混入一份完整行集，验证它能指出具体工单/工序/资源
    base = _solve(snap)
    rows = [dict(r) for r in base["rows"]]
    for i, r in enumerate(rows):
        if r["job"] == "J1" and int(r["seq"]) == 20:
            rows[i] = dict(frozen[0])
    problems = sc.validate(snap, rows, frozen_rows=frozen, label="C")
    hits = [p for p in problems if "J1#20" in p and "不可用时段" in p]
    return {
        "what": "冻结工序 J1#20 固定在 120–180 分钟，但 M3 从 300 分钟才可用",
        "status": res["status"], "status_zh": res["status_zh"],
        "rows": rows_brief(res["rows"]),
        "note": res["stages"][0].get("note", "") if res["stages"] else "",
        "validate_problems": problems,
        "validate_hits_on_frozen": hits,
    }


# ------------------------------------------------------------------ D 输入错误

def case_d():
    variants = [
        ("结束不晚于开始", snap_with({"machines": {"M1": [[300, 300]], "M2": [[0, 960]], "M3": [[0, 900]]},
                                   "workers": {"W1": [[0, 960]], "W2": [[0, 960]]}})),
        ("非整数边界", snap_with({"machines": {"M1": [[0.5, 120]], "M2": [[0, 960]], "M3": [[0, 900]]},
                               "workers": {"W1": [[0, 960]], "W2": [[0, 960]]}})),
        ("超出排程窗口", snap_with({"machines": {"M1": [[0, 5000]], "M2": [[0, 960]], "M3": [[0, 900]]},
                                 "workers": {"W1": [[0, 960]], "W2": [[0, 960]]}})),
        ("区间重叠", snap_with({"machines": {"M1": [[0, 200], [100, 300]], "M2": [[0, 960]], "M3": [[0, 900]]},
                             "workers": {"W1": [[0, 960]], "W2": [[0, 960]]}})),
        ("空区间", snap_with({"machines": {"M1": [[0, 480]], "M2": [], "M3": [[0, 900]]},
                            "workers": {"W1": [[0, 960]], "W2": [[0, 960]]}})),
        ("未知资源", snap_with({"machines": {"M9": [[0, 480]]},
                             "workers": {"W1": [[0, 960]], "W2": [[0, 960]]}})),
    ]
    out = []
    for name, snap in variants:
        probs = sc.check_snapshot(snap)
        out.append({"case": name, "problems": probs,
                    "reported": bool(probs),
                    "first": probs[0] if probs else ""})
    return {"what": "日历输入错误的快照校验", "variants": out,
            "all_reported": all(v["reported"] for v in out)}


# ------------------------------------------------------------------ E 资源未列出

def case_e():
    snap = snap_with({"machines": {"M1": [[0, 480]], "M2": [[0, 960]]},   # 漏掉 M3
                      "workers": {"W1": [[0, 960]], "W2": [[0, 960]]}})
    probs = sc.check_snapshot(snap)          # 结构合法：只是没列 M3
    res = _solve(snap)
    return {
        "what": "给出 availability 但漏列钻工序设备 M3：视为无可用时段，不回退全天可用",
        "snapshot_problems": probs,
        "status": res["status"], "status_zh": res["status_zh"],
        "note": res["stages"][0].get("note", "") if res["stages"] else "",
        "rows": len(res["rows"]),
    }


# ------------------------------------------------------------------ 主流程

def main() -> int:
    a, b, c, d, e = case_a(), case_b(), case_c(), case_d(), case_e()

    checks = {
        "a_plain_feasible": a["plain"]["status"] in ("OPTIMAL", "FEASIBLE"),
        "a_calendar_feasible": a["calendar"]["status"] in ("OPTIMAL", "FEASIBLE"),
        "a_validate_clean": not a["plain"]["validate"] and not a["calendar"]["validate"],
        "a_delay_from_calendar": bool(a["delayed_op"]["delay_min"]) and a["delayed_op"]["delay_min"] >= 180,
        "a_all_drill_after_300": all(op["start"] >= 300 for op in a["calendar_ops"]),
        "b_old_snapshot_feasible": b["status"] in ("OPTIMAL", "FEASIBLE"),
        "b_reproduce_step1_rows": b["rows_match_step1"],
        "b_weighted_equal": b["weighted_tardiness"] == b["ref_weighted_tardiness"],
        "b_validate_clean": not b["validate"],
        "c_infeasible_preserved": c["status"] == "INFEASIBLE",
        "c_validate_reports_resource": bool(c["validate_hits_on_frozen"]),
        "d_all_input_errors_reported": d["all_reported"],
        "e_unlisted_means_unavailable": e["status"] == "INFEASIBLE" and not e["rows"],
        "snapshot_still_valid_without_calendar": not sc.check_snapshot(snap_with()),
    }
    ok = all(checks.values())

    payload = {
        "meta": {
            "step": "决赛第 06 步 · 排程内核支持设备与人员可用时段",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "synthetic_data": True,
            "notice": "全部为合成数据：工单 J1/J2、设备 M1–M3、人员 W1/W2 均为虚构；"
                      "本步不读取企业工作簿，不推断真实班次/停机/在岗时段。",
            "calendar_axis": "首日 08:00 = 0；半开区间 [开始, 结束)；第 k 班窗口 = [k*1440, k*1440+480)",
            "availability_schema": {"machines": {"M1": "[[start, end), ...]"},
                                    "workers": {"W1": "[[start, end), ...]"}},
            "solver_params": SOLVER,
            "python": platform.python_version(),
            "ortools": ortools.__version__,
            "platform": platform.platform(),
        },
        "snapshot_base": BASE,
        "snapshot_calendar": CAL,
        "case_a_calendar_vs_plain": a,
        "case_b_legacy_snapshot": b,
        "case_c_frozen_violation": c,
        "case_d_input_errors": d,
        "case_e_unlisted_resource": e,
        "checks": checks,
        "checks_ok": ok,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------------------------------------------------------------- 控制台
    print("== 决赛第 06 步 · 设备与人员可用时段（合成数据） ==")
    print(f"ortools {ortools.__version__} / Python {platform.python_version()}")
    print()
    print("A 日历 vs 无日历（M3 自 300 分钟起可用）")
    print(f"{'方案':<8}{'状态':<10}{'加权延期':>8}{'全部完工':>10}  校验问题")
    for name, block in (("无日历", a["plain"]), ("有日历", a["calendar"])):
        print(f"{name:<8}{block['status_zh']:<10}{block['weighted_tardiness']:>8.0f}"
              f"{block['makespan_hhmm']:>10}  {len(block['validate'])} 项")
    print(f"  工序 J1#20 钻：无日历 {a['delayed_op']['plain_start']} 分钟 -> "
          f"有日历 {a['delayed_op']['calendar_start']} 分钟，"
          f"推迟 {a['delayed_op']['delay_min']} 分钟")
    print("  日历下钻工序：", "；".join(
        f"{op['job']}#{op['seq']} {op['machine']}/{op['worker']} "
        f"{sc.hhmm(snap_with(CAL), op['start'])}-{sc.hhmm(snap_with(CAL), op['end'])}"
        for op in a["calendar_ops"]))
    print()
    print(f"B 旧快照兼容：{b['status_zh']}，加权延期 {b['weighted_tardiness']}，"
          f"逐行复现第 01 步={b['rows_match_step1']}，校验 {len(b['validate'])} 项")
    print()
    print(f"C 冻结违反日历：状态 {c['status']}（CP-SAT 原样返回）")
    for p in c["validate_hits_on_frozen"]:
        print("  -", p)
    print()
    print("D 日历输入错误：")
    for v in d["variants"]:
        print(f"  · {v['case']:<8} {'已报错' if v['reported'] else '未报错'}：{v['first']}")
    print()
    print(f"E 漏列资源：状态 {e['status']}，行数 {e['rows']}（视为无可用时段，不回退全天）")
    print()
    failed = [k for k, v in checks.items() if not v]
    print(f"硬校验：{'全部通过' if ok else '未通过 -> ' + ', '.join(failed)}")
    print(f"输出：{OUT.relative_to(ROOT)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
