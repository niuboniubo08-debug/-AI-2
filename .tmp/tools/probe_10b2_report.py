# -*- coding: utf-8 -*-
import sqlite3
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
db = ROOT / ".tmp" / "tools" / "out10b2" / "plans_10b2_ui.sqlite3"
c = sqlite3.connect(str(db))
print("tables", sorted(r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'") if r[0] != "sqlite_sequence"))
print("signoff", c.execute("SELECT version_id, role, signed_at FROM version_signoffs").fetchall())
print("start", c.execute("SELECT version_id, job, seq, worker, machine, started_at FROM task_starts ORDER BY job, seq").fetchall())
print("done", c.execute("SELECT version_id, job, seq, worker, machine, completed_at, total, qualified, unqualified FROM task_completions").fetchall())
print("versions", c.execute("SELECT id, plan_name, sign_state FROM plan_versions").fetchall())
c.close()

# 默认演示库只读核验：不写真库
live = ROOT / "决赛" / "software" / "data" / "plans.sqlite3"
c = sqlite3.connect(str(live))
print("live tables", sorted(r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'") if r[0] != "sqlite_sequence"))
print("live versions", c.execute("SELECT id, plan_name, sign_state FROM plan_versions ORDER BY id").fetchall())
c.close()
