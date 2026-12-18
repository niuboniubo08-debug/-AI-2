# -*- coding: utf-8 -*-
import os, tempfile
base = os.path.join(".tmp", "tmp")
for sub in ("d_test", "d_test2"):
    d = os.path.join(base, sub)
    try:
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "f.txt"), "w", encoding="utf-8") as fh:
            fh.write("ok")
        print("makedirs ok:", d)
    except Exception as e:
        print("makedirs fail:", d, type(e).__name__, e)
try:
    d = tempfile.mkdtemp(dir=base, prefix="chmod_")
    os.chmod(d, 0o755)
    with open(os.path.join(d, "f.txt"), "w", encoding="utf-8") as fh:
        fh.write("ok")
    print("mkdtemp+chmod ok")
except Exception as e:
    print("mkdtemp+chmod fail:", type(e).__name__, e)
