# -*- coding: utf-8 -*-
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")

from streamlit.testing.v1 import AppTest

import resource_data as rd
import resource_page as rp

print("module rp file:", rp.__file__)
at = AppTest.from_file(str(HERE / "app.py"), default_timeout=300)
at.run()
next(b for b in at.button if b.key == "res_load_btn").click().run()
print("loaded expr", [e.value for e in at.tabs[1].error], len(at.tabs[1].metric))
orig = rp.EQUIP_PATH
rp.EQUIP_PATH = ROOT / "数据" / "不存在的设备清单.xls"
print("patched", rp.EQUIP_PATH)
next(b for b in at.button if b.key == "res_load_btn").click().run()
t1 = at.tabs[1]
print("exc", [e.value for e in at.exception])
print("errors", [e.value for e in t1.error])
print("infos", [e.value for e in t1.info])
print("metrics", [(m.label, m.value) for m in t1.metric])
print("rp ss err:", at.session_state["res_err_equipment"] if "res_err_equipment" in at.session_state else "n/a")
rp.EQUIP_PATH = orig
# direct call check
try:
    rd.read_equipment(str(ROOT / "数据" / "不存在的设备清单.xls"))
except Exception as e:
    print("direct raise:", type(e).__name__, e)
