# -*- coding: utf-8 -*-
"""排版冒烟测试：四张图 + 一张宽表 + 标题层级，输出到 .tmp/_smoke.pdf。"""
import io
import sys
from pathlib import Path

ROOT = Path(r"D:\精密加工AI智能排产与进度管控系统2")
sys.path.insert(0, str(ROOT / "05-初赛企业资料修订版"))
import build_pdf as B  # noqa: E402

B.register_fonts()
md = """---
title: 精密加工 AI 智能排产与进度管控系统
subtitle: 面向精密加工车间的排产与进度管控：方案与初赛实验结果
bangti: WJ-2026-04
cover_note: 冒烟测试稿。
---
## 一、测试页

测试段落，含 **粗体**、`代码片段`、状态标记〔已实测〕与〔待企业核对〕，以及一句较长的中文用于观察两端对齐与首行缩进是否正常，长度应在两行以上才能看出行距。

[[FIG:chain]]
*图 1 七步主线：从数据接入到差量留痕*

| 业务问题 | 已有字段 | 能支持的判断 | 仍缺的数据 |
| --- | --- | --- | --- |
| 在制范围 | 生产编号、未完成数量、交付状态、实际交付日期 | 判断某批次是否仍在制、剩余多少件未完成 | 缺少逐工序实际起止时间 |
| 交期风险 | 客户要求交期、已报计划交期 | 判断今天是否会晚 | 缺设备日历与保养计划 |
| 工时估算 | 准备工时、单件加工时间 | 估算剩余加工时长 | 缺 5 张图号以外的工艺路线 |

*表 1 六表核对（测试用）*

[[FIG:gantt_ab]]
*图 2 方案 A 与方案 B 的同轴甘特对照（合成数据）*

[[FIG:device_load]]
*图 3 设备当班负荷对比*

[[FIG:weight_sweep]]
*图 4 权重扫描*

> 提示块测试：这里是一段需要强调的口径说明。

- 列表一级
- 列表一级第二条
  - 列表二级

1. 有序一
2. 有序二
"""
meta, body = B.parse_head(md)
blocks = B.parse_md(body)
PAGES = {}
pages = B.run_once(B.make_story(meta, blocks, {}), io.BytesIO())
B.TOTAL_PAGES = pages
buf = io.BytesIO()
B.run_once(B.make_story(meta, blocks, {}), buf)
out = ROOT / ".tmp" / "_smoke.pdf"
out.write_bytes(buf.getvalue())
print("smoke pages", pages, "->", out, out.stat().st_size // 1024, "KB")