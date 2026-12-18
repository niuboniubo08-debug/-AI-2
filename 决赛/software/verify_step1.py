r"""第 1 步结果的独立校验器（只读 JSON，不 import sched_core / experiment）

用途：把「结果可信」这件事从求解器自己嘴里拿出来。本文件只用标准库，
从 step1_results.json 里的工序行重新推一遍：班次、前后序、设备与人员互斥、
合格性、冻结、时长、加权延期、变动数、扰动例占用与完工时刻。

运行：.\.venv\Scripts\python.exe .\决赛\software\verify_step1.py
退出码：0 = 全部通过；1 = 存在不通过项（逐条打印）
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULT = HERE / "step1_results.json"

passed: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    passed.append((name, bool(ok), detail))


def key(r: dict) -> tuple[str, int]:
    return (r["job"], int(r["seq"]))


def weighted_tardiness(snapshot: dict, rows: list[dict]) -> int:
    """从工序行复算总加权延期（只依赖 due / weight / 完工时刻）。"""
    last: dict[str, int] = {}
    for r in rows:
        j = r["job"]
        last[j] = max(last.get(j, -1), int(r["end"]))
    total = 0
    for job, od in snapshot["orders"].items():
        if job in last:
            total += int(od["weight"]) * max(0, last[job] - int(od["due"]))
    return total


def overlaps(a: dict, b: dict) -> bool:
    return int(a["start"]) < int(b["end"]) and int(b["start"]) < int(a["end"])


def main() -> int:
    data = json.loads(RESULT.read_text(encoding="utf-8"))
    snap = data["snapshot"]
    orders = snap["orders"]
    machines = snap["machines"]
    workers = snap["workers"]
    shift = snap["shift"]
    day, span, days = int(shift["day"]), int(shift["span"]), int(shift["days"])
    event_at = int(snap["event_at"])
    horizon = days * span

    # 1. 合成数据标记与口径自洽
    meta = data["meta"]
    check("合成数据标记", meta.get("synthetic_data") is True, f"data_source={meta.get('data_source', '')[:24]}…")
    check("班次口径", (day, span, days, event_at) == (480, 1440, 4, 120),
          f"day={day} span={span} days={days} event_at={event_at}")

    # 2. C 的工序全集
    c = data["candidate_c"]
    rows = c["rows"]
    expect_keys = {(job, int(o["seq"])) for job, od in orders.items() for o in od["ops"]}
    check("C 工序数 7", len(rows) == 7, f"实际 {len(rows)}")
    check("C 工序集合与路线一致", {key(r) for r in rows} == expect_keys,
          f"缺 {sorted(expect_keys - {key(r) for r in rows})} 多 {sorted({key(r) for r in rows} - expect_keys)}")
    check("无重复工序行", len({key(r) for r in rows}) == len(rows))
    check("求解状态为 OPTIMAL", c["status"] == "OPTIMAL", c["status"])

    # 3. 时长 / 班次窗口 / 事件时刻
    bad_dur = [(r["job"], r["seq"]) for r in rows if int(r["end"]) - int(r["start"]) != int(r["min"])]
    check("每行 end-start == 路线时长", not bad_dur, str(bad_dur))

    def in_one_window(r: dict) -> bool:
        for k in range(-1, days + 1):
            lo, hi = k * span, k * span + day
            if lo <= int(r["start"]) and int(r["end"]) <= hi:
                return True
        return False

    bad_shift = [(r["job"], r["seq"]) for r in rows if not in_one_window(r)]
    check("每行整段落在同一班次窗口", not bad_shift, str(bad_shift))
    bad_horizon = [(r["job"], r["seq"]) for r in rows if int(r["end"]) > horizon]
    check("不超出四天窗口", not bad_horizon, str(bad_horizon))

    # 4. 冻结：只允许原计划中事件时刻前已开工的两道，且逐字段等于原计划
    frozen = [r for r in rows if r.get("frozen")]
    base_rows = data["baseline"]["rows"]
    base = {key(r): r for r in base_rows}
    check("冻结行恰为 2 道", {key(r) for r in frozen} == {("J1", 10), ("J1", 20)},
          str(sorted({key(r) for r in frozen})))
    same_as_base = all(
        (int(r["start"]), int(r["end"]), r["machine"], r["worker"])
        == (int(base[key(r)]["start"]), int(base[key(r)]["end"]),
            base[key(r)]["machine"], base[key(r)]["worker"])
        for r in frozen if key(r) in base)
    check("冻结行人员/设备/起止等于原计划", same_as_base)
    check("冻结行确实已开工(start < event_at)", all(int(r["start"]) < event_at for r in frozen))
    late = [(r["job"], r["seq"]) for r in rows
            if not r.get("frozen") and int(r["start"]) < event_at]
    check("非冻结工序不早于事件时刻", not late, str(late))

    # 5. 前后序
    by_job: dict[str, list[dict]] = {}
    for r in rows:
        by_job.setdefault(r["job"], []).append(r)
    bad_prec = []
    for job, rs in by_job.items():
        rs.sort(key=lambda x: int(x["seq"]))
        for a, b in zip(rs, rs[1:]):
            if int(a["end"]) > int(b["start"]):
                bad_prec.append(f"{job}#{a['seq']}>{b['seq']}")
    check("同工单前后序成立", not bad_prec, str(bad_prec))
    for job, rs in by_job.items():
        # 冻结行按定义在原计划时刻已开工，不适用「不早于事件时刻」；只看非冻结行。
        free = [r for r in rs if not r.get("frozen")]
        if not free:
            continue
        first = min(int(r["start"]) for r in free)
        release = max(int(orders[job]["arrive"]), int(orders[job]["ready"]), event_at)
        check(f"{job} 非冻结首道不早于齐套/事件时刻", first >= release,
              f"start={first} release={release}")

    # 6. 资源互斥（设备、人员分别两两不重叠）
    for kind, ms in machines.items():
        for m in ms:
            rs = sorted([r for r in rows if r["machine"] == m], key=lambda x: int(x["start"]))
            bad = [(a["job"], b["job"]) for a, b in zip(rs, rs[1:]) if overlaps(a, b)]
            check(f"设备 {m} 无重叠", not bad, str(bad))
    for p, kinds in workers.items():
        rs = sorted([r for r in rows if r["worker"] == p], key=lambda x: int(x["start"]))
        bad = [(a["job"], b["job"]) for a, b in zip(rs, rs[1:]) if overlaps(a, b)]
        check(f"人员 {p} 无重叠", not bad, str(bad))

    # 7. 合格性：设备属于该工序类型，人员具备该工序资质
    bad_elig = []
    for r in rows:
        if r["machine"] not in machines.get(r["kind"], []):
            bad_elig.append(f"{r['job']}#{r['seq']} 设备 {r['machine']} 不加工 {r['kind']}")
        if r["kind"] not in workers.get(r["worker"], []):
            bad_elig.append(f"{r['job']}#{r['seq']} 人员 {r['worker']} 无 {r['kind']} 资质")
    check("设备与人员均合格", not bad_elig, str(bad_elig))

    # 8. 指标复算
    wt = weighted_tardiness(snap, rows)
    makespan = max(int(r["end"]) for r in rows)
    check("C 加权延期复算 == 300", wt == 300, f"复算 {wt} / 报告 {c['weighted_tardiness']}")
    check("C 加权延期：报告值 == 行复算值 == metrics", 
          c["weighted_tardiness"] == c["weighted_tardiness_from_rows"] == c["metrics"]["weighted_tardiness"] == wt,
          f"{c['weighted_tardiness']}/{c['weighted_tardiness_from_rows']}/{c['metrics']['weighted_tardiness']}/{wt}")
    check("C 全部完工复算一致", makespan == c["makespan"] == c["metrics"]["makespan"], 
          f"复算 {makespan} / 报告 {c['makespan']}")

    # 9. A / B 用同一函数复算
    a, b = data["strategy_a"], data["strategy_b"]
    a_wt = weighted_tardiness(snap, a["rows"])
    b_wt = weighted_tardiness(snap, b["rows"])
    a_end = max(int(r["end"]) for r in a["rows"] if r["job"] == "U")
    b_end = max(int(r["end"]) for r in b["rows"] if r["job"] == "U")
    check("A 急单完工 12:35 / 加权 480", (a_end, a_wt) == (275, 480), f"end={a_end} wt={a_wt}")
    check("B 急单完工 11:35 / 加权 300", (b_end, b_wt) == (215, 300), f"end={b_end} wt={b_wt}")
    check("A/B 报告值与行复算一致",
          a["metrics"]["weighted_tardiness"] == a_wt and b["metrics"]["weighted_tardiness"] == b_wt)

    # 10. 变动明细：与基线逐行比对
    changed = sorted(k for k, r in ((key(r), r) for r in rows)
                     if k in base and (int(base[k]["start"]) != int(r["start"])
                                       or base[k]["machine"] != r["machine"]
                                       or base[k]["worker"] != r["worker"]))
    added = sorted(k for k in (key(r) for r in rows) if k not in base)
    check("原工序变动数 = 2 且为 J2#10/J2#20", changed == [("J2", 10), ("J2", 20)], str(changed))
    check("新增工序 = U#10/U#20", added == [("U", 10), ("U", 20)], str(added))
    check("报告 n_changed 与逐行比对一致", c["n_changed"] == len(changed), f"{c['n_changed']} vs {len(changed)}")

    # 11. 扰动例：只改 U 末道车削 25→35
    p = data["perturbation"]
    p_rows = p["rows"]
    turn = [r for r in p_rows if r["job"] == "U" and int(r["seq"]) == 20]
    check("扰动例 U#20 时长为 35", bool(turn) and int(turn[0]["min"]) == 35 and
          int(turn[0]["end"]) - int(turn[0]["start"]) == 35,
          str(turn[0] if turn else "缺行"))
    u_end_p = max(int(r["end"]) for r in p_rows if r["job"] == "U")
    check("扰动例 U 完工不早于 11:45(225)", u_end_p >= 225, f"u_end={u_end_p}")
    check("扰动例 U 完工与报告一致", u_end_p == int(p["u_end"]), f"{u_end_p} vs {p['u_end']}")
    check("扰动例快照校验零问题", not p["validation"]["snapshot_validate"],
          str(p["validation"]["snapshot_validate"]))
    exp_problems = p["validation"]["experiment_validate"]
    check("扰动例初赛校验器只报时长不符（预期行为）",
          bool(exp_problems) and all("≠ 路线" in s for s in exp_problems), str(exp_problems))
    check("扰动例工序数仍为 7", len(p_rows) == 7, f"实际 {len(p_rows)}")
    check("扰动例状态 OPTIMAL", p["status"] == "OPTIMAL", p["status"])

    # 12. 校验结果与最优性表述
    v = c["validation"]
    check("C 初赛校验零问题", not v.get("experiment_validate"), str(v.get("experiment_validate")))
    check("C 快照校验零问题", not v.get("snapshot_validate"), str(v.get("snapshot_validate")))
    check("最优性表述标注为已证明", (c["status"] == "OPTIMAL") == bool(c["optimal_proven"]),
          c["optimality_statement"][:40] + "…")

    # 输出
    width = max(len(n) for n, _, _ in passed)
    fails = 0
    for name, ok, detail in passed:
        if not ok:
            fails += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name.ljust(width)}" + (f"   {detail}" if detail else ""))
    print(f"\n独立校验：{len(passed) - fails}/{len(passed)} 项通过"
          + ("" if fails == 0 else f"，{fails} 项不通过"))
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())