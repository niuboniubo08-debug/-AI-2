# -*- coding: utf-8 -*-
from pathlib import Path
from streamlit.testing.v1 import AppTest

here = Path(r"D:\精密加工AI智能排产与进度管控系统2\.tmp\tools")
at = AppTest.from_file(str(here / "_probe_ui_script.py"), default_timeout=120).run()
print("exc", at.exception)
tab = at.tabs[-1]
print("tab type", type(tab), [a for a in dir(tab) if a in ("metric", "dataframe")])
print("metrics", [(m.label, m.value) for m in tab.metric])
d = tab.dataframe[0]
print("df value", d.value)
print("proto type", type(d.proto))
print("proto fields", [f.name for f in d.proto.DESCRIPTOR.fields])
cols = getattr(d.proto, "columns", None)
print("columns repr", repr(cols)[:800])
print("ProgressColumn in columns:", "ProgressColumn" in str(cols))
print("DONE")
