# -*- coding: utf-8 -*-
r"""决赛第 07 步运行入口：班次负荷与人机共同空档（合成样例）

运行（项目根目录）
    .\.venv\Scripts\python.exe .\决赛\software\run_step07.py

读取第 06 步 `step06_calendar_results.json`：
  snapshot = deepcopy(snapshot_base) + availability = snapshot_calendar
  rows/status = case_a_calendar_vs_plain.calendar
再复用 `case_a_calendar_vs_plain.plain` 验证旧快照（无日历）口径，
用 `case_e_unlisted_resource` 的 INFEASIBLE 状态验证“无解不算负荷”。
输出：决赛/software/step07_load_results.json（合成数据，仅反映已排工序负荷）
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

import resource_load as rl                      # noqa: E402
import sched_core as sc                         # noqa: E402

SRC = HERE / "step06_calendar_results.json"
OUT = HERE / "step07_load_results.json"


def brief_rows(rows):
    keep = ("job", "seq", "kind", "min", "machine", "worker",
            "start", "start_hhmm", "end", "end_hhmm", "frozen")
    return [{k: r.get(k) for k in keep} for r in rows]


def find_block(report, side, name, shift=0):
    for s in report["shifts"]:
        if s["index"] != shift:
            continue
        for b in s[side]:
            if b["resource"] == name:
                return b
    return None


def counterexample():
    """两段各 15 分钟的共同空档，放不下一项连续 30 分钟的任务。"""
    snap = {
        "orders": {"T1": {"arrive": 0, "ready": 0, "due": 480, "weight": 1,
                          "ops": [{"seq": 10, "kind": "钻", "min": 30}]}},
        "machines": {"钻": ["Mx"]},
        "workers": {"Wx": ["钻"]},
        "shift": {"day": 480, "span": 1440, "days": 1},
        "event_at": 0,
        "availability": {"machines": {"Mx": [[0, 60]]},
                         "workers": {"Wx": [[0, 60]]}},
    }
    rows = [{"job": "T1", "seq": 10, "kind": "钻", "min": 30, "machine": "Mx",
             "worker": "Wx", "start": 15, "end": 45, "start_hhmm": "08:15",
             "end_hhmm": "08:45", "frozen": False}]
    rep = rl.load_report(snap, rows)
    s30 = rl.common_slot(snap, rows, 0, "钻", "Mx", "Wx", 30)
    s15 = rl.common_slot(snap, rows, 0, "钻", "Mx", "Wx", 15)
    return {
        "what": "合成反例：人机共有两段各 15 分钟空档（08:00–08:15、08:45–09:00），中间被一道 30 分钟工序占用",
        "load_ok": rep["ok"],
        "windows": s30["common_windows"],
        "need_30": {"fits": s30["fits"], "longest_min": s30["longest_min"],
                    "reason": s30["reason"]},
        "need_15": {"fits": s15["fits"], "earliest": s15["earliest"]},
    }


def main() -> int:
    if not SRC.exists():
        raise SystemExit(f"缺少第 06 步产物：{SRC}")
    d06 = json.loads(SRC.read_text(encoding="utf-8"))

    snap = copy.deepcopy(d06["snapshot_base"])
    snap["availability"] = copy.deepcopy(d06["snapshot_calendar"])
    case_a = d06["case_a_calendar_vs_plain"]
    rows = case_a["calendar"]["rows"]
    status = case_a["calendar"]["status"]

    rep = rl.load_report(snap, rows, status=status)
    if not rep["ok"]:
        raise SystemExit("负荷计算被拒绝：" + rep["reason"])

    m3_s1 = find_block(rep, "machines", "M3", 0)
    m3_s2 = find_block(rep, "machines", "M3", 1)
    slot30 = rl.common_slot(snap, rows, 0, "钻", "M3", "W1", 30)
    slot40 = rl.common_slot(snap, rows, 0, "钻", "M3", "W1", 40)
    bad_kind = rl.common_slot(snap, rows, 0, "铣", "M3", "W1", 30)     # M3 不能铣
    bad_worker = rl.common_slot(snap, rows, 0, "钻", "M3", "W2", 30)   # W2 无钻技能

    # 旧快照（无 availability）：全班口径
    snap_legacy = copy.deepcopy(d06["snapshot_base"])
    plain_rows = case_a["plain"]["rows"]
    rep_legacy = rl.load_report(snap_legacy, plain_rows, status=case_a["plain"]["status"])
    legacy_m3 = find_block(rep_legacy, "machines", "M3", 0)

    # 无解：不计算负荷
    case_e = d06["case_e_unlisted_resource"]
    snap_e = copy.deepcopy(d06["snapshot_base"])
    snap_e["availability"] = {"machines": {"M1": [[0, 480]], "M2": [[0, 960]]},
                              "workers": {"W1": [[0, 960]], "W2": [[0, 960]]}}
    rep_none = rl.load_report(snap_e, [], status=case_e["status"])

    ce = counterexample()

    checks = {
        "load_gate_ok": rep["ok"],
        "m3_first_shift_capacity_180": m3_s1["capacity_min"] == 180,
        "m3_first_shift_used_150": m3_s1["used_min"] == 150,
        "m3_first_shift_free_30": m3_s1["free_min"] == 30,
        "m3_load_rate_83_33": abs((m3_s1["load_rate"] or 0) - 150 / 180) < 1e-3
        and m3_s1["load_pct"].startswith("83.33"),
        "machine_side_total_450": rep["totals"]["machine_used_min"] == 450,
        "worker_side_total_450": rep["totals"]["worker_used_min"] == 450,
        "m3_second_shift_no_capacity": m3_s2["capacity_min"] == 0
        and m3_s2["load_rate"] is None and m3_s2["load_pct"] == rl.NO_CAPACITY,
        "slot_30_fits_1530_1600": slot30["fits"] and slot30["longest_min"] == 30
        and slot30["earliest"]["start"] == 450 and slot30["earliest"]["end"] == 480,
        "slot_40_not_fit": (not slot40["fits"]) and slot40["longest_min"] == 30,
        "eligibility_checked_machine": (not bad_kind["ok"]) and ("合格设备" in bad_kind["reason"]),
        "eligibility_checked_worker": (not bad_worker["ok"]) and ("技能" in bad_worker["reason"]),
        "counterexample_two_15_windows": ce["need_30"]["fits"] is False
        and ce["need_30"]["longest_min"] == 15 and len(ce["windows"]) == 2,
        "counterexample_15_fits": ce["need_15"]["fits"] is True,
        "legacy_snapshot_m3_480": legacy_m3["capacity_min"] == 480,
        "no_solution_skipped": (not rep_none["ok"]) and "无可用排程" in rep_none["reason"],
        "load_sorted_desc": all(
            all((a["load_rate"] is None) >= (b["load_rate"] is None) or
                ((a["load_rate"] or 0) >= (b["load_rate"] or 0))
                for a, b in zip(blocks, blocks[1:]))
            for s in rep["shifts"] for blocks in (s["machines"], s["workers"])),
    }
    ok = all(checks.values())

    payload = {
        "meta": {
            "step": "决赛第 07 步 · 班次负荷与人机共同空档",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "synthetic_data": True,
            "source": "step06_calendar_results.json: snapshot_base + snapshot_calendar, "
                      "case_a_calendar_vs_plain.calendar",
            "notice": "合成数据，仅反映已排工序负荷；未计入企业路线/工时/授权缺失的订单",
            "calendar_axis": "首日 08:00 = 0；半开区间；第 k 班窗口 = [k*span, k*span+day)",
            "python": platform.python_version(),
            "ortools": __import__("ortools").__version__,
        },
        "load": {"ok": rep["ok"], "shifts": rep["shifts"], "totals": rep["totals"],
                 "notes": rep["notes"]},
        "slots": {
            "drill_30min": slot30,
            "drill_40min": slot40,
            "reject_unqualified_machine": bad_kind,
            "reject_unqualified_worker": bad_worker,
        },
        "counterexample_two_gaps": ce,
        "legacy_snapshot_plain": {
            "m3_shift1": legacy_m3,
            "totals": rep_legacy["totals"],
            "note": "旧快照无 availability：可用时间取全班窗口",
        },
        "no_solution": {"status": case_e["status"], "rows": 0,
                        "gate": {"ok": rep_none["ok"], "reason": rep_none["reason"]}},
        "checks": checks,
        "checks_ok": ok,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------------------------------------------------------------- 控制台
    print("== 决赛第 07 步 · 班次负荷与人机共同空档（合成数据） ==")
    print(f"数据：{SRC.name} 的日历案例；{rep['totals']['machine_count']} 台设备 / "
          f"{rep['totals']['worker_count']} 名人员")
    for s in rep["shifts"]:
        print()
        print(f"[{s['label']}]  窗口 {s['window_hhmm'][0]}–{s['window_hhmm'][1]}")
        print(f"  {'设备':<6}{'可用':>6}{'已占':>6}{'空闲':>6}{'负荷率':>9}   空档 / 占用")
        for b in s["machines"]:
            gaps = "、".join(f"{g['start_hhmm']}–{g['end_hhmm']}" for g in b["gaps"]) or "—"
            print(f"  {b['resource']:<6}{b['capacity_min']:>6}{b['used_min']:>6}"
                  f"{b['free_min']:>6}{b['load_pct']:>9}   {gaps} | "
                  + "、".join(f"{o['job']}#{o['seq']}" for o in b["ops"]))
        print(f"  {'人员':<6}{'可用':>6}{'已占':>6}{'空闲':>6}{'负荷率':>9}   空档 / 占用")
        for b in s["workers"]:
            gaps = "、".join(f"{g['start_hhmm']}–{g['end_hhmm']}" for g in b["gaps"]) or "—"
            print(f"  {b['resource']:<6}{b['capacity_min']:>6}{b['used_min']:>6}"
                  f"{b['free_min']:>6}{b['load_pct']:>9}   {gaps} | "
                  + "、".join(f"{o['job']}#{o['seq']}" for o in b["ops"]))
        print(f"  合计：设备端已占 {s['machine_used_min']} 分钟 / 人员端已占 {s['worker_used_min']} 分钟")
    print()
    print(f"M3 首班：可用 {m3_s1['capacity_min']}、已占 {m3_s1['used_min']}、"
          f"空闲 {m3_s1['free_min']}、负荷率 {m3_s1['load_pct']}")
    print(f"M3 次班：可用 {m3_s2['capacity_min']} → {m3_s2['load_pct']}（负荷率 null）")
    print()
    print(f"人机共同空档 M3/W1 钻：{'、'.join(w['start_hhmm'] + '–' + w['end_hhmm'] for w in slot30['common_windows'])}"
          f"（最长 {slot30['longest_min']} 分钟）")
    print(f"  · 30 分钟：{'可放下' if slot30['fits'] else '放不下'}"
          + (f"，最早 {slot30['earliest']['start_hhmm']}–{slot30['earliest']['end_hhmm']}"
             if slot30["fits"] else "")
          + f"（{slot30['reason']}）")
    print(f"  · 40 分钟：{'可放下' if slot40['fits'] else '放不下'}（{slot40['reason']}）")
    print(f"  · 资格拒绝：{bad_kind['reason']}；{bad_worker['reason']}")
    print()
    print(f"合成反例：共同空档两段共 {[w['min'] for w in ce['windows']]} 分钟；"
          f"30 分钟 {'可放下' if ce['need_30']['fits'] else '放不下'}，"
          f"15 分钟 {'可放下' if ce['need_15']['fits'] else '放不下'}")
    print(f"旧快照（无日历）：M3 首班可用 {legacy_m3['capacity_min']} 分钟")
    print(f"无解（{case_e['status']} + 空工序表）：跳过负荷计算 —— {rep_none['reason']}")
    print()
    failed = [k for k, v in checks.items() if not v]
    print(f"硬校验：{'全部通过' if ok else '未通过 -> ' + ', '.join(failed)}")
    print(f"输出：{OUT.relative_to(ROOT)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
