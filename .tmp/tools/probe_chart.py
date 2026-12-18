# -*- coding: utf-8 -*-
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "决赛" / "software"))
sys.stdout.reconfigure(encoding="utf-8")

from streamlit.testing.v1 import AppTest

at = AppTest.from_file(str(ROOT / "决赛" / "software" / "app.py"), default_timeout=300)
at.run()
next(b for b in at.button if b.key == "res_load_btn").click()
at.run()
tab = at.tabs[1]
print(sorted({type(c).__name__ for c in tab.children}))
for c in tab.children:
    proto = getattr(c, "proto", None)
    if proto is not None:
        print(type(c).__name__, getattr(proto, "type", None))
