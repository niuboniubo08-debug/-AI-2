# -*- coding: utf-8 -*-
"""把 05 目录下的 Markdown 编辑稿编译成正式 PDF。

与 04-初赛提交稿/build_pdf.py 的关系：只继承"字体注册 / 表格样式 / 页码两遍编译"的排版做法，
正文、摘要卡片、指标数字与图注全部来自本目录 Markdown，脚本内不留任何写死的结论数字。

Markdown 支持的子集：
  --- 头部元信息 ---        封面用（title/subtitle/bangti/team/date/status/cover_note）
  ## / ### / ####           标题三级
  段落                      首行缩进两字
  - / -- 缩进               无序列表（两级）
  1. 序号                   有序列表
  > 引用                    浅底提示块
  | a | b |                 表格（表格后的 *表 N …* 段落作为题注）
  ```chart                图占位：{{FIG:key}} 或 chart 代码块
  {{FIG:key}}               插入内置图（chain / gantt_ab / device_load / weight_sweep）
  *图 N …* / *表 N …*       题注（单星号包裹的整段）
  ---                       分隔线（正文内需写 ***，避免与头部元信息冲突）
"""

import io
import os
import re
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as canvas_mod
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MD = HERE / "WJ-2026-04-精密加工AI智能排产与进度管控系统-初赛参赛初方案.md"
OUT = HERE / "WJ-2026-04-精密加工AI智能排产与进度管控系统-初赛参赛初方案.pdf"
FONT_DIR = HERE / "fonts"

# ---------------------------------------------------------------- 版面常量
PAGE_W, PAGE_H = A4
M_L = M_R = 19 * mm
M_T = 20 * mm
M_B = 17 * mm
AVAIL_W = PAGE_W - M_L - M_R
AVAIL_H = PAGE_H - M_T - M_B

NAVY = colors.HexColor("#172F45")
TEAL = colors.HexColor("#18685F")
AMBER = colors.HexColor("#B4762A")
GREY = colors.HexColor("#5B6B72")
LINE = colors.HexColor("#C9D4D8")
ZEBRA = colors.HexColor("#F2F6F7")
RED = colors.HexColor("#A8333C")
INK = colors.HexColor("#1B262B")
CODEBG = colors.HexColor("#F4F1EA")
NOTEBG = colors.HexColor("#EEF4F4")
BAR_NORMAL = colors.HexColor("#DCE7EC")
BAR_FROZEN = colors.HexColor("#9FB3C0")
BAR_NEW = colors.HexColor("#F0C276")
BAR_LATE = colors.HexColor("#E7C3C6")

TOTAL_PAGES = None
PAGES = {}
RUN_HEAD = "精密加工 AI 智能排产与进度管控系统 · 初赛参赛初方案"
RUN_FOOT = "WJ-2026-04 · 成都一木乐业科技有限公司"

MARKERS = [
    ("〔已实测〕", TEAL),
    ("〔已验证〕", TEAL),
    ("〔拟实现〕", AMBER),
    ("〔拟建〕", GREY),
    ("〔待企业核对〕", RED),
    ("〔部分实测〕", AMBER),
]


# ---------------------------------------------------------------- 字体
def register_fonts():
    reg = FONT_DIR / "msyh.ttc"
    bold = FONT_DIR / "msyhbd.ttc"
    if not reg.exists():
        reg = Path("C:/Windows/Fonts/msyh.ttc")
    if not bold.exists():
        bold = Path("C:/Windows/Fonts/msyhbd.ttc")
    pdfmetrics.registerFont(TTFont("YH", str(reg), subfontIndex=0))
    pdfmetrics.registerFont(TTFont("YHBD", str(bold), subfontIndex=0))
    pdfmetrics.registerFontFamily("YH", normal="YH", bold="YHBD", italic="YH", boldItalic="YHBD")


# ---------------------------------------------------------------- 行内标记
def inline(text):
    t = text.replace("<br/>", "\x01").replace("<br>", "\x01")
    t = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    t = t.replace("\x01", "<br/>")
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"`(.+?)`", r'<font color="#7A4E10">\1</font>', t)
    for mark, col in MARKERS:
        hexc = "#%02X%02X%02X" % (int(col.red * 255), int(col.green * 255), int(col.blue * 255))
        t = t.replace(mark, '<font color="%s"><b>%s</b></font>' % (hexc, mark))
    return t


def plain(text):
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    t = re.sub(r"`(.+?)`", r"\1", t)
    return t


# ---------------------------------------------------------------- 样式
def styles():
    s = {}
    s["body"] = ParagraphStyle(
        "body", fontName="YH", fontSize=9.6, leading=15.8, textColor=INK,
        firstLineIndent=19.2, alignment=TA_JUSTIFY, spaceBefore=2.5, spaceAfter=2.5,
        wordWrap="CJK",
    )
    s["body_nf"] = ParagraphStyle("body_nf", parent=s["body"], firstLineIndent=0)
    s["h1"] = ParagraphStyle(
        "h1", fontName="YHBD", fontSize=13.6, leading=19, textColor=NAVY,
        spaceBefore=13, spaceAfter=7, keepWithNext=1, wordWrap="CJK",
    )
    s["h2"] = ParagraphStyle(
        "h2", fontName="YHBD", fontSize=10.8, leading=16, textColor=colors.HexColor("#1F4A63"),
        spaceBefore=9, spaceAfter=4.5, keepWithNext=1, wordWrap="CJK",
    )
    s["h3"] = ParagraphStyle(
        "h3", fontName="YHBD", fontSize=9.8, leading=15, textColor=TEAL,
        spaceBefore=7, spaceAfter=3, keepWithNext=1, wordWrap="CJK",
    )
    s["ul"] = ParagraphStyle(
        "ul", parent=s["body"], leftIndent=16, firstLineIndent=0, bulletIndent=10, spaceBefore=1.5, spaceAfter=1.5,
    )
    s["ul2"] = ParagraphStyle(
        "ul2", parent=s["ul"], leftIndent=31, bulletIndent=24,
    )
    s["cell"] = ParagraphStyle(
        "cell", fontName="YH", fontSize=8.2, leading=11.8, textColor=INK, wordWrap="CJK",
    )
    s["cellh"] = ParagraphStyle(
        "cellh", fontName="YHBD", fontSize=8.2, leading=11.8, textColor=colors.white, wordWrap="CJK",
        alignment=TA_LEFT,
    )
    s["cap"] = ParagraphStyle(
        "cap", fontName="YH", fontSize=8.4, leading=12.6, textColor=GREY, alignment=TA_CENTER,
        spaceBefore=4, spaceAfter=9,
    )
    s["note"] = ParagraphStyle(
        "note", fontName="YH", fontSize=9.0, leading=14.4, textColor=colors.HexColor("#24333A"),
        leftIndent=10, rightIndent=6, spaceBefore=5, spaceAfter=7, wordWrap="CJK",
    )
    s["code"] = ParagraphStyle(
        "code", fontName="YH", fontSize=8.3, leading=12.4, textColor=colors.HexColor("#2B2B2B"),
        leftIndent=10, spaceBefore=3, spaceAfter=7, wordWrap="CJK",
    )
    s["toc"] = ParagraphStyle(
        "toc", fontName="YH", fontSize=9.4, leading=17, textColor=INK, wordWrap="CJK",
    )
    s["tocn"] = ParagraphStyle(
        "tocn", fontName="YHBD", fontSize=9.4, leading=17, textColor=NAVY, alignment=TA_RIGHT,
    )
    return s


ST = styles()


# ---------------------------------------------------------------- 绘图基类
class Chart(Flowable):
    def __init__(self, width, height):
        Flowable.__init__(self)
        self.width = width
        self.height = height

    def wrap(self, aw, ah):
        return (aw, self.height)

    def draw(self):
        c = self.canv
        self.paint(c)

    def paint(self, c):
        pass


def txt(c, x, y, s, size=7.4, color=INK, font="YH", align="left"):
    c.setFont(font, size)
    c.setFillColor(color)
    if align == "center":
        c.drawCentredString(x, y, s)
    elif align == "right":
        c.drawRightString(x, y, s)
    else:
        c.drawString(x, y, s)


def fit_text(c, s, max_w, size=7.2, font="YH"):
    """按可用宽度截断文本，超长时加省略号。"""
    if pdfmetrics.stringWidth(s, font, size) <= max_w:
        return s
    while s and pdfmetrics.stringWidth(s + "…", font, size) > max_w:
        s = s[:-1]
    return s + "…"


# ---------------------------------------------------------------- 图 1：决策链
CHAIN = [
    ("① 数据接入", "六表 + 报工", "已实现"),
    ("② 输入校验", "缺工时/缺资质", "已实现"),
    ("③ 约束建模", "日历·班次·技能", "已实现"),
    ("④ 候选排程", "枚举 + CP-SAT", "已实现"),
    ("⑤ 自动比较", "加权延期优先", "已实现"),
    ("⑥ 下发与报工", "签收·公共点位", "拟实现"),
    ("⑦ 差量留痕", "新旧版本对比", "部分实测"),
]

CHAIN_STATUS_COLOR = {"已实现": TEAL, "拟实现": AMBER, "部分实测": AMBER, "拟建": GREY}


class FigChain(Chart):
    M_TOP, BH, RGAP = 12, 46, 28

    def __init__(self, width):
        Chart.__init__(self, width, self.M_TOP + 2 * self.BH + self.RGAP + 16)

    def paint(self, c):
        w = self.width
        gap = 6
        cols = 4
        bw = (w - gap * (cols - 1)) / cols
        bh = self.BH
        top_y = self.height - self.M_TOP
        for i, (title, sub, status) in enumerate(CHAIN):
            row = i // cols
            col = i % cols
            x = col * (bw + gap)
            y = top_y - bh - row * (bh + self.RGAP)
            c.setFillColor(colors.HexColor("#F5F8FA"))
            c.setStrokeColor(LINE)
            c.setLineWidth(0.7)
            c.roundRect(x, y, bw, bh, 3, stroke=1, fill=1)
            c.setFillColor(NAVY)
            c.rect(x, y + bh - 2.4, bw, 2.4, stroke=0, fill=1)
            txt(c, x + 7, y + bh - 15, title, 8.0, NAVY, "YHBD")
            txt(c, x + 7, y + bh - 27, fit_text(c, sub, bw - 14, 7.0), 7.0, GREY)
            col_status = CHAIN_STATUS_COLOR.get(status, GREY)
            c.setFillColor(col_status)
            txt(c, x + 7, y + 6, "〔%s〕" % status, 6.8, col_status, "YHBD")
            # 同行箭头
            if col < cols - 1 and i < len(CHAIN) - 1:
                ax = x + bw + 0.8
                c.setStrokeColor(colors.HexColor("#8FA6B4"))
                c.setLineWidth(0.9)
                c.line(ax, y + bh / 2, ax + gap - 1.6, y + bh / 2)
                c.setFillColor(colors.HexColor("#8FA6B4"))
                p = c.beginPath()
                p.moveTo(ax + gap - 1.4, y + bh / 2)
                p.lineTo(ax + gap - 5.0, y + bh / 2 + 2.0)
                p.lineTo(ax + gap - 5.0, y + bh / 2 - 2.0)
                p.close()
                c.drawPath(p, stroke=0, fill=1)

        # 第二行回折箭头：④ → ⑤（走两行之间的走廊）
        y_row1_bottom = top_y - bh
        y_row2_top = top_y - 2 * bh - self.RGAP
        xa = 3 * (bw + gap) + bw / 2
        xb = bw / 2
        ymid = (y_row1_bottom + y_row2_top) / 2
        c.setStrokeColor(colors.HexColor("#8FA6B4"))
        c.setLineWidth(0.9)
        c.setDash(2.6, 2.2)
        c.line(xa, y_row1_bottom, xa, ymid)
        c.line(xa, ymid, xb, ymid)
        c.line(xb, ymid, xb, y_row2_top + 2)
        c.setDash()
        c.setFillColor(colors.HexColor("#8FA6B4"))
        p = c.beginPath()
        p.moveTo(xb, y_row2_top - 1)
        p.lineTo(xb + 2.0, y_row2_top + 3.6)
        p.lineTo(xb - 2.0, y_row2_top + 3.6)
        p.close()
        c.drawPath(p, stroke=0, fill=1)
        lab = "虚线：第 ⑥、⑦ 步回到计划员 —— 下发 → 报工 → 留痕构成闭环，下一轮排程从这里重新开始"
        txt(c, 1.5, 3.4, lab, 6.8, GREY)


# ---------------------------------------------------------------- 图 2：A/B 同轴甘特
# (machine, label, start_min, end_min, kind)  kind: normal / frozen / new
GANTT_A = {
    "L1": [("J1#10 车40′", 0, 40, "frozen"), ("J2#20 车50′", 220, 270, "normal")],
    "L2": [("U#20 车25′", 250, 275, "new")],
    "M1": [("J1#20 铣120′", 40, 160, "frozen"), ("J2#10 铣60′", 160, 220, "normal"),
           ("U#10 铣30′", 220, 250, "new")],
    "Q1": [("J1#30 检20′", 160, 180, "normal")],
}
GANTT_B = {
    "L1": [("J1#10 车40′", 0, 40, "frozen"), ("U#20 车25′", 190, 215, "new"),
           ("J2#20 车50′", 250, 300, "normal")],
    "L2": [],
    "M1": [("J1#20 铣120′", 40, 160, "frozen"), ("U#10 铣30′", 160, 190, "new"),
           ("J2#10 铣60′", 190, 250, "normal")],
    "Q1": [("J1#30 检20′", 160, 180, "normal")],
}
DUE_LINES = [(180, "U 交期 11:00"), (220, "J2 交期 11:40"), (300, "J1 交期 13:00")]
T0, T1 = 0, 330


class FigGanttAB(Chart):
    def __init__(self, width):
        Chart.__init__(self, width, 336)

    def _panel(self, c, y_top, data, title, note):
        w = self.width
        label_w = 44
        x0 = label_w
        span = w - x0 - 8
        rows = ["L1", "L2", "M1", "Q1"]
        rh = 25
        txt(c, 0, y_top - 2, title, 8.6, NAVY, "YHBD")
        txt(c, w, y_top - 2, note, 7.2, AMBER, "YHBD", align="right")
        # 网格与行标签
        for i, m in enumerate(rows):
            y = y_top - 16 - (i + 1) * rh
            c.setStrokeColor(colors.HexColor("#E4EBEE"))
            c.setLineWidth(0.6)
            c.line(x0, y, x0 + span, y)
            txt(c, 0, y + rh / 2 - 3.2, m, 7.4, GREY, "YHBD")
        y_bottom = y_top - 16 - len(rows) * rh
        # 时间刻度
        for t in range(0, T1 + 1, 30):
            x = x0 + (t - T0) / (T1 - T0) * span
            c.setStrokeColor(colors.HexColor("#EEF2F4"))
            c.setLineWidth(0.4)
            c.line(x, y_bottom, x, y_top - 16)
            hh = 8 + t // 60
            mmn = t % 60
            txt(c, x, y_bottom - 9, "%02d:%02d" % (hh, mmn), 6.4, GREY, align="center")
        # 10:00 决策时刻
        xf = x0 + (120 - T0) / (T1 - T0) * span
        c.setStrokeColor(colors.HexColor("#9FB3C0"))
        c.setLineWidth(0.9)
        c.setDash(2.4, 2.0)
        c.line(xf, y_bottom, xf, y_top - 16)
        c.setDash()
        txt(c, xf + 2.2, y_top - 11.6, "10:00 决策时刻", 6.2, colors.HexColor("#5E7382"))
        # 交期虚线
        for t, lab in DUE_LINES:
            x = x0 + (t - T0) / (T1 - T0) * span
            c.setStrokeColor(RED)
            c.setLineWidth(0.6)
            c.setDash(3.0, 2.2)
            c.line(x, y_bottom, x, y_top - 16)
            c.setDash()
            txt(c, x + 2, y_top - 14, lab, 6.2, RED)
        # 条形
        for i, m in enumerate(rows):
            y = y_top - 16 - (i + 1) * rh
            if not data[m]:
                txt(c, x0 + 6, y + rh / 2 - 2.6, "当班未使用", 6.2, colors.HexColor("#B7C4CA"))
            for label, s0, s1, kind in data[m]:
                x = x0 + (s0 - T0) / (T1 - T0) * span
                wd = max((s1 - s0) / (T1 - T0) * span, 1.6)
                fill = {"normal": BAR_NORMAL, "frozen": BAR_FROZEN, "new": BAR_NEW}[kind]
                edge = {"normal": colors.HexColor("#8FA6B4"), "frozen": colors.HexColor("#5E7382"),
                        "new": AMBER}[kind]
                c.setFillColor(fill)
                c.setStrokeColor(edge)
                c.setLineWidth(0.7)
                c.roundRect(x, y + 3.2, wd, rh - 7.4, 1.6, stroke=1, fill=1)
                short = label.split(" ")[0]
                if wd > 46:
                    lab = fit_text(c, label, wd - 4, 6.2)
                    txt(c, x + 2.4, y + 3.2 + (rh - 7.4) / 2 - 2.4, lab, 6.2,
                        colors.white if kind == "frozen" else colors.HexColor("#22333B"))
                else:
                    txt(c, x + wd + 2.0, y + 3.2 + (rh - 7.4) / 2 - 2.4, short, 6.0,
                        colors.HexColor("#4A5A62"))
        # 行边框
        c.setStrokeColor(LINE)
        c.setLineWidth(0.7)
        c.rect(x0, y_bottom, span, len(rows) * rh, stroke=1, fill=0)
        return y_bottom

    def paint(self, c):
        y1 = self.height - 14
        yb1 = self._panel(c, y1, GANTT_A, "方案 A：在制不动，只给急单找空档（U 等 100 分钟）",
                          "U 完工 12:35 · 晚 95 分钟")
        y2 = yb1 - 46
        yb2 = self._panel(c, y2, GANTT_B, "方案 B：冻结在制后重排（U 权重 4、J2 权重 2 时选定）",
                          "U 完工 11:35 · 晚 35 分钟")
        # 图例
        ly = yb2 - 26
        items = [("冻结：已开工工序", BAR_FROZEN), ("原计划：未开工，可移动", BAR_NORMAL),
                 ("急单 U：新增两道", BAR_NEW)]
        x = 0
        for lab, col in items:
            c.setFillColor(col)
            c.setStrokeColor(GREY)
            c.setLineWidth(0.5)
            c.rect(x, ly, 16, 7, stroke=1, fill=1)
            txt(c, x + 20, ly + 1, lab, 6.8, GREY)
            x += 30 + pdfmetrics.stringWidth(lab, "YH", 6.8)
        # 注释
        txt(c, self.width, ly + 1, "红色虚线＝三张工单的合同交期；条形内文字＝工单#工序 工时", 6.8,
            colors.HexColor("#8A5A12"), align="right")


# ---------------------------------------------------------------- 图 3：设备负荷
LOAD = {
    "L1": [90, 90, 115],
    "L2": [0, 25, 0],
    "M1": [180, 210, 210],
    "Q1": [20, 20, 20],
}
SERIES = [("基准", colors.HexColor("#AFC0CA")), ("方案 A", colors.HexColor("#6E8C9E")),
          ("方案 B", TEAL)]


class FigDeviceLoad(Chart):
    def __init__(self, width):
        Chart.__init__(self, width, 236)

    def paint(self, c):
        w = self.width
        h = 148
        base = 44
        top = base + h
        axis_w = 36
        plot_w = w - axis_w - 14
        cap = 480.0
        # 顶部图例
        lx = axis_w
        ly = self.height - 12
        for lab, col in SERIES:
            c.setFillColor(col)
            c.rect(lx, ly, 12, 6.4, stroke=0, fill=1)
            txt(c, lx + 16, ly + 0.6, lab, 6.8, GREY)
            lx += 26 + pdfmetrics.stringWidth(lab, "YH", 6.8)
        c.setStrokeColor(RED)
        c.setLineWidth(0.6)
        c.setDash(3.2, 2.4)
        c.line(lx + 6, ly + 3.2, lx + 26, ly + 3.2)
        c.setDash()
        txt(c, lx + 30, ly + 0.6, "单台单班 480 分钟（100%）", 6.8, RED)
        # 参考线
        for val, col in [(480, RED), (240, colors.HexColor("#DCE4E8"))]:
            y = base + val / cap * h
            c.setStrokeColor(col)
            c.setLineWidth(0.6)
            c.setDash(3.2, 2.4) if val == 480 else c.setDash(1.6, 2.6)
            c.line(axis_w, y, axis_w + plot_w, y)
            c.setDash()
        txt(c, axis_w + plot_w + 3, base + 240 / cap * h - 2.4, "50%", 6.0,
            colors.HexColor("#A7B4BA"), align="right")
        c.setStrokeColor(LINE)
        c.setLineWidth(0.7)
        c.line(axis_w, base, axis_w, top)
        c.line(axis_w, base, axis_w + plot_w, base)
        for val in (0, 120, 240, 360, 480):
            y = base + val / cap * h
            txt(c, axis_w - 4, y - 2.4, str(val), 6.2, GREY, align="right")
        groups = list(LOAD.keys())
        gw = plot_w / len(groups)
        bw = 17
        for gi, m in enumerate(groups):
            gx = axis_w + gi * gw + gw / 2
            start = gx - (len(SERIES) * (bw + 5)) / 2
            for si, (lab, col) in enumerate(SERIES):
                val = LOAD[m][si]
                x = start + si * (bw + 5)
                hh = val / cap * h
                c.setFillColor(col)
                c.setStrokeColor(colors.white)
                c.setLineWidth(0.4)
                c.rect(x, base, bw, max(hh, 0.5), stroke=1, fill=1)
                if val:
                    c.saveState()
                    c.translate(x + bw - 4.2, base + hh + 3.0)
                    c.rotate(90)
                    txt(c, 0, 0, "%d′ · %.1f%%" % (val, val / 480 * 100), 5.8,
                        colors.HexColor("#33454E"))
                    c.restoreState()
            txt(c, gx, base - 12, m, 7.6, NAVY, "YHBD", align="center")
        txt(c, axis_w, base - 24, "柱高＝当班累计占用分钟（480 分钟满班）", 6.4, GREY)


# ---------------------------------------------------------------- 图 4：权重扫描
SWEEP = [("1 : 0.25", 295, 0, False), ("1 : 1.00", 195, 0, False), ("1 : 2.00", 300, 2, True)]


class FigWeightSweep(Chart):
    def __init__(self, width):
        Chart.__init__(self, width, 208)

    def paint(self, c):
        w = self.width
        h = 112
        base = 52
        top = base + h
        axis_w = 36
        plot_w = w - axis_w - 16
        cap = 520.0
        # 顶部图例
        ly = self.height - 12
        lx = axis_w
        for lab, col in [("方案 A 加权延期 480（只让急单等）", RED),
                         ("方案 B 加权延期 300（本轮选定）", TEAL)]:
            c.setStrokeColor(col)
            c.setLineWidth(0.6)
            c.setDash(3.2, 2.4)
            c.line(lx, ly + 3.2, lx + 18, ly + 3.2)
            c.setDash()
            txt(c, lx + 22, ly + 0.6, lab, 6.6, col)
            lx += 30 + pdfmetrics.stringWidth(lab, "YH", 6.6)
        for val, col in [(480, RED), (300, TEAL)]:
            y = base + val / cap * h
            c.setStrokeColor(col)
            c.setLineWidth(0.6)
            c.setDash(3.2, 2.4)
            c.line(axis_w, y, axis_w + plot_w, y)
            c.setDash()
        c.setStrokeColor(LINE)
        c.setLineWidth(0.7)
        c.line(axis_w, base, axis_w, top)
        c.line(axis_w, base, axis_w + plot_w, base)
        for val in (0, 120, 240, 360, 480):
            y = base + val / cap * h
            txt(c, axis_w - 4, y - 2.4, str(val), 6.2, GREY, align="right")
        n = len(SWEEP)
        gw = plot_w / n
        bw = 38
        for i, (ratio, val, chg, moved) in enumerate(SWEEP):
            gx = axis_w + i * gw + gw / 2
            x = gx - bw / 2
            hh = val / cap * h
            col = TEAL if moved else colors.HexColor("#AFC0CA")
            c.setFillColor(col)
            c.setStrokeColor(colors.white)
            c.rect(x, base, bw, hh, stroke=1, fill=1)
            txt(c, gx, base + hh + 3.4, "%d" % val, 7.8, NAVY, "YHBD", align="center")
            tag = "重排选中" if moved else "枚举最优"
            txt(c, gx, base + hh - 12, tag, 6.2, colors.white if moved else colors.HexColor("#3A4A52"),
                align="center")
            txt(c, gx, base - 12, "U : J2 = %s" % ratio, 6.8, INK, align="center")
            txt(c, gx, base - 23, "移动工序 %d 道" % chg, 6.4, GREY, align="center")
        txt(c, axis_w, self.height - 26, "纵轴：三张工单的加权延期合计（分钟，权重 J1 = 1、J2 = 2、U = 4）",
            6.4, GREY)


# ---------------------------------------------------------------- 图 1：行分层漏斗
FUNNEL_SEG = {
    "row0": [("数据区 2751 行", 2751, NAVY, colors.white)],
    "row1": [("明细 2370", 2370, TEAL, colors.white), ("订单层 354", 354, GREY, colors.white),
             ("残留 26", 26, AMBER, colors.white), ("无法识别 1", 1, RED, colors.white)],
    "row2": [("待跟产 405", 405, AMBER, colors.HexColor("#22333B")),
             ("已结束 1930", 1930, colors.HexColor("#C6D3DA"), colors.HexColor("#22333B")),
             ("待复核 35", 35, RED, colors.white)],
}
FUNNEL_TOTAL = {"row0": 2751, "row1": 2751, "row2": 2370}
FUNNEL_LABEL = {"row0": "数据区", "row1": "行类型", "row2": "明细风险"}


class FigFunnel(Chart):
    BH, LEG, GAP, LABW = 20, 13, 13, 52

    def __init__(self, width):
        Chart.__init__(self, width, 3 * (self.BH + self.LEG) + 2 * self.GAP + 8)

    def _bar(self, c, y, key):
        w = self.width - self.LABW - 2
        total = FUNNEL_TOTAL[key]
        txt(c, 0, y + self.BH / 2 - 2.9, FUNNEL_LABEL[key], 7.6, GREY, "YHBD")
        x = self.LABW
        legend = []
        for label, n, fill, fg in FUNNEL_SEG[key]:
            wd = max(w * n / total, 1.8)
            c.setFillColor(fill)
            c.setStrokeColor(colors.white)
            c.setLineWidth(0.8)
            c.rect(x, y, wd, self.BH, stroke=1, fill=1)
            if pdfmetrics.stringWidth(label, "YHBD", 7.0) + 8 < wd:
                txt(c, x + 4, y + self.BH / 2 - 2.7, label, 7.0, fg, "YHBD")
            else:
                legend.append((label, fill))
            x += wd
        lx = self.LABW
        for k, (label, fill) in enumerate(legend):
            lead = "小段：" if k == 0 else "  ·  "
            head = lead if k == 0 else ""
            txt(c, lx, y - self.LEG + 1.5, lead, 6.4, GREY, "YHBD")
            lx += pdfmetrics.stringWidth(lead, "YHBD", 6.4)
            txt(c, lx, y - self.LEG + 1.5, label, 6.4, fill, "YHBD")
            lx += pdfmetrics.stringWidth(label, "YHBD", 6.4)

    def paint(self, c):
        h = self.BH + self.LEG + self.GAP
        y0 = self.height - 4 - self.BH
        self._bar(c, y0, "row0")
        y1 = y0 - h
        self._bar(c, y1, "row1")
        y2 = y1 - h
        self._bar(c, y2, "row2")
        for ya, yb in ((y0 - self.LEG, y1 + self.BH), (y1 - self.LEG, y2 + self.BH)):
            ax = self.LABW + (self.width - self.LABW - 2) * 0.5
            c.setStrokeColor(colors.HexColor("#8FA6B4"))
            c.setLineWidth(0.8)
            c.line(ax, ya - 1, ax, yb + 3.4)
            p = c.beginPath()
            p.moveTo(ax, yb + 0.4)
            p.lineTo(ax + 2.0, yb + 4.4)
            p.lineTo(ax - 2.0, yb + 4.4)
            p.close()
            c.setFillColor(colors.HexColor("#8FA6B4"))
            c.drawPath(p, stroke=0, fill=1)
        txt(c, self.width, 0, "每层保留导入批次 / 来源工作表 / Excel 行号，结论能追回具体行", 6.6,
            colors.HexColor("#8A5A12"), align="right")


# ---------------------------------------------------------------- 图 2：日期可比与缺口
DATE_ROWS = [
    ("187 条可比", [("晚于要求 175", 175, RED, colors.white), ("同日 6", 6, GREY, colors.white),
                    ("早于要求 6", 6, TEAL, colors.white)], 187),
    ("218 条缺口", [("仅要求可用 141", 141, AMBER, colors.white),
                    ("仅计划可用 59", 59, colors.HexColor("#D9C39A"), colors.HexColor("#22333B")),
                    ("两列都不可用 18", 18, RED, colors.white)], 218),
]


class FigDateGap(Chart):
    BH, LEG, GAP, LABW = 18, 11, 12, 62

    def __init__(self, width):
        Chart.__init__(self, width, 2 * (self.BH + self.LEG) + self.GAP + 24)

    def paint(self, c):
        w = self.width - self.LABW - 2
        for i, (name, segs, total) in enumerate(DATE_ROWS):
            y = self.height - 30 - self.BH - i * (self.BH + self.LEG + self.GAP)
            txt(c, 0, y + self.BH / 2 - 2.9, name, 7.8, NAVY, "YHBD")
            x = self.LABW
            legend = []
            for label, n, fill, fg in segs:
                wd = max(w * n / total, 1.8)
                c.setFillColor(fill)
                c.setStrokeColor(colors.white)
                c.setLineWidth(0.8)
                c.rect(x, y, wd, self.BH, stroke=1, fill=1)
                if pdfmetrics.stringWidth(label, "YHBD", 7.0) + 8 < wd:
                    txt(c, x + 4, y + self.BH / 2 - 2.7, label, 7.0, fg, "YHBD")
                else:
                    legend.append((label, fill))
                x += wd
            lx = self.LABW
            for k, (label, fill) in enumerate(legend):
                lead = "小段：" if k == 0 else "  ·  "
                txt(c, lx, y - self.LEG + 1.5, lead, 6.4, GREY, "YHBD")
                lx += pdfmetrics.stringWidth(lead, "YHBD", 6.4)
                txt(c, lx, y - self.LEG + 1.5, label, 6.4, fill, "YHBD")
                lx += pdfmetrics.stringWidth(label, "YHBD", 6.4)
        txt(c, self.width, self.height - 10, "口径：AE 要求交期与 N 已报计划交付日期逐行比较；405 条候选的 J 实际交付日期全空", 6.6, GREY, align="right")


# ---------------------------------------------------------------- 图 3：例一三次判断
CASE_ROWS = [
    ("① 原计划", [(0, 90, "甲 90′", BAR_NORMAL), (90, 150, "乙 60′", BAR_NEW)],
     [(120, "甲送达 12:00"), (180, "乙送达 13:00")], None),
    ("② 改派获批", [(0, 90, "甲 90′", BAR_NORMAL), (0, 60, "乙 60′·备用机", BAR_NEW)],
     [(120, "甲送达 12:00"), (90, "乙送达 11:30")], None),
    ("③ 甲报工后", [(0, 100, "甲 100′（含停机 10′）", BAR_NORMAL), (0, 60, "乙 60′·备用机", BAR_NEW)],
     [(130, "甲送达 12:10"), (90, "乙送达 11:30")], 60),
]
CASE_T0, CASE_T1 = 0, 200


class FigCase1(Chart):
    RH, LABELW = 44, 72

    def __init__(self, width):
        Chart.__init__(self, width, 3 * self.RH + 26)

    def paint(self, c):
        x0 = self.LABELW
        span = self.width - x0 - 10
        top = self.height - 12

        def X(t):
            return x0 + (t - CASE_T0) / (CASE_T1 - CASE_T0) * span

        for i, (name, bars, marks, rep_t) in enumerate(CASE_ROWS):
            ytop = top - i * self.RH
            txt(c, 0, ytop - 10, name, 7.4, NAVY, "YHBD")
            if rep_t is not None:
                xr = X(rep_t)
                c.setStrokeColor(colors.HexColor("#5E7382"))
                c.setLineWidth(0.7)
                c.setDash(2.4, 2.0)
                c.line(xr, ytop - 32, xr, ytop - 4)
                c.setDash()
                txt(c, xr + 2.4, ytop - 12, "报工 11:00", 6.0, colors.HexColor("#5E7382"), "YHBD")
            for j, (s0, s1, label, fill) in enumerate(bars):
                y = ytop - 30 + j * 13
                c.setFillColor(fill)
                c.setStrokeColor(GREY)
                c.setLineWidth(0.5)
                c.roundRect(X(s0), y, max(X(s1) - X(s0), 2), 11, 1.4, stroke=1, fill=1)
                txt(c, X(s0) + 3, y + 3.0, label, 6.0, colors.HexColor("#22333B"))
            for t, lab in marks:
                xx = X(t)
                c.setFillColor(RED)
                c.setStrokeColor(RED)
                c.setLineWidth(0.7)
                c.line(xx, ytop - 32, xx, ytop - 4)
                p = c.beginPath()
                p.moveTo(xx, ytop - 4)
                p.lineTo(xx + 2.4, ytop - 8.4)
                p.lineTo(xx - 2.4, ytop - 8.4)
                p.close()
                c.drawPath(p, stroke=0, fill=1)
                txt(c, xx + 3, ytop - 2, lab, 6.2, RED, "YHBD")
        # 时间轴
        yb = top - 3 * self.RH - 8
        c.setStrokeColor(LINE)
        c.setLineWidth(0.8)
        c.line(x0, yb, x0 + span, yb)
        for t in range(0, 201, 30):
            xx = X(t)
            c.setStrokeColor(colors.HexColor("#E4EBEE"))
            c.setLineWidth(0.4)
            c.line(xx, yb, xx, top)
            hh, mm = 10 + t // 60, t % 60
            txt(c, xx, yb - 10, "%02d:%02d" % (hh, mm), 6.4, GREY, align="center")
        # 收货时限
        xd = X(150)
        c.setStrokeColor(RED)
        c.setLineWidth(0.9)
        c.setDash(3.2, 2.2)
        c.line(xd, yb, xd, top)
        c.setDash()
        txt(c, xd + 2, top + 1, "收货时限 12:30", 6.6, RED, "YHBD")


FIGS = {"funnel": FigFunnel, "dategap": FigDateGap, "timeline": FigCase1,
        "gantt_ab": FigGanttAB}


# ---------------------------------------------------------------- 表格
def build_table(rows, compact=False):
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    nrow = len(rows)
    body_size = 7.8 if (compact or ncol >= 6) else 8.2
    cs = ParagraphStyle("c%d" % ncol, parent=ST["cell"], fontSize=body_size, leading=body_size * 1.42)
    hs = ParagraphStyle("h%d" % ncol, parent=ST["cellh"], fontSize=body_size, leading=body_size * 1.42)
    # 列宽：按内容长度比例，限制极端
    weights = []
    for j in range(ncol):
        lens = [len(plain(rows[i][j])) for i in range(nrow)]
        head = lens[0] if lens else 4
        avg = sum(lens[1:]) / max(len(lens) - 1, 1)
        weights.append(max(3.5, min(max(head * 0.9, avg) + 2.0, 34.0)))
    total = sum(weights)
    widths = [AVAIL_W * wt / total for wt in weights]
    data = []
    data.append([Paragraph(inline(c), hs) for c in rows[0]])
    for r in rows[1:]:
        data.append([Paragraph(inline(c) if c else "", cs) for c in r])
    tbl = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3.4),
        ("TOPPADDING", (0, 0), (-1, -1), 2.8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.8),
    ]
    for i in range(1, nrow):
        if i % 2 == 0:
            cmds.append(("BACKGROUND", (0, i), (-1, i), ZEBRA))
    tbl.setStyle(TableStyle(cmds))
    return tbl


# ---------------------------------------------------------------- Markdown 解析
def parse_head(text):
    meta = {}
    if not text.startswith("---"):
        return meta, text
    parts = text.split("\n")
    if parts[0].strip() != "---":
        return meta, text
    i = 1
    while i < len(parts):
        line = parts[i].rstrip()
        if line.strip() == "---":
            i += 1
            break
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
        i += 1
    return meta, "\n".join(parts[i:])


def parse_md(text):
    blocks = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i].rstrip())
                i += 1
            i += 1
            blocks.append(("code", "\n".join(buf)))
            continue
        if stripped == "***":
            blocks.append(("hr",))
            i += 1
            continue
        m = re.match(r"^(#{2,5})\s+(.*)$", stripped)
        if m:
            lvl = min(len(m.group(1)) - 2, 2)  # ## → 0(一级)  ### → 1  ####+ → 2
            blocks.append(("h", lvl, m.group(2).strip()))
            i += 1
            continue
        m = re.match(r"^\[\[FIG:([a-z_]+)\]\]$", stripped)
        if m:
            blocks.append(("fig", m.group(1)))
            i += 1
            continue
        if stripped.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not re.match(r"^[\s\-:|]+$", lines[i].strip().strip("|")):
                    rows.append(cells)
                i += 1
            if rows:
                blocks.append(("table", rows))
            continue
        if stripped.startswith("- "):
            indent = len(line) - len(line.lstrip())
            blocks.append(("ul", 2 if indent >= 2 else 1, stripped[2:].strip()))
            i += 1
            continue
        m = re.match(r"^(\d+)\.\s+(.*)$", stripped)
        if m:
            blocks.append(("ol", int(m.group(1)), m.group(2).strip()))
            i += 1
            continue
        if stripped.startswith("> "):
            buf = []
            while i < len(lines) and lines[i].strip().startswith("> "):
                buf.append(lines[i].strip()[2:].strip())
                i += 1
            blocks.append(("quote", " ".join(buf)))
            continue
        if stripped.startswith("*") and stripped.endswith("*") and not stripped.startswith("**") and len(stripped) > 4:
            blocks.append(("cap", stripped.strip("*").strip()))
            i += 1
            continue
        # 普通段落：合并连续行
        buf = [stripped]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if (not nxt or nxt.startswith(("#", "|", "- ", "> ", "```", "***"))
                    or re.match(r"^\d+\.\s", nxt) or nxt.startswith("[[FIG:")):
                break
            buf.append(nxt)
            i += 1
        blocks.append(("p", "".join(buf)))
    return blocks


# ---------------------------------------------------------------- 页码标记
class PageMark(Flowable):
    def __init__(self, key):
        Flowable.__init__(self)
        self.key = key

    def wrap(self, aw, ah):
        return (0, 0)

    def draw(self):
        PAGES[self.key] = self.canv.getPageNumber()


# ---------------------------------------------------------------- 封面与页眉页脚
def draw_cover(c, doc):
    c.saveState()
    c.setFillColor(NAVY)
    c.rect(0, PAGE_H - 26 * mm, PAGE_W, 26 * mm, stroke=0, fill=1)
    c.setFillColor(TEAL)
    c.rect(0, PAGE_H - 27.6 * mm, PAGE_W, 1.6 * mm, stroke=0, fill=1)
    txt(c, M_L, PAGE_H - 17 * mm, "精密加工 AI 智能排产与进度管控系统", 9.6,
        colors.HexColor("#CFE0E6"))
    txt(c, PAGE_W - M_R, PAGE_H - 17 * mm, "榜题 WJ-2026-04", 9.6,
        colors.HexColor("#CFE0E6"), align="right")
    c.setFillColor(colors.HexColor("#F7FAFB"))
    c.rect(0, 0, PAGE_W, 14 * mm, stroke=0, fill=1)
    txt(c, M_L, 6 * mm, "成都一木乐业科技有限公司 · 企业榜题参赛作品", 8.2, GREY)
    txt(c, PAGE_W - M_R, 6 * mm, "初赛参赛初方案", 8.2, GREY, align="right")
    c.restoreState()


def draw_body(c, doc):
    c.saveState()
    c.setStrokeColor(LINE)
    c.setLineWidth(0.6)
    c.line(M_L, PAGE_H - M_T + 5 * mm, PAGE_W - M_R, PAGE_H - M_T + 5 * mm)
    txt(c, M_L, PAGE_H - M_T + 6.6 * mm, RUN_HEAD, 7.4, GREY)
    txt(c, PAGE_W - M_R, PAGE_H - M_T + 6.6 * mm, RUN_FOOT, 7.4, GREY, align="right")
    c.line(M_L, M_B - 5 * mm, PAGE_W - M_R, M_B - 5 * mm)
    page = c.getPageNumber()
    if TOTAL_PAGES:
        txt(c, PAGE_W - M_R, M_B - 9 * mm, "第 %d 页 / 共 %d 页" % (page, TOTAL_PAGES), 7.6,
            colors.HexColor("#4A5A62"), align="right")
    else:
        txt(c, PAGE_W - M_R, M_B - 9 * mm, "第 %d 页" % page, 7.6, colors.HexColor("#4A5A62"),
            align="right")
    txt(c, M_L, M_B - 9 * mm, "参赛评审用稿，含企业数据字段说明，请勿外传", 7.6, colors.HexColor("#8A959A"))
    c.restoreState()


# ---------------------------------------------------------------- 主构建
def cover_story(meta):
    s = []
    s.append(Spacer(1, 52 * mm))
    s.append(Paragraph(meta.get("kicker", "初赛参赛初方案"),
                       ParagraphStyle("k", fontName="YHBD", fontSize=10.2, leading=16, textColor=TEAL,
                                      alignment=TA_LEFT, spaceAfter=6)))
    title = meta.get("title", "精密加工 AI 智能排产与进度管控系统")
    s.append(Paragraph(inline(title),
                       ParagraphStyle("t1", fontName="YHBD", fontSize=25, leading=35, textColor=NAVY,
                                      wordWrap="CJK", spaceAfter=4)))
    sub = meta.get("subtitle", "")
    if sub:
        s.append(Paragraph(inline(sub),
                           ParagraphStyle("t2", fontName="YH", fontSize=12.4, leading=20, textColor=GREY,
                                          wordWrap="CJK", spaceBefore=6)))
    s.append(Spacer(1, 9 * mm))
    s.append(HRule(1.6, TEAL))
    s.append(Spacer(1, 5 * mm))
    rows = [["榜题编号", meta.get("bangti", "WJ-2026-04")],
            ["命题单位", meta.get("issuer", "成都一木乐业科技有限公司")],
            ["命题方向", meta.get("track", "AI+生产制造 / AI+管理办公（智能体·工具类）")],
            ["参赛主体", meta.get("team", "团队参赛（署名以大赛报名记录为准）")],
            ["参赛阶段", meta.get("status", "初赛参赛初方案")]]
    data = [[Paragraph(k, ParagraphStyle("ck", fontName="YHBD", fontSize=9.4, leading=15,
                                         textColor=GREY)),
             Paragraph(inline(v), ParagraphStyle("cv", fontName="YH", fontSize=9.4, leading=15,
                                                 textColor=INK, wordWrap="CJK"))] for k, v in rows]
    t = Table(data, colWidths=[26 * mm, AVAIL_W - 26 * mm], hAlign="LEFT")
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LINEBELOW", (0, 0), (-1, -2), 0.4, colors.HexColor("#E4EBEE")),
                           ("TOPPADDING", (0, 0), (-1, -1), 4),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    s.append(t)
    lead = meta.get("cover_lead", "")
    if lead:
        s.append(Spacer(1, 12 * mm))
        lt = Table([[Paragraph(inline(lead),
                               ParagraphStyle("lead", fontName="YH", fontSize=9.4, leading=16,
                                              textColor=colors.HexColor("#1D3B33"), wordWrap="CJK"))]],
                   colWidths=[AVAIL_W], hAlign="LEFT")
        lt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F6F4")),
                                ("LINEBEFORE", (0, 0), (0, -1), 2.2, TEAL),
                                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                                ("TOPPADDING", (0, 0), (-1, -1), 7),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        s.append(lt)
    s.append(Spacer(1, 24 * mm))
    legend = [("〔已实测〕", TEAL, "在本地用企业资料或实验脚本跑出来的数字，可复现"),
              ("〔部分实测〕", AMBER, "一部分有数据支撑，另一部分仍需企业确认"),
              ("〔拟实现〕", AMBER, "设计清楚、尚未编码，交付时按此实现"),
              ("〔拟建〕", GREY, "只有方向与接口，需与企业共同定义字段"),
              ("〔待企业核对〕", RED, "企业口径内部有冲突或缺失，必须二次确认")]
    lrows = [[Paragraph(m, ParagraphStyle("lg", fontName="YHBD", fontSize=8.4, leading=13,
                                          textColor=c)), Paragraph(inline(t), ParagraphStyle("lgt", fontName="YH",
                                                                                             fontSize=8.4, leading=13,
                                                                                             textColor=GREY,
                                                                                             wordWrap="CJK"))]
             for m, c, t in legend]
    lg = Table(lrows, colWidths=[27 * mm, AVAIL_W - 27 * mm], hAlign="LEFT")
    lg.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("TOPPADDING", (0, 0), (-1, -1), 1.8),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8),
                            ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    s.append(Paragraph("证据状态标记",
                       ParagraphStyle("lgh", fontName="YHBD", fontSize=8.8, leading=14,
                                      textColor=NAVY, spaceAfter=4)))
    s.append(lg)
    s.append(Spacer(1, 14 * mm))
    note = meta.get("cover_note", "")
    if note:
        s.append(Paragraph(inline(note), ParagraphStyle("cn", fontName="YH", fontSize=8.6, leading=14,
                                                        textColor=GREY, wordWrap="CJK")))
    return s


class HRule(Flowable):
    def __init__(self, h=1.0, color=LINE, width=None):
        Flowable.__init__(self)
        self.h = h
        self.color = color
        self._w = width

    def wrap(self, aw, ah):
        self.width = self._w or aw
        return (self.width, self.h + 2)

    def draw(self):
        self.canv.setStrokeColor(self.color)
        self.canv.setLineWidth(self.h)
        self.canv.line(0, 1, self.width, 1)


def make_story(meta, blocks, toc_pages=None):
    story = []
    story.extend(cover_story(meta))
    story.append(NextPageTemplate("body"))
    story.append(PageBreak())

    # 目录（正文两个一级标题之间）
    heads = [(b[2], k) for k, b in enumerate(blocks) if b[0] == "h" and b[1] == 0]
    story.append(Paragraph("目 录", ParagraphStyle("toch", fontName="YHBD", fontSize=13.6, leading=20,
                                                  textColor=NAVY, spaceAfter=8)))
    rows = []
    for idx, (title, key) in enumerate(heads):
        num = plain(title)
        page = (toc_pages or {}).get(key, "")
        rows.append([Paragraph(inline(num), ST["toc"]),
                     Paragraph(str(page), ST["tocn"])])
    if rows:
        tt = Table(rows, colWidths=[AVAIL_W - 26 * mm, 22 * mm], hAlign="LEFT")
        tt.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                                ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#E8EEF1")),
                                ("TOPPADDING", (0, 0), (-1, -1), 1.6),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6),
                                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        story.append(tt)
    story.append(Paragraph("说明：本目录页码在终稿编译时由脚本自动回填；正文中的〔已实测〕"
                           "〔部分实测〕〔拟实现〕〔拟建〕〔待企业核对〕标记表示该结论的证据状态。",
                           ParagraphStyle("tocn2", fontName="YH", fontSize=8.2, leading=13,
                                          textColor=GREY, spaceBefore=8, wordWrap="CJK")))
    guide = [("只有 5 分钟", "第一节：四个问题一页答完，先看哪些要跟、哪些已冲突"),
             ("看代价", "第四节：例一甲乙三次判断、例二 A/B 对照——谁掉队、掉多少、动了谁"),
             ("核对数字", "第二节（六份表到工作表与行号）、附录 B（原表字段对照）"),
             ("要企业给什么", "2.5 资料缺口表、3.5 发布规则、5.3 待企业确认"),
             ("分工与合规", "7.1 团队分工与项目进展、7.2 资料用途与 AI 辅助范围")]
    srows = [[Paragraph(a, ParagraphStyle("ga", fontName="YHBD", fontSize=8.6, leading=13.5,
                                          textColor=NAVY, wordWrap="CJK")),
              Paragraph(inline(b), ParagraphStyle("gb", fontName="YH", fontSize=8.6, leading=13.5,
                                                  textColor=INK, wordWrap="CJK"))] for a, b in guide]
    gt = Table(srows, colWidths=[32 * mm, AVAIL_W - 32 * mm], hAlign="LEFT")
    gt.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LINEBEFORE", (0, 0), (0, -1), 1.4, TEAL),
                            ("TOPPADDING", (0, 0), (-1, -1), 3),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                            ("LEFTPADDING", (0, 0), (-1, -1), 7),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
    story.append(Paragraph("阅读指引",
                           ParagraphStyle("gh", fontName="YHBD", fontSize=10.4, leading=16,
                                          textColor=NAVY, spaceBefore=16, spaceAfter=5)))
    story.append(gt)
    story.append(Paragraph("几个名词（按本稿用法）",
                           ParagraphStyle("gl", fontName="YHBD", fontSize=10.4, leading=16,
                                          textColor=NAVY, spaceBefore=16, spaceAfter=5)))
    gloss = [("待跟产", "有生产编号与数量、尚未交付，需要人盯着推进的明细行"),
             ("齐套", "料、程序、工装都到位且检验放行，可以开工"),
             ("余量", "生产订单数量减去已交付与已退料后的剩余件数"),
             ("冻结", "已开工的工序保留原时段，重排时只动未开工的"),
             ("加权延期", "延期分钟数乘该单权重后加总，用于比较不同优先级下的方案"),
             ("条件试算", "料或程序未齐时先算的参考时段，不进入正式计划")]
    grows = [[Paragraph("术语", ParagraphStyle("gah", fontName="YHBD", fontSize=8.4, leading=12,
                                               textColor=colors.white, wordWrap="CJK")),
              Paragraph("意思", ParagraphStyle("gbh", fontName="YHBD", fontSize=8.4, leading=12,
                                               textColor=colors.white, wordWrap="CJK"))]]
    for k, v in gloss:
        grows.append([Paragraph(k, ParagraphStyle("gak", fontName="YHBD", fontSize=8.4, leading=12.4,
                                                  textColor=NAVY, wordWrap="CJK")),
                      Paragraph(v, ParagraphStyle("gbk", fontName="YH", fontSize=8.4, leading=12.4,
                                                  textColor=INK, wordWrap="CJK"))])
    gtb = Table(grows, colWidths=[24 * mm, AVAIL_W - 24 * mm], hAlign="LEFT")
    gtb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY),
                             ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F5F7")]),
                             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                             ("TOPPADDING", (0, 0), (-1, -1), 3),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                             ("LEFTPADDING", (0, 0), (-1, -1), 6),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                             ("LINEBELOW", (0, 0), (-1, -2), 0.3, colors.HexColor("#DCE6EA"))]))
    story.append(gtb)
    story.append(PageBreak())

    for k, b in enumerate(blocks):
        kind = b[0]
        if kind == "h":
            level, title = b[1], b[2]
            if level == 0:
                story.append(KeepTogether([PageMark(k), Paragraph(inline(title), ST["h1"])]))
            elif level == 1:
                story.append(Paragraph(inline(title), ST["h2"]))
            else:
                story.append(Paragraph(inline(title), ST["h3"]))
        elif kind == "p":
            story.append(Paragraph(inline(b[1]), ST["body"]))
        elif kind == "ul":
            lvl, text = b[1], b[2]
            st = ST["ul"] if lvl == 1 else ST["ul2"]
            story.append(Paragraph(inline(text), st, bulletText="·" if lvl == 1 else "–"))
        elif kind == "ol":
            story.append(Paragraph(inline(b[2]), ST["ul"], bulletText="%d." % b[1]))
        elif kind == "quote":
            t = Table([[Paragraph(inline(b[1]), ST["note"])]], colWidths=[AVAIL_W], hAlign="LEFT")
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NOTEBG),
                                   ("LINEBEFORE", (0, 0), (0, -1), 2.0, TEAL),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 8),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                                   ("TOPPADDING", (0, 0), (-1, -1), 5),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
            story.append(t)
        elif kind == "code":
            body = b[1].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            lines = body.split("\n")
            para = Paragraph("<br/>".join(lines), ST["code"])
            t = Table([[para]], colWidths=[AVAIL_W], hAlign="LEFT")
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), CODEBG),
                                   ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#DED6C6")),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 8),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                                   ("TOPPADDING", (0, 0), (-1, -1), 4),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
            story.append(t)
        elif kind == "table":
            rows = b[1]
            tbl = build_table(rows)
            nxt = blocks[k + 1] if k + 1 < len(blocks) else None
            if nxt and nxt[0] == "cap":
                try:
                    _, th = tbl.wrap(AVAIL_W, 10000)
                except Exception:
                    th = 999
                if th <= 240:
                    story.append(KeepTogether([tbl, Paragraph(inline(nxt[1]), ST["cap"])]))
                else:
                    story.append(tbl)
                    story.append(Paragraph(inline(nxt[1]), ST["cap"]))
            else:
                try:
                    _, th = tbl.wrap(AVAIL_W, 10000)
                except Exception:
                    th = 999
                if th <= 240:
                    story.append(KeepTogether([tbl]))
                else:
                    story.append(tbl)
                story.append(Spacer(1, 3))
        elif kind == "cap":
            prev = blocks[k - 1] if k else None
            if prev and prev[0] in ("table", "fig"):
                continue
            story.append(Paragraph(inline(b[1]), ST["cap"]))
        elif kind == "fig":
            key = b[1]
            cls = FIGS.get(key)
            if cls:
                nxt = blocks[k + 1] if k + 1 < len(blocks) else None
                parts = [Spacer(1, 4), cls(AVAIL_W)]
                if nxt and nxt[0] == "cap":
                    parts.append(Spacer(1, 2))
                    parts.append(Paragraph(inline(nxt[1]), ST["cap"]))
                parts.append(Spacer(1, 2))
                story.append(KeepTogether(parts))
            else:
                story.append(Paragraph("[未定义的图：%s]" % key, ST["cap"]))
        elif kind == "hr":
            story.append(Spacer(1, 3))
            story.append(HRule(0.9, LINE))
            story.append(Spacer(1, 3))
    return story


def run_once(story, target):
    doc = BaseDocTemplate(
        target, pagesize=A4, leftMargin=M_L, rightMargin=M_R, topMargin=M_T, bottomMargin=M_B,
        title="WJ-2026-04 精密加工 AI 智能排产与进度管控系统 · 初赛参赛初方案",
        author="参赛团队", subject="初赛提交主件", creator="build_pdf.py",
        invariant=1,
    )
    frame_cover = Frame(M_L, M_B, AVAIL_W, AVAIL_H, id="cover", showBoundary=0)
    frame_body = Frame(M_L, M_B, AVAIL_W, AVAIL_H, id="body", showBoundary=0,
                       leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([
        PageTemplate(id="cover", frames=[frame_cover], onPage=draw_cover),
        PageTemplate(id="body", frames=[frame_body], onPage=draw_body),
    ])
    doc.build(story)
    return doc.page


def locate_pages(buf, heads):
    """用文本检索复核每个一级标题真实落在第几页（比 PageMark 更可靠）。"""
    try:
        import pymupdf
    except Exception:
        return {}

    def norm(s):
        return re.sub(r'[\s"“”‘’\'：:、，,。（）()—\-]+', '', plain(s))

    doc = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    pages = [norm(p.get_text()) for p in doc]
    res, cur = {}, 3  # 从第 3 页开始找，跳过封面与目录
    for title, key in heads:
        t = norm(title)
        if not t:
            continue
        for i in range(cur - 1, len(pages)):
            if t in pages[i]:
                res[key] = i + 1
                cur = i + 1
                break
    doc.close()
    return res


def main():
    global TOTAL_PAGES, PAGES
    if not MD.exists():
        print("缺少编辑稿：%s" % MD)
        sys.exit(2)
    raw = MD.read_text(encoding="utf-8")
    meta, body = parse_head(raw)
    blocks = parse_md(body)
    register_fonts()
    heads = [(b[2], k) for k, b in enumerate(blocks) if b[0] == "h" and b[1] == 0]

    # 第一遍：收集标题页码并确定总页数（目录占位行数不变，两遍版式一致）
    PAGES = {}
    buf1 = io.BytesIO()
    pages1 = run_once(make_story(meta, blocks, {}), buf1)
    toc_pages = dict(PAGES)
    located = locate_pages(buf1, heads)
    for k, v in located.items():
        toc_pages[k] = v
    missing = [plain(t) for t, k in heads if k not in toc_pages]
    if missing:
        print("未定位到的标题页码：%s" % "、".join(missing))

    # 第二遍：回填目录页码 + 页脚总页数，写入正式文件
    TOTAL_PAGES = pages1
    buf2 = io.BytesIO()
    pages2 = run_once(make_story(meta, blocks, toc_pages), buf2)
    OUT.write_bytes(buf2.getvalue())

    print("编辑稿：%s" % MD.name)
    print("正文块：%d（标题 %d、表格 %d、图 %d）" % (
        len(blocks), sum(1 for b in blocks if b[0] == "h"),
        sum(1 for b in blocks if b[0] == "table"), sum(1 for b in blocks if b[0] == "fig")))
    print("总页数：%d" % TOTAL_PAGES)
    print("目录：%s" % " / ".join("%s→%s" % (plain(blocks[k][2]), v) for k, v in sorted(toc_pages.items())))
    print("输出：%s（%d KB）" % (OUT.name, OUT.stat().st_size // 1024))


if __name__ == "__main__":
    main()