# -*- coding: utf-8 -*-
"""默认演示库（决赛\software\data\plans.sqlite3）冒烟：进入车间任务并切到“进度监控”。"""
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

import streamlit as st
from streamlit.testing.v1 import AppTest

import workshop_tasks as ws
import workshop_monitor as wm
import plan_store as ps

print("DB:", ps.DB_PATH, "exists=", ps.DB_PATH.exists())

at = AppTest.from_file(str(HERE / "app.py"), default_timeout=600).run()
print("exceptions:", [str(e.value) for e in at.exception])

def radio(key):
    return next(r for r in at.radio if r.key == key)

def tab():
    return at.tabs[-1]

radio("sch_scene").set_value(ws.SCENE_WORKSHOP).run()
print("exceptions2:", [str(e.value) for e in at.exception])
print("markdown:", [str(m.value)[:80] for m in tab().markdown][:6])

radio(wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
print("exceptions3:", [str(e.value) for e in at.exception])
print("metrics:", [(m.label, str(m.value)) for m in tab().metric])
print("captions:", [str(c.value)[:120] for c in tab().caption][:8])
print("errors:", [str(e.value)[:120] for e in tab().error][:5])
print("infos:", [str(i.value)[:120] for i in tab().info][:5])
print("tables:", [(type(d).__name__, list(d.value.columns)) for d in tab().dataframe])
print("OK")
