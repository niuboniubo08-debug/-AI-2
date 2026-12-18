# -*- coding: utf-8 -*-
"""决赛第 04 步入口：设备与人员资源整理的匿名就绪概况与合成回归。

运行（项目根目录）：
  .\\.venv\\Scripts\\python.exe .\\决赛\\software\\run_step04.py --readiness
  .\\.venv\\Scripts\\python.exe .\\决赛\\software\\run_step04.py --selftest
  .\\.venv\\Scripts\\python.exe .\\决赛\\software\\run_step04.py --readiness --json .tmp\\res04.json

--readiness 读两份企业文件但只打印计数与分布；设备编号、人员姓名不进终端也不进 JSON。
--selftest 只用合成数据。两者都不含界面、排程与产能结论。
"""

from __future__ import annotations

import argparse
import os
import sys

from resource_data import (NOT_PROVIDED, overview, read_equipment, read_personnel,
                           selftest, write_public_json)

DATA = "数据"
EQUIP = os.path.join(DATA, "主要设备清单-YM2612.xls")
PEOPLE = os.path.join(DATA, "现有人员技能等级划分.xlsx")
DEFAULT_JSON = os.path.join("决赛", "software", "step04_resources.json")


def print_overview(ov):
    print("=" * 70)
    print("设备与人员资源整理 · 匿名就绪概况")
    print("=" * 70)
    print("说明：终端与结果文件不含人员姓名、设备编号；等级只作技能信息，不作授权推断。")
    print()
    for section, body in ov.items():
        if isinstance(body, list):
            print("%s：" % section)
            for line in body:
                print("  - %s" % line)
            print()
            continue
        print("【%s】" % section)
        for k, v in body.items():
            if isinstance(v, dict):
                print("  %-16s %s" % (k, "；".join("%s %s" % (a, b) for a, b in v.items()) or "（无）"))
            else:
                print("  %-16s %s" % (k, v))
        print()


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass

    ap = argparse.ArgumentParser(description="设备/人员资源整理：匿名概况与合成回归（只读）")
    ap.add_argument("--readiness", action="store_true", help="读两份企业文件并输出匿名汇总")
    ap.add_argument("--selftest", action="store_true", help="只跑合成样例回归")
    ap.add_argument("--json", nargs="?", const=DEFAULT_JSON, default=None,
                    help="把匿名资源对象写入 JSON，默认 决赛/software/step04_resources.json")
    ap.add_argument("--no-json", action="store_true", help="不写 JSON")
    args = ap.parse_args(argv)

    if args.selftest and not args.readiness:
        equip, people, ov = selftest()
        print("合成回归通过：设备 %d 条、人员 %d 条（数据虚构，不含企业信息）" % (len(equip), len(people)))
        print_overview(ov)
        return 0

    if args.selftest:
        selftest()
        print("合成回归通过（虚构数据）")
        print()

    try:
        equip, emeta = read_equipment(EQUIP)
        people, pmeta = read_personnel(PEOPLE)
    except Exception as exc:
        sys.stderr.write("错误：读取企业资料失败（%s）：%s\n" % (type(exc).__name__, exc))
        return 2

    ov = overview(equip, emeta, people, pmeta)
    print_overview(ov)

    # 内存里带编号/姓名，只在本地校验，不进入任何输出
    assert all(e.code for e in equip), "设备编号应已读入内存对象"
    assert all(p.name for p in people), "姓名应已读入内存对象"
    print("内存校验：设备编号与姓名已读入对象，但未出现在以上输出中。")

    if not args.no_json:
        target = args.json or DEFAULT_JSON
        d = os.path.dirname(target)
        if d:
            os.makedirs(d, exist_ok=True)
        text = write_public_json(target, equip, people, ov)
        banned = [e.code for e in equip if e.code] + [p.name for p in people if p.name]
        hit = [b for b in banned if b and b in text]
        if hit:
            sys.stderr.write("错误：导出文件包含敏感字段，已中止（%d 处）。\n" % len(hit))
            return 3
        print("\n匿名资源对象已写入：%s（已校验无编号/姓名）" % target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
