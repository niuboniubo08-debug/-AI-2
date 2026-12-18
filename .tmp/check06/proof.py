# -*- coding: utf-8 -*-
"""校样：把 PDF 输出改到临时目录，不改动交付目录里的成品。"""
import sys
from pathlib import Path

HERE = Path(r'D:\精密加工AI智能排产与进度管控系统2\06-初赛在制交付方案')
sys.path.insert(0, str(HERE))
import build_pdf as b

out = Path(r'D:\精密加工AI智能排产与进度管控系统2\.tmp\render06\proof.pdf')
out.parent.mkdir(parents=True, exist_ok=True)
b.OUT = out
b.main()
print('PROOF:', out)
