# -*- coding: utf-8 -*-
"""为默认演示库生成三版已发布计划（合成案例，匿名），供本机 8507 服务查看。"""
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
sys.path.insert(0, str(ROOT / "决赛" / "software"))

import decision_panel as dp
import plan_store as ps

db = ps.DB_PATH
print("DB:", db, "exists:", db.exists())
if db.exists():
    existing = ps.list_summaries(db)
    print("existing versions:", [s["version"] for s in existing])
    if existing:
        print("skip seeding")
        sys.exit(0)

outA = dp.run_compare(dp.CASE_A)
row_w = next(r for r in outA["rows"] if r["kind"] == "worker" and r["usable"])
ps.publish_version(case_code="A", case_label=dp.CASE_A, run_id="demo-a1",
                   row=row_w, base=outA["base"], reason="A 工况：借入人员示例（合成案例）",
                   db_path=db)
outB = dp.run_compare(dp.CASE_B)
row_d = next(r for r in outB["rows"] if r["kind"] == "device" and r["usable"])
ps.publish_version(case_code="B", case_label=dp.CASE_B, run_id="demo-b1",
                   row=row_d, base=outB["base"], reason="B 工况：借入设备示例（合成案例）",
                   db_path=db)
outA2 = dp.run_compare(dp.CASE_A)
base_r = dp.base_row(outA2["base"])
ps.publish_version(case_code="A", case_label=dp.CASE_A, run_id="demo-a2",
                   row=base_r, base=outA2["base"], reason="A 工况：重新对比后发布原计划（合成案例）",
                   db_path=db)
for s in ps.list_summaries(db):
    print(s["version"], s["case_code"], s["plan_name"], s["prev_version"])
