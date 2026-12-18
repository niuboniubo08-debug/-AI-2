# -*- coding: utf-8 -*-
"""只读探针：默认演示库上 10b-1 车间任务页面的首屏状态（不点击、不写入）。"""
import sqlite3
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "02-急单插入实验"))

from streamlit.testing.v1 import AppTest  # noqa: E402

import plan_store as ps  # noqa: E402
import schedule_page as sp  # noqa: E402
import workshop_tasks as ws  # noqa: E402

DB = ps.DB_PATH
print("默认库：", DB, "exists=", DB.exists())
conn = sqlite3.connect(str(DB))
print("版本：", conn.execute("SELECT id,case_code,plan_kind,plan_name,sign_state,prev_version_id FROM plan_versions ORDER BY id").fetchall())
print("表：", [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")])
conn.close()

at = AppTest.from_file(str(HERE / "app.py"), default_timeout=600).run()
if at.exception:
    print("首屏异常：", [e.message for e in at.exception])
r = next(x for x in at.radio if x.key == sp.SCENE_KEY)
r.set_value(ws.SCENE_WORKSHOP).run()
if at.exception:
    print("切场景异常：", [e.message for e in at.exception])
tab = at.tabs[-1]
print("markdown:", [m.value for m in tab.markdown][:4])
print("caption:", [c.value for c in tab.caption][:6])
print("warning:", [w.value for w in tab.warning][:4])
print("error:", [e.value for e in tab.error][:4])
print("info:", [i.value for i in tab.info][:4])
for k in ("workshop_sign_btn", "workshop_start_btn"):
    b = [x for x in at.button if x.key == k]
    print("button", k, "->", [(x.label) for x in b])
sb = [x for x in at.selectbox if x.key == ws.KEY_START_SEL]
print("start selectbox:", [(x.label, list(x.options), x.value) for x in sb])
dfs = [d for d in tab.dataframe if list(d.value.columns) == list(ws.DISPLAY_COLS)]
print("任务表行数：", len(dfs[0].value) if dfs else None)
if dfs:
    d = dfs[0].value
    print(d[["版本号", "工单", "工序号", "设备", "计划人员", "计划开始", "计划结束", "计划状态", "报工状态", "实际开工时间"]].to_string(index=False))
print("done")
