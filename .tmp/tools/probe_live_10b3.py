# -*- coding: utf-8 -*-
"""只读检查默认演示库与车间页面（10b-3 新列、暂停明细入口）。"""
import sqlite3
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

import plan_store as ps
import workshop_tasks as ws
from streamlit.testing.v1 import AppTest

p = here_db = ps.DB_PATH
print("db", p, "exists", p.exists(), "size", p.stat().st_size if p.exists() else 0)
if p.exists():
    c = sqlite3.connect(str(p))
    t = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    print("tables", t)
    print("versions", [(r[0], r[1], r[2], r[3]) for r in c.execute(
        "SELECT id, case_code, plan_name, sign_state FROM plan_versions ORDER BY id")])
    for name in ("version_signoffs", "task_starts", "task_completions", "task_pauses"):
        if name in t:
            print(name, "rows", c.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
    c.close()

at = AppTest.from_file(str(HERE / "app.py"), default_timeout=600)
at.run()
scene = next(r for r in at.radio if r.key == "sch_scene")
scene.set_value(ws.SCENE_WORKSHOP).run()
print("scene_options", list(scene.options))
print("exceptions", [e.value for e in at.exception])
tab = at.tabs[-1]
print("df", [(list(d.value.columns), len(d.value)) for d in tab.dataframe])
print("btn", [(b.key, b.label) for b in tab.button])
print("selectboxes", [(s.key, list(s.options)[:3], s.value) for s in tab.selectbox])
print("success", [s.value for s in tab.success])
print("errors", [e.value for e in tab.error])
print("PROBE LIVE 10b-3 OK")
