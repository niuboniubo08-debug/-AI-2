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
orig = rp.EQUIP_PATH
rp.EQUIP_PATH = ROOT / "数据" / "不存在的设备清单.xls"
next(b for b in at.button if b.key == "res_load_btn").click().run()
t1 = at.tabs[1]
ss = at.session_state
print("tabs", len(at.tabs), "t1 children", [(type(c).__name__, getattr(c, "label", "")) for c in t1.children][:40])
print("exc", [e.value for e in at.exception])
print("errors", [e.value for e in at.error])
print("t1 errors", [e.value for e in t1.error])
print("t1 info", [e.value for e in t1.info])
print("t1 caption", [e.value for e in t1.caption])
print("t1 md", [m.value[:30] for m in t1.markdown][:10])
print("eq_rows", None if ss["res_equipment"] is None else len(ss["res_equipment"]),
      "pe_rows", None if ss["res_people"] is None else len(ss["res_people"]),
      "loaded", ss["res_loaded"], "err_eq", repr(ss["res_err_equipment"])[:20])
rp.EQUIP_PATH = orig
