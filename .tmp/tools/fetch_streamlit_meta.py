# -*- coding: utf-8 -*-
"""从华为云镜像取 streamlit 最新 wheel 并打印其 Requires-Dist（临时脚本）。"""
import io
import re
import urllib.request
import zipfile

UA = {"User-Agent": "pip/26.3"}


def get(url, timeout):
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout).read()


BASE = "http://repo.huaweicloud.com/repository/pypi/simple/streamlit/"
html = get(BASE, 30).decode("utf-8", "replace")
links = re.findall(r'href="([^"]+\.whl)', html)
target = None
for href in links:
    if "1.68.0" in href:
        target = href
        break
if target is None:
    target = links[-1]
url = "http://repo.huaweicloud.com/repository/pypi/" + target.replace("../../", "")
print("url:", url)
data = get(url, 120)
print("bytes:", len(data))
z = zipfile.ZipFile(io.BytesIO(data))
meta = next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))
text = z.read(meta).decode("utf-8", "replace")
for line in text.splitlines():
    if line.startswith("Requires-Dist") or line.startswith("Requires-Python"):
        print(line)
