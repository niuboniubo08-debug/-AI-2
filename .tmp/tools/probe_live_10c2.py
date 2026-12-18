# -*- coding: utf-8 -*-
"""默认演示库冒烟（10c-2）：进入 车间任务 → 进度监控，查看“工时偏差分析”表。"""
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

from streamlit.testing.v1 import AppTest

import workshop_tasks as ws
import workshop_monitor as wm
import plan_store as ps

print("DB:", ps.DB_PATH, "exists=", ps.DB_PATH.exists())
at = AppTest.from_file(str(HERE / "app.py"), default_timeout=600).run()


def radio(key):
    return next(r for r in at.radio if r.key == key)


def tab():
    return at.tabs[-1]


radio("sch_scene").set_value(ws.SCENE_WORKSHOP).run()
radio(wm.VIEW_KEY).set_value(wm.VIEW_MONITOR).run()
print("exceptions:", [str(e.value) for e in at.exception])
print("metrics:", [(m.label, str(m.value)) for m in tab().metric])
for d in tab().dataframe:
    cols = list(d.value.columns)
    if cols == list(wm.WORKTIME_COLS):
        print("WORKTIME ROWS:")
        for rec in d.value.to_dict("records"):
            print("  ", rec)
        break
else:
    print("NO WORKTIME TABLE; cols =", [list(d.value.columns) for d in tab().dataframe])

print("captions(tail):")
for c in tab().caption[-3:]:
    print("  ", str(c.value)[:160])
print("OK")
