# -*- coding: utf-8 -*-
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")

from streamlit.testing.v1 import AppTest
import resource_page as rp

at = AppTest.from_file(str(HERE / "app.py"), default_timeout=300)
at.run()
next(b for b in at.button if b.key == "res_load_btn").click().run()
next(b for b in at.button if b.key == "btn_sample").click().run()
print("after sample: exc", [e.value for e in at.exception], "metrics0", [(m.label, m.value) for m in at.tabs[0].metric[:1]])
orig = rp.EQUIP_PATH
rp.EQUIP_PATH = ROOT / "数据" / "不存在的设备清单.xls"
next(b for b in at.button if b.key == "res_load_btn").click().run()
t1 = at.tabs[1]
print("exc", [e.value for e in at.exception])
print("errors", [e.value for e in t1.error])
print("metrics", [(m.label, m.value) for m in t1.metric])
print("ss err:", repr(at.session_state["res_err_equipment"]))
rp.EQUIP_PATH = orig
next(b for b in at.button if b.key == "res_load_btn").click().run()
print("recovered", [(m.label, m.value) for m in at.tabs[1].metric][:2], "errors", [e.value for e in at.tabs[1].error])
