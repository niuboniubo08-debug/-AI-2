"""不经 pip 直接装纯 wheel：从镜像索引取对应 wheel，解压进 .venv/site-packages。

用途：本机 pip 在该沙箱内会卡在临时目录清理上，故改为手工取包。
只处理 wheel（zip），不编译源码包。
"""
from __future__ import annotations

import io
import json
import re
import sys
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urljoin

SP = Path(sys.prefix) / "Lib" / "site-packages"
PROXY = {"http": "http://127.0.0.1:7897", "https": "http://127.0.0.1:7897"}
MIRROR = "https://mirrors.aliyun.com/pypi/simple/{name}/"
TAGS = ["cp312-cp312-win_amd64", "py3-none-any", "py2.py3-none-any"]


def opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler(PROXY))


def norm(name: str) -> str:
    return name.lower().replace("-", "_")


def candidates(name: str) -> list[str]:
    op = opener()
    page = MIRROR.format(name=name)
    html = op.open(page, timeout=30).read().decode("utf-8", "ignore")
    urls = [urljoin(page, h) for h in re.findall(r'href="([^"]+)#sha256', html)]
    wheels = [u for u in urls if u.endswith(".whl")]
    picked = []
    for tag in TAGS:
        for u in wheels:
            fn = u.rsplit("/", 1)[-1].lower()
            if tag in fn and fn.startswith(norm(name)):
                picked.append(u)
        if picked:
            break
    if not picked:  # 退一步：任何 wheel
        picked = wheels
    # 取同 tag 下版本最高者
    picked.sort(key=lambda u: [int(x) for x in re.findall(r"\d+", u.rsplit("/", 1)[-1])[:4]], reverse=True)
    return picked


def install(name: str) -> str | None:
    for url in candidates(name)[:3]:
        fn = url.rsplit("/", 1)[-1]
        try:
            data = opener().open(url, timeout=120).read()
        except Exception as exc:  # 网络问题换下一个候选
            print(f"  下载失败 {fn}: {type(exc).__name__}")
            continue
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            zf.extractall(SP)
        print(f"  已解压 {fn} ({len(data)//1024} KB)")
        return fn
    return None


def main(names: list[str]) -> int:
    meta = SP.parent  # .venv/Lib
    for name in names:
        print(f"[{name}]")
        got = install(name)
        if not got:
            print(f"  未取得 {name} 的 wheel")
            return 1
    # 记录（pip freeze 的替代）
    dists = sorted(p.name for p in SP.glob("*.dist-info"))
    (meta / "MANUAL_WHEELS.txt").write_text(
        "手工解压安装的包（pip 在本沙箱卡在临时目录清理）：\n" + "\n".join(dists) + "\n",
        encoding="utf-8")
    print("发行包元数据条目:", len(dists))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["pypdf", "openpyxl", "et-xmlfile", "xlrd", "reportlab"]))