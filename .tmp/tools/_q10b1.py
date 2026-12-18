# -*- coding: utf-8 -*-
import sqlite3

db = r"D:\精密加工AI智能排产与进度管控系统2\.tmp\tools\out10b1\plans_10b1_main.sqlite3"
c = sqlite3.connect(db)
tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
print("tables:", tables)
print("versions:", c.execute("SELECT id,case_code,plan_kind,plan_name,sign_state,prev_version_id FROM plan_versions ORDER BY id").fetchall())
if "version_signoffs" in tables:
    print("signoffs:", c.execute("SELECT version_id,role,signed_at FROM version_signoffs ORDER BY version_id").fetchall())
if "task_starts" in tables:
    print("starts:", c.execute("SELECT version_id,job,seq,worker,machine,started_at FROM task_starts ORDER BY version_id,job,seq").fetchall())
c.close()
