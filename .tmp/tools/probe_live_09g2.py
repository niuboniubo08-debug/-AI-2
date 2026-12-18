# -*- coding: utf-8 -*-
"""默认演示库（决赛/software/data/plans.sqlite3）在全新 AppTest 会话中的核对。"""
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
sys.path.insert(0, str(ROOT / "决赛" / "software"))
import plan_history as hp
import plan_store as ps
from streamlit.testing.v1 import AppTest

print("DB:", ps.DB_PATH, ps.DB_PATH.exists())
print("summaries:", [(s["version"], s["case_code"], s["plan_name"]) for s in ps.list_summaries()])

at = AppTest.from_file(str(ROOT / "决赛" / "software" / "app.py"), default_timeout=600)
at.run()
assert not at.exception, [e.value for e in at.exception]
r = next(x for x in at.radio if x.key == "sch_scene")
assert r.value == "备用设备调配"
assert r.options[-1] == "已发布计划"
r.set_value("已发布计划")
at.run()
assert not at.exception, [e.value for e in at.exception]
print("current:", at.session_state[hp.SS_CUR_ID], at.session_state[hp.SS_CUR_META]["version"])
tab = at.tabs[-1]
for d in tab.dataframe:
    print("df cols:", list(d.value.columns), "rows:", len(d.value))
txt = "\n".join(e.value for e in tab.caption if isinstance(e.value, str)) + "\n" + "\n".join(e.value for e in tab.markdown if isinstance(e.value, str))
assert "版本 V000003" in txt and "原计划" in txt
print("live default-db AppTest OK")
