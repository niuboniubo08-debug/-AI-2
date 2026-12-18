# -*- coding: utf-8 -*-
import os, sys, tempfile
print("TEMP env:", os.environ.get("TEMP"))
base = os.path.join(".tmp", "tmp")
print("exists base:", os.path.isdir(base))
for name in ("direct.txt",):
    p = os.path.join(base, name)
    try:
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("ok")
        print("write ok:", p)
    except Exception as e:
        print("write fail:", p, type(e).__name__, e)
try:
    d = tempfile.mkdtemp(dir=base, prefix="probe_")
    print("mkdtemp ok:", d)
    f = os.path.join(d, "f.txt")
    try:
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("ok")
        print("write in mkdtemp ok")
    except Exception as e:
        print("write in mkdtemp fail:", type(e).__name__, e)
except Exception as e:
    print("mkdtemp fail:", type(e).__name__, e)
