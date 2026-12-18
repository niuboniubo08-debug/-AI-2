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
        "ul", parent=s["body"], leftIndent=14, bulletIndent=4, spaceBefore=1.5, spaceAfter=1.5,
    )
    s["ul2"] = ParagraphStyle(
        "ul2", parent=s["ul"], leftIndent=28, bulletIndent=18,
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
        yb1 = self._panel(c, y1, GANTT_A, "方案 A：只给急单找空档（在制不动，三处保留原时段）",
                          "U 完工 12:35 · 晚 95 分钟")
        y2 = yb1 - 46
        yb2 = self._panel(c, y2, GANTT_B, "方案 B：冻结在制后整体重排（本轮选定）",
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


FIGS = {"chain": FigChain, "gantt_ab": FigGanttAB, "device_load": FigDeviceLoad,
        "weight_sweep": FigWeightSweep}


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
    txt(c, M_L, PAGE_H - 17 * mm, "第十八届中国成都国际软件设计与应用大赛 · 企业榜单赛", 9.6,
        colors.HexColor("#CFE0E6"))
    txt(c, PAGE_W - M_R, PAGE_H - 17 * mm, "榜题 WJ-2026-04", 9.6,
        colors.HexColor("#CFE0E6"), align="right")
    c.setFillColor(colors.HexColor("#F7FAFB"))
    c.rect(0, 0, PAGE_W, 14 * mm, stroke=0, fill=1)
    txt(c, M_L, 6 * mm, "成都一木乐业科技有限公司 · 精密加工 AI 智能排产与进度管控系统", 8.2, GREY)
    txt(c, PAGE_W - M_R, 6 * mm, "初赛提交主件", 8.2, GREY, align="right")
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
            ["版本状态", meta.get("status", "初赛提交版 · 2026 年 12 月")]]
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
                           "〔拟实现〕〔拟建〕〔待企业核对〕标记表示该结论的证据状态。",
                           ParagraphStyle("tocn2", fontName="YH", fontSize=8.2, leading=13,
                                          textColor=GREY, spaceBefore=8, wordWrap="CJK")))
    guide = [("只有 5 分钟", "读摘要；再看 7.2 的 A/B 对照表——谁掉队、掉多少、代价是什么，一眼能看完"),
             ("核对数字依据", "第三节（六份表核对到表名与行号）、7.9（复跑哈希、十类校验、负例与边界）"),
             ("下一步要什么", "第九节（九类数据字段）、12.2（需要企业确认的七件事）"),
             ("合规与分工", "第十一节（数据使用、AIGC 标识、影像与个人信息、原创与排他）、12.1 里程碑")]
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
                story.append(tbl)
                story.append(Spacer(1, 3))
        elif kind == "cap":
            prev = blocks[k - 1] if k else None
            if prev and prev[0] == "table":
                continue
            story.append(Paragraph(inline(b[1]), ST["cap"]))
        elif kind == "fig":
            key = b[1]
            cls = FIGS.get(key)
            if cls:
                story.append(Spacer(1, 4))
                story.append(cls(AVAIL_W))
                story.append(Spacer(1, 2))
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