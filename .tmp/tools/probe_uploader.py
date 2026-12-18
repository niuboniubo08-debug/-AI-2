import sys, pathlib
ROOT = pathlib.Path.cwd()
sys.path.insert(0, str(ROOT / "决赛" / "software"))
from streamlit.testing.v1 import AppTest
at = AppTest.from_file(str(ROOT / "决赛" / "software" / "app.py"), default_timeout=300)
at.run()
r = next(r for r in at.radio if r.label == "数据来源")
r.set_value("上传在制表").run()
fu = at.file_uploader[0]
print("allowed:", repr(getattr(fu, "allowed_type", "MISSING")))
print("type attr:", repr(getattr(fu, "type", "MISSING")))
print("attrs:", [a for a in dir(fu) if not a.startswith("_")])
