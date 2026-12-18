# -*- coding: utf-8 -*-
"""用二进制读取子进程输出，判断实际编码并展示可读文本（不改任何文件）。"""
import subprocess
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CLI = os.path.join(HERE, "..", "决赛", "software", "instock_classify.py")
SAMPLE = os.path.join(HERE, "..", "决赛", "software", "samples", "instock_synthetic.xlsx")

for label, env_enc in (("GBK", "gbk"), ("UTF-8", "utf-8")):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = env_enc
    proc = subprocess.run([sys.executable, CLI, "--file", SAMPLE, "--raw"],
                          capture_output=True, env=env)
    raw = proc.stdout
    ok = []
    for enc in ("gbk", "utf-8"):
        try:
            raw.decode(enc)
            ok.append(enc)
        except UnicodeDecodeError:
            pass
    print("[%s] 退出码=%d 字节=%d 可无损解码=%s" % (label, proc.returncode, len(raw), ok))
    text = raw.decode("gbk" if "gbk" in ok else "utf-8")
    print("   前 2 行：" + " / ".join(text.splitlines()[:2]))
    print("   含替换字符：%s" % ("是" if "\ufffd" in text else "否"))
