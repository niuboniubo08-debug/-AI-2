# -*- coding: utf-8 -*-
import sys
from pathlib import Path
ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))
import decision_panel as dp
import plan_store as ps
import workshop_tasks as ws
from streamlit.testing.v1 import AppTest  # noqa: F401

for name, case, kind in [("A-worker", dp.CASE_A, "worker"), ("B-device", dp.CASE_B, "device")]:
    out = dp.run_compare(case)
    row = next(r for r in out["rows"] if r["kind"] == kind and r["usable"])
    p = row["plan"]
    df, probs = ws.build_tasks(p, 1)
    print(name, row["label"], row.get("changed_ops"), "probs", probs)
    print(df[["工单", "工序号", "工种", "设备", "计划人员", "计划状态", "冻结"]].to_string())
    print("candidates:", len(ws.eligible_candidates(ws.attach_report_state(df, {}))))
