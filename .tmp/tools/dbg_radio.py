# -*- coding: utf-8 -*-
"""调试：切换筛选后 dataframe 实际内容。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))

from streamlit.testing.v1 import AppTest   # noqa: E402

at = AppTest.from_file(str(HERE / "app.py"), default_timeout=180)
at.run()
next(b for b in at.button if b.label == "载入企业样表").click()
at.run()


def ids(a):
    df = a.dataframe[0].value
    if hasattr(df, "data") and not hasattr(df, "columns"):
        df = df.data
    recs = df.to_dict("records") if hasattr(df, "to_dict") else list(df)
    return [int(r["原表行号"]) for r in recs]


for key in ["日期不可比", "同日", "提前", "全部待跟产"]:
    at.radio[0].set_value(key).run()
    print(key, "radio value:", at.radio[0].value, "ids:", ids(at)[:12], "n:", len(ids(at)))
    print("   exceptions:", [e.value for e in at.exception])
