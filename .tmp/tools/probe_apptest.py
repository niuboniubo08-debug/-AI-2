# -*- coding: utf-8 -*-
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.stdout.reconfigure(encoding="utf-8")
from streamlit.testing.v1 import AppTest

at = AppTest.from_file(str(ROOT / "决赛" / "software" / "app.py"), default_timeout=180)
at.run()
print([a for a in dir(at) if not a.startswith("_")])
print("exception:", at.exception)
print("radio count", len(at.radio), [(r.label, r.options, r.value) for r in at.radio])
print("button", [(b.label, b.key) for b in at.button])
print("file_uploader", len(at.file_uploader))
print("info", [i.value for i in at.info])
print("caption attr", hasattr(at, "caption"))
