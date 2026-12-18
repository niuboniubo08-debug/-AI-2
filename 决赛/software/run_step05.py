# -*- coding: utf-8 -*-
r"""决赛第 05 步｜工序—资源适配基础：可运行入口（只读）。

用法（项目根目录）
    .\.venv\Scripts\python.exe .\决赛\software\run_step05.py --readiness
    .\.venv\Scripts\python.exe .\决赛\software\run_step05.py --readiness --no-json
    .\.venv\Scripts\python.exe .\决赛\software\run_step05.py --selftest
    .\.venv\Scripts\python.exe .\决赛\software\run_step05.py --readiness --out PATH

--readiness 读取技术工时样表与第 04 步的两份企业资源资料，输出匿名概况：
路线数/工序数/工时填写/机台称呼分布、称呼→设备类别候选（含证据等级与依据）、
人员按部门工种聚合。默认把完整结构写入 `.cache\step05_resource_links.json`；
--no-json 只打印不落盘；--out 指定其它路径。
"""

from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import process_resource as pr          # noqa: E402
import resource_data as rd             # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
DATA = os.path.join(ROOT, "数据")
ROUTES = os.path.join(DATA, "技术工时统计-参考.xlsm")
EQUIP = os.path.join(DATA, "主要设备清单-YM2612.xls")
PEOPLE = os.path.join(DATA, "现有人员技能等级划分.xlsx")
DEFAULT_OUT = os.path.join(ROOT, ".cache", "step05_resource_links.json")


def _p(text=""):
    print(text)


def readiness(out=None):
    for path in (ROUTES, EQUIP, PEOPLE):
        if not os.path.exists(path):
            raise SystemExit("缺少数据文件：%s" % path)

    routes, rmeta = pr.read_routes(ROUTES)
    equip, emeta = rd.read_equipment(EQUIP)
    people, pmeta = rd.read_personnel(PEOPLE)

    claims = pr.resolve_machines(routes, equip)
    pool = pr.personnel_pool(people)
    ov = pr.summary(routes, rmeta, claims, pool)

    _p("=" * 72)
    _p("决赛第 05 步｜工序—资源适配基础（匿名概况，只读）")
    _p("=" * 72)
    _p("数据：技术工时统计-参考.xlsm / 主要设备清单-YM2612.xls / 现有人员技能等级划分.xlsx")
    _p("")
    _p("【路线与工序】")
    for key in ("工作表", "路线块列数", "路线数", "工序块总数（含空机台块）",
                "有效工序数（机台非空）", "空机台块（保留缺失标记）",
                "机台称呼数", "工时双填工序", "工时缺项工序", "工时单位"):
        _p("  %-24s %s" % (key, ov[key]))
    _p("  机台称呼分布：%s" % "、".join("%s %d 道" % (k, v) for k, v in ov["机台称呼分布"].items()))
    _p("")

    _p("【称呼 → 设备类别候选（证据等级 / 依据 / 台数）】")
    for c in claims:
        extra = "；".join(
            "%s：记录 %s 条 / 台数合计 %s%s" % (
                x["category"], x["device_records"], x["qty_total"],
                "" if x["in_equipment_list"] else "（设备清单无此类）")
            for x in c["candidates"]) or "无候选类别"
        _p("  · %-6s %s｜出现 %d 道（%s）" % (c["machine"], c["status"], c["op_count"],
                                          "、".join(c["routes"]) or "—"))
        _p("      依据：%s" % c["basis"])
        _p("      候选：%s" % extra)
    _p("  说明：台数合计来自设备清单记录，不等于当前可用台数；候选不表示设备已获工艺批准或具备精度/尺寸能力。")
    _p("")

    _p("【人员池（只聚合，不指派）】")
    _p("  记录数 %d，部门 %d 个，工种 %d 个" % (pool["记录数"], len(pool["按部门"]), len(pool["按工种"])))
    for trade, grades in pool["按工种"].items():
        _p("  · %-10s %s" % (trade, "、".join("%s %d 人" % kv for kv in grades.items())))
    _p("  %s" % pool["工序适配"])
    _p("")

    _p("【本步未提供 / 未确认】")
    _p("  · 设备可用时段、班次与排班：企业资料未提供")
    _p("  · 工序—工种书面映射与人员授权：未提供，未指派人员")
    _p("  · 工时单位（分钟/小时）与工时口径：样表未标注，未换算")
    _p("  · 一次装夹多台设备、并行/串行语义：样表未说明，未建模")
    _p("")

    payload = pr.to_json(routes, rmeta, claims, pool, ov)
    if out:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        pr.write_json(out, payload)
        _p("完整结构（匿名）已写入：%s" % os.path.relpath(out, ROOT))
    else:
        _p("未落盘（--no-json）")
    return payload


def selftest():
    pr.selftest()
    _p("合成回归通过：显式映射可复现、未登记称呼保留为待确认、候选不含编号、"
       "人员不指派、缺失工时不计 0、公开 JSON 无图号与零件名。")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="决赛第 05 步：工序—资源适配基础（只读）")
    ap.add_argument("--readiness", action="store_true", help="输出匿名概况")
    ap.add_argument("--selftest", action="store_true", help="运行合成回归")
    ap.add_argument("--no-json", action="store_true", help="不写 JSON 文件")
    ap.add_argument("--out", default=DEFAULT_OUT, help="JSON 输出路径")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.readiness:
        ap.print_help()
        return 2
    readiness(out=None if args.no_json else args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
