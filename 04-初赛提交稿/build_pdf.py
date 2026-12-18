# -*- coding: utf-8 -*-
"""把 03-初赛参赛初方案.md 排成 A4 中文 PDF（封面、目录、排程图、页眉页脚、页码）。

用法：python build_pdf.py
依赖：reportlab。字体取自本目录 fonts/（自 Windows 系统字体复制，仅用于本稿排版）。
"""
import os
import re
import sys

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.fonts import addMapping
from reportlab.platypus import (
    BaseDocTemplate, Flowable, Frame, KeepTogether, PageBreak, PageTemplate,
    Paragraph, Spacer, Table, TableStyle,
)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MD = os.path.join(ROOT, "03-初赛参赛初方案.md")
OUT = os.path.join(HERE, "WJ-2026-04-精密加工AI智能排产与进度管控系统-初赛参赛初方案.pdf")

NAVY = colors.HexColor("#172F45")
TEAL = colors.HexColor("#18685F")
AMBER = colors.HexColor("#B4762A")
GREY = colors.HexColor("#5B6B72")
LINEG = colors.HexColor("#C9D4D8")
ZEBRA = colors.HexColor("#F2F6F7")
LIGHT = colors.HexColor("#E9EFF0")
RED = colors.HexColor("#A8333C")
INK = colors.HexColor("#1B262B")

TITLE = "精密加工 AI 智能排产与进度管控系统"
SUBTITLE = "初赛参赛初方案"
CODE = "WJ-2026-04"
COMPANY = "成都一木乐业科技有限公司"

PAGE_W, PAGE_H = A4
LM = RM = 20 * mm
TM = 24 * mm
BM = 20 * mm
FRAME_W = PAGE_W - LM - RM
TOTAL_PAGES = {"n": 0}


# ---------------------------------------------------------------- 字体
def register_fonts():
    pdfmetrics.registerFont(TTFont("YH", os.path.join(HERE, "fonts", "msyh.ttc"), subfontIndex=0))
    pdfmetrics.registerFont(TTFont("YHBD", os.path.join(HERE, "fonts", "msyhbd.ttc"), subfontIndex=0))
    for b in (0, 1):
        addMapping("YH", 0, b, "YH")
        addMapping("YH", 1, b, "YHBD")
    pdfmetrics.registerFontFamily("YH", normal="YH", bold="YHBD", italic="YH", boldItalic="YHBD")


# ---------------------------------------------------------------- 样式
def styles():
    s = {}
    s["body"] = ParagraphStyle("body", fontName="YH", fontSize=9.8, leading=16.2,
                               alignment=TA_JUSTIFY, spaceAfter=5.2, textColor=INK, wordWrap="CJK")
    s["h1"] = ParagraphStyle("h1", fontName="YHBD", fontSize=13.2, leading=19, textColor=NAVY,
                             spaceBefore=13, spaceAfter=3.5, wordWrap="CJK", keepWithNext=1)
    s["h2"] = ParagraphStyle("h2", fontName="YHBD", fontSize=10.6, leading=16, textColor=TEAL,
                             spaceBefore=9, spaceAfter=3, wordWrap="CJK", keepWithNext=1)
    s["bullet"] = ParagraphStyle("bullet", parent=s["body"], leftIndent=13, bulletIndent=2, spaceAfter=3.2)
    s["cell"] = ParagraphStyle("cell", fontName="YH", fontSize=8.2, leading=11.6, wordWrap="CJK", textColor=INK)
    s["cellh"] = ParagraphStyle("cellh", fontName="YHBD", fontSize=8.3, leading=11.6,
                                wordWrap="CJK", textColor=colors.white)
    s["cellk"] = ParagraphStyle("cellk", fontName="YHBD", fontSize=8.3, leading=11.6,
                                wordWrap="CJK", textColor=NAVY)
    s["note"] = ParagraphStyle("note", parent=s["body"], fontSize=8.8, leading=14, textColor=GREY,
                               backColor=colors.HexColor("#F1F6F6"), borderColor=colors.HexColor("#B9CFD2"),
                               borderWidth=0.5, borderPadding=(5, 6, 5, 6), spaceBefore=4, spaceAfter=6)
    s["code"] = ParagraphStyle("code", fontName="YH", fontSize=8.4, leading=13.4,
                               textColor=colors.HexColor("#22343C"), backColor=colors.HexColor("#F4F7F8"),
                               borderColor=LINEG, borderWidth=0.5, borderPadding=(6, 7, 6, 7),
                               spaceBefore=4, spaceAfter=6, wordWrap="CJK")
    s["caption"] = ParagraphStyle("caption", parent=s["body"], fontSize=8.4, leading=12.5,
                                  textColor=GREY, alignment=TA_CENTER, spaceBefore=2, spaceAfter=7)
    s["toc"] = ParagraphStyle("toc", parent=s["body"], fontSize=9.6, leading=15)
    s["tocnum"] = ParagraphStyle("tocnum", parent=s["toc"], alignment=TA_RIGHT)
    return s


# ---------------------------------------------------------------- 行内标记
def inline(text):
    t = text.replace("<br/>", "\x01")
    t = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for mark, col in (("〔已实测〕", "#18685F"), ("〔拟实现〕", "#8A5A12"),
                      ("〔拟建〕", "#8A5A12"), ("〔待企业核对〕", "#7A3A42")):
        t = t.replace(mark, '<font color="%s"><b>%s</b></font>' % (col, mark))
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"`([^`]+)`", r'<font color="#8A5A12"><b>\1</b></font>', t)
    return t.replace("\x01", "<br/>")


def plain(text):
    return re.sub(r"\*\*|`", "", text)


# ---------------------------------------------------------------- Markdown 解析
def parse_md(path):
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    blocks, i, n = [], 0, len(lines)
    while i < n:
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        if s.startswith("```"):
            buf = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i].rstrip())
                i += 1
            i += 1
            blocks.append({"t": "code", "lines": buf})
            continue
        if s.startswith("---") and set(s) <= {"-"}:
            blocks.append({"t": "hr"})
            i += 1
            continue
        if s.startswith("|"):
            rows = []
            while i < n and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            blocks.append({"t": "table", "rows": rows})
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            blocks.append({"t": "h%d" % len(m.group(1)), "text": m.group(2).strip()})
            i += 1
            continue
        if s.startswith("> "):
            buf = []
            while i < n and lines[i].strip().startswith("> "):
                buf.append(lines[i].strip()[2:].strip())
                i += 1
            blocks.append({"t": "quote", "text": " ".join(buf)})
            continue
        m = re.match(r"^(\d+)\.\s+(.*)$", s)
        if m:
            buf = [m.group(2)]
            i += 1
            while i < n and lines[i].strip() and not re.match(r"^\d+\.\s+", lines[i].strip()) \
                    and not lines[i].strip().startswith(("|", "-", "#", ">", "```")):
                buf.append(lines[i].strip())
                i += 1
            blocks.append({"t": "ol", "n": m.group(1), "text": " ".join(buf)})
            continue
        if s.startswith("- "):
            buf = [s[2:]]
            i += 1
            while i < n and lines[i].strip() and not lines[i].strip().startswith(("- ", "|", "#", ">", "```")):
                buf.append(lines[i].strip())
                i += 1
            blocks.append({"t": "ul", "text": " ".join(buf)})
            continue
        buf = [s]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if not nxt or nxt.startswith(("|", "#", ">", "```", "- ")) or re.match(r"^\d+\.\s+", nxt):
                break
            buf.append(nxt)
            i += 1
        blocks.append({"t": "p", "text": " ".join(buf)})
    return blocks


# ---------------------------------------------------------------- 表格
PAD = 4.2 * 2


def build_table(rows, st, avail, compact=False):
    ncol = max(len(r) for r in rows)
    norm = [r + [""] * (ncol - len(r)) for r in rows]
    need, opt = [], []
    for c in range(ncol):
        h = pdfmetrics.stringWidth(plain(norm[0][c]), "YHBD", 8.3) + PAD
        m = max(pdfmetrics.stringWidth(plain(r[c]), "YH", 8.2) for r in norm[1:]) + PAD if len(norm) > 1 else h
        need.append(max(11 * mm, h))
        opt.append(min(max(need[-1], m), avail * 0.30))
    if sum(need) > avail:
        k = avail / sum(need)
        widths = [w * k for w in need]
    else:
        spare = avail - sum(need)
        grow = [o - n for o, n in zip(opt, need)]
        tot = sum(grow) or 1.0
        widths = [n + spare * g / tot for n, g in zip(need, grow)]
    k = avail / sum(widths)
    widths = [w * k for w in widths]
    data = []
    for ri, r in enumerate(norm):
        style = st["cellh"] if ri == 0 else st["cell"]
        data.append([Paragraph(inline(c), style) for c in r])
    t = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    vp = 2.6 if compact else 3.4
    cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, LINEG),
        ("TOPPADDING", (0, 0), (-1, -1), vp),
        ("BOTTOMPADDING", (0, 0), (-1, -1), vp),
        ("LEFTPADDING", (0, 0), (-1, -1), PAD / 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), PAD / 2),
    ]
    for ri in range(1, len(norm)):
        if ri % 2 == 0:
            cmds.append(("BACKGROUND", (0, ri), (-1, ri), ZEBRA))
    t.setStyle(TableStyle(cmds))
    return t


# ---------------------------------------------------------------- 排程图
class Timeline(Flowable):
    """A/B 两策在 M1（铣床）上的落位，同一时间轴；图下标注整单交付时刻。"""

    H = 124 * mm
    X0 = 30 * mm

    def __init__(self, width=FRAME_W):
        Flowable.__init__(self)
        self.width = width
        self.height = self.H

    def wrap(self, availWidth, availHeight):
        return (self.width, self.height)

    def _mx(self, t):
        return self.X0 + t / 310.0 * (self.width - self.X0 - 5 * mm)

    def draw(self):
        c = self.canv
        W = self.width
        c.saveState()
        c.setStrokeColor(LINEG)
        c.setFillColor(colors.white)
        c.setLineWidth(0.7)
        c.roundRect(0, 0, W, self.height, 2 * mm, stroke=1, fill=1)

        panels = [
            dict(tag="A", head=118 * mm, label="A｜固定原有五道工序，只给 U 找空档（对照）",
                 track=92 * mm, ticks=86 * mm, deliv=81 * mm, col=GREY,
                 bars=[(40, 160, "J1 铣 120′", colors.HexColor("#D7E0E3"), True),
                       (160, 220, "J2 铣 60′", AMBER, False),
                       (220, 250, "U 30′", TEAL, False)],
                 marks=[(180, "J1 交付 11:00", 0), (270, "J2 交付 12:30", 0), (275, "U 交付 12:35", -4.4)]),
            dict(tag="B", head=72 * mm, label="B｜冻结在制、重排其余（选中）",
                 track=46 * mm, ticks=40 * mm, deliv=35 * mm, col=NAVY,
                 bars=[(40, 160, "J1 铣 120′", colors.HexColor("#D7E0E3"), True),
                       (160, 190, "U 30′", TEAL, False),
                       (190, 250, "J2 铣 60′", AMBER, False)],
                 marks=[(180, "J1 交付 11:00", 0), (215, "U 交付 11:35", 0), (300, "J2 交付 13:00", 0)]),
        ]

        for p in panels:
            base = p["track"]
            h = 6.2 * mm
            c.setFillColor(p["col"])
            c.setFont("YHBD", 8.2)
            c.drawString(6 * mm, p["head"], p["label"])
            c.setFillColor(colors.HexColor("#4A5B62"))
            c.setFont("YH", 7.0)
            c.drawString(6 * mm, p["head"] - 5.0 * mm, "M1 铣床 / P2 铣工")

            # 轨道与刻度
            c.setStrokeColor(colors.HexColor("#AFC0C6"))
            c.setLineWidth(0.5)
            c.line(self._mx(0), base, self._mx(300), base)
            c.setFont("YH", 6.4)
            for t in range(0, 301, 30):
                x = self._mx(t)
                c.setStrokeColor(colors.HexColor("#E2EAEC"))
                c.setLineWidth(0.3)
                c.line(x, base, x, base + h + 1.0 * mm)
                if t % 60 == 0:
                    c.setFillColor(GREY)
                    c.drawCentredString(x, p["ticks"], "%02d:00" % (8 + t // 60))

            # 工序条
            for t0, t1, text, fill, frozen in p["bars"]:
                x0, x1 = self._mx(t0), self._mx(t1)
                w = max(x1 - x0, 1.4 * mm)
                c.setFillColor(fill)
                c.setStrokeColor(colors.white)
                c.setLineWidth(0.7)
                c.rect(x0, base, w, h, stroke=1, fill=1)
                if frozen:
                    c.saveState()
                    path = c.beginPath()
                    path.rect(x0, base, w, h)
                    c.clipPath(path, stroke=0, fill=0)
                    c.setStrokeColor(colors.HexColor("#A9BAC0"))
                    c.setLineWidth(0.7)
                    xx = x0 - h
                    while xx < x1 + h:
                        c.line(xx, base, xx + h, base + h)
                        xx += 2.4 * mm
                    c.restoreState()
                c.setFillColor(colors.HexColor("#2B3B42") if frozen else colors.white)
                c.setFont("YHBD", 6.5)
                c.drawCentredString((x0 + x1) / 2.0, base + h / 2.0 - 2.2, text)

            # 整单交付行
            c.setStrokeColor(colors.HexColor("#DCE5E8"))
            c.setLineWidth(0.4)
            c.line(self._mx(0), p["deliv"], self._mx(300), p["deliv"])
            c.setFont("YH", 6.2)
            for t, text, dy in p["marks"]:
                x = self._mx(t)
                c.setFillColor(RED)
                tri = c.beginPath()
                tri.moveTo(x, p["deliv"])
                tri.lineTo(x - 1.3 * mm, p["deliv"] - 2.2 * mm)
                tri.lineTo(x + 1.3 * mm, p["deliv"] - 2.2 * mm)
                tri.close()
                c.drawPath(tri, stroke=0, fill=1)
                c.drawCentredString(x, p["deliv"] - 5.4 * mm + dy * mm, text)

        # 事件竖线
        for t, tag, col in ((120, "10:00", AMBER), (160, "10:40", RED)):
            x = self._mx(t)
            c.setStrokeColor(col)
            c.setLineWidth(0.9)
            c.setDash(2, 2)
            c.line(x, 24 * mm, x, 104 * mm)
            c.setDash()
            c.setFillColor(col)
            tri = c.beginPath()
            tri.moveTo(x, 24 * mm)
            tri.lineTo(x - 1.2 * mm, 22.4 * mm)
            tri.lineTo(x + 1.2 * mm, 22.4 * mm)
            tri.close()
            c.drawPath(tri, stroke=0, fill=1)
            c.setFont("YHBD", 6.4)
            c.drawCentredString(x, 18.6 * mm, tag)

        # 图注
        c.setFillColor(GREY)
        c.setFont("YH", 6.6)
        c.drawString(6 * mm, 12.4 * mm, "斜纹＝10:00 事件时刻已在制、不可中断（冻结）；实心＝本次排程落位；红三角＝该订单整单交付时刻（末道工序完工）。")
        c.drawString(6 * mm, 8.4 * mm, "竖向虚线：左 10:00＝急单到达时刻；右 10:40＝在制释放时刻。图下「订单完工对照」区分铣削结束与整单交付。")
        c.drawString(6 * mm, 4.4 * mm, "合成数据：3 张工单（J1、J2、U）、M1 单台铣床＋唯一铣工 P2；单班 08:00—16:00，480 分钟；工序不可中断、不可跨班。")
        c.restoreState()


# ---------------------------------------------------------------- 流程图
class Pipeline(Flowable):
    def __init__(self, width=FRAME_W):
        Flowable.__init__(self)
        self.width = width
        self.height = 30 * mm

    def wrap(self, availWidth, availHeight):
        return (self.width, self.height)

    def draw(self):
        c = self.canv
        steps = ["① 数据接入", "② 输入校验", "③ 约束建模", "④ 候选排程",
                 "⑤ 自动比较", "⑥ 下发与报工", "⑦ 差量留痕"]
        gap = 6.0 * mm
        box_w = (self.width - 10 * mm - gap * 6) / 7.0
        h = 10.5 * mm
        y = self.height - 14 * mm
        c.saveState()
        for i, name in enumerate(steps):
            x = 5 * mm + i * (box_w + gap)
            c.setFillColor(colors.HexColor("#EDF3F4"))
            c.setStrokeColor(TEAL)
            c.setLineWidth(0.6)
            c.roundRect(x, y, box_w, h, 1.5 * mm, stroke=1, fill=1)
            c.setFillColor(NAVY)
            c.setFont("YHBD", 6.9)
            c.drawCentredString(x + box_w / 2.0, y + h / 2.0 - 2.1, name)
            if i < 6:
                ax = x + box_w + 0.8 * mm
                c.setStrokeColor(colors.HexColor("#8AA3A9"))
                c.setLineWidth(0.8)
                c.line(ax, y + h / 2.0, ax + gap - 1.9 * mm, y + h / 2.0)
                c.setFillColor(colors.HexColor("#8AA3A9"))
                p = c.beginPath()
                p.moveTo(ax + gap - 1.5 * mm, y + h / 2.0)
                p.lineTo(ax + gap - 2.9 * mm, y + h / 2.0 + 1.0 * mm)
                p.lineTo(ax + gap - 2.9 * mm, y + h / 2.0 - 1.0 * mm)
                p.close()
                c.drawPath(p, stroke=0, fill=1)
        lastx = 5 * mm + 6 * (box_w + gap) + box_w / 2.0
        firstx = 5 * mm + box_w / 2.0
        yb = 5.5 * mm
        c.setStrokeColor(AMBER)
        c.setDash(2.4, 1.8)
        c.setLineWidth(0.8)
        c.line(lastx, y, lastx, yb)
        c.line(lastx, yb, firstx, yb)
        c.line(firstx, yb, firstx, y - 1.0 * mm)
        c.setDash()
        c.setFillColor(AMBER)
        p = c.beginPath()
        p.moveTo(firstx, y - 0.4 * mm)
        p.lineTo(firstx - 1.1 * mm, y - 2.0 * mm)
        p.lineTo(firstx + 1.1 * mm, y - 2.0 * mm)
        p.close()
        c.drawPath(p, stroke=0, fill=1)
        c.setFont("YH", 6.9)
        c.drawCentredString(self.width / 2.0, yb + 1.2 * mm, "事件触发重排：冻结在制 → 重算未来 → 差量 → 留痕")
        c.restoreState()


# ---------------------------------------------------------------- 页码记录
class Note(Flowable):
    def __init__(self, key, store):
        Flowable.__init__(self)
        self.key = key
        self.store = store

    def wrap(self, *a):
        return (0, 0)

    def draw(self):
        self.store.setdefault(self.key, self.canv.getPageNumber())


# ---------------------------------------------------------------- 页面装饰
def decorate(canv, doc):
    canv.saveState()
    if doc.page > 1:
        canv.setStrokeColor(colors.HexColor("#D5E0E3"))
        canv.setLineWidth(0.6)
        canv.line(LM, PAGE_H - 15 * mm, PAGE_W - RM, PAGE_H - 15 * mm)
        canv.setFont("YH", 7.4)
        canv.setFillColor(GREY)
        canv.drawString(LM, PAGE_H - 12.6 * mm, "%s　%s" % (CODE, TITLE))
        canv.drawRightString(PAGE_W - RM, PAGE_H - 12.6 * mm, SUBTITLE)
        canv.line(LM, 15.5 * mm, PAGE_W - RM, 15.5 * mm)
        canv.drawString(LM, 11 * mm, "合成数据；实验指标来自 results.json")
        total = TOTAL_PAGES.get("n") or doc.page
        canv.drawRightString(PAGE_W - RM, 11 * mm, "第 %d 页 / 共 %d 页" % (doc.page, total))
    canv.restoreState()


def box(paragraphs, width, fill="#F1F6F6", edge="#B9CFD2", bar=TEAL):
    t = Table([[paragraphs]], colWidths=[width])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(fill)),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor(edge)),
        ("LINEBEFORE", (0, 0), (0, -1), 2.2, bar),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return t


# ---------------------------------------------------------------- 组装
def build(toc_pages=None, collect=False):
    st = styles()
    blocks = parse_md(MD)
    info, body_start = {}, 0
    for idx, b in enumerate(blocks):
        if b["t"] == "table" and not info:
            for row in b["rows"]:
                if len(row) >= 2:
                    info[row[0]] = row[1]
            continue
        if b["t"] == "h2":
            body_start = idx
            break
    body = blocks[body_start:]
    store, story = {}, []

    # ---- 封面
    story.append(Spacer(1, 14 * mm))
    story.append(Paragraph('<font color="#18685F" size="9.4"><b>榜题参赛作品　%s</b></font>' % CODE,
                           ParagraphStyle("c1", fontName="YH", leading=14)))
    story.append(Spacer(1, 3 * mm))
    rule = Table([[""]], colWidths=[FRAME_W], rowHeights=[1.6])
    rule.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NAVY)]))
    story.append(rule)
    story.append(Spacer(1, 15 * mm))
    story.append(Paragraph(TITLE, ParagraphStyle("ct", fontName="YHBD", fontSize=25, leading=34,
                                                 textColor=NAVY, wordWrap="CJK")))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph("班中决策支持：急单插进来，谁受影响、影响多少、这个代价能不能认",
                           ParagraphStyle("cs", fontName="YH", fontSize=11.4, leading=18,
                                          textColor=TEAL, wordWrap="CJK")))
    story.append(Spacer(1, 7 * mm))
    story.append(Paragraph("榜题编号 %s　｜　发榜企业 %s　｜　命题类别 智能体／工具类" % (CODE, COMPANY),
                           ParagraphStyle("cm", fontName="YH", fontSize=9.2, leading=15,
                                          textColor=GREY, wordWrap="CJK")))
    story.append(Spacer(1, 12 * mm))
    story.append(box(Paragraph(
        '<font color="#172F45"><b>一个核心决策</b></font><br/>'
        '急单 10:00 到达时，唯一铣床与唯一铣工都在做在制工序。<br/>'
        '系统给出的做法是：<b>冻结在制、只重排未来</b>，<br/>'
        '并把"原计划完全不动"作为一个候选，一起比较。<br/>'
        '结果：急单提前 <b>60 分钟</b>开工，仍晚交 <b>35 分钟</b>（这是物理下限）。<br/>'
        '代价：J2 两道工序各后移 <b>30 分钟</b>，本例全部工单完工晚 <b>25 分钟</b>。<br/>'
        '换来：加权延期由 <b>480</b> 降到 <b>300</b> 加权分钟。',
        ParagraphStyle("cc", fontName="YH", fontSize=9.6, leading=16.4, textColor=INK, wordWrap="CJK")),
        FRAME_W))
    story.append(Spacer(1, 12 * mm))

    rows = [
        ("榜题编号", CODE),
        ("发榜企业", COMPANY),
        ("命题类别", "智能体／工具类（AI＋生产制造、AI＋管理办公）"),
        ("团队形式", plain(info.get("团队", ""))),
        ("提交口径", "按赛题第 6 页“（三）初赛作品提交”，2026 年 12 月 22 日之前提交"),
        ("数据说明", "本轮使用合成数据，实际数据核对拟在企业授权范围内开展"),
    ]
    data = [[Paragraph(inline(k), st["cellk"]), Paragraph(inline(v), st["cell"])] for k, v in rows]
    t = Table(data, colWidths=[24 * mm, FRAME_W - 24 * mm], hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), LIGHT),
        ("GRID", (0, 0), (-1, -1), 0.4, LINEG),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4.2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.2),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t)
    story.append(Spacer(1, 52 * mm))
    foot = Table([[""]], colWidths=[FRAME_W], rowHeights=[0.8])
    foot.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#C9D8DB"))]))
    story.append(foot)
    story.append(Spacer(1, 3.2 * mm))
    story.append(Paragraph(
        "本稿为初赛书面评审用稿。本轮使用合成数据，实际数据核对拟在企业授权范围内开展；实验指标来自 results.json。",
        ParagraphStyle("cf", fontName="YH", fontSize=8.2, leading=13, textColor=GREY, wordWrap="CJK")))
    story.append(Paragraph(
        "精密加工 AI 智能排产与进度管控系统　｜　榜题编号 WJ-2026-04　｜　2026 年 12 月",
        ParagraphStyle("cf2", fontName="YH", fontSize=8.2, leading=13, textColor=GREY, wordWrap="CJK")))
    story.append(PageBreak())

    # ---- 目录
    heads = [b["text"] for b in body if b["t"] == "h2"]
    story.append(Paragraph("目　录", ParagraphStyle("toch", fontName="YHBD", fontSize=13.2,
                                                   leading=20, textColor=NAVY, spaceAfter=8)))
    toc_rows = []
    for h in heads:
        page = str(toc_pages[h]) if toc_pages and h in toc_pages else "—"
        toc_rows.append([Paragraph(inline(h), st["toc"]), Paragraph(page, st["tocnum"])])
    tt = Table(toc_rows, colWidths=[FRAME_W - 18 * mm, 14 * mm], hAlign="LEFT")
    tt.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ("LINEBELOW", (0, 0), (-1, -2), 0.3, colors.HexColor("#DCE5E8")),
        ("TOPPADDING", (0, 0), (-1, -1), 3.6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.6),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
    ]))
    story.append(tt)
    story.append(Spacer(1, 9 * mm))
    story.append(Paragraph("急单插入的代价", ParagraphStyle("kk", fontName="YHBD", fontSize=10.6,
                                                       leading=16, textColor=TEAL, spaceAfter=4)))
    kk = [
        ["急单开工", "11:40", "10:40", "提前 60 分钟（开工时刻）"],
        ["急单延期", "95 分钟", "35 分钟", "剩下的 35 分钟是物理下限，不是策略改进空间"],
        ["加权延期", "480", "300", "300＝35×4（急单）＋80×2（J2）"],
        ["原有工序变动", "0 道", "2 道", "J2 铣 10:40→11:10、J2 车 11:40→12:10"],
        ["本例全部工单完工", "12:35", "13:00", "比保留原计划晚 25 分钟、比无急单基准 12:30 晚 30 分钟"],
        ["准时单数", "1/3", "1/3", "同一指标看不出差别，须看加权延期与变动数"],
    ]
    kt = Table([[Paragraph(inline(c), st["cellh" if i == 0 else "cell"]) for c in row]
                for i, row in enumerate([["指标", "A 固定原计划", "B 冻结重排（选中）", "读法"]] + kk)],
               colWidths=[32 * mm, 24 * mm, 34 * mm, FRAME_W - 90 * mm], repeatRows=1, hAlign="LEFT")
    kt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.4, LINEG),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BACKGROUND", (0, 1), (0, -1), LIGHT),
        ("TOPPADDING", (0, 0), (-1, -1), 3.4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4.2),
    ]))
    story.append(kt)
    story.append(Spacer(1, 8 * mm))
    story.append(Paragraph("实验输入概要（合成数据）", ParagraphStyle("kk2", fontName="YHBD", fontSize=10.6,
                                                             leading=16, textColor=TEAL, spaceAfter=4)))
    inp = [
        ("设备", "车床 L1、L2；铣床 M1；检验台 Q1（共 3 台机床＋1 个检验台）"),
        ("人员", "P1 车｜P2 车＋铣（唯一铣工）｜P3 检（3 名）"),
        ("班次", "单班 08:00—16:00，480 分钟；工序不可中断、不可跨班"),
        ("订单", "J1 交期 13:00、权重 1；J2 交期 11:40、权重 2；U（急单）10:00 到达、交期 11:00、权重 4"),
    ]
    it = Table([[Paragraph(inline(k), st["cellk"]), Paragraph(inline(v), st["cell"])] for k, v in inp],
               colWidths=[22 * mm, FRAME_W - 22 * mm], hAlign="LEFT")
    it.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), LIGHT),
        ("GRID", (0, 0), (-1, -1), 0.4, LINEG),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
        ("LEFTPADDING", (0, 0), (-1, -1), 4.6),
    ]))
    story.append(it)
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(
        "阅读提示：本稿所称“已实测”指该结论可由 results.json 的字段或 experiment.py 的入口函数核对；"
        "“拟实现”指方案已定、代码尚未编写；“待企业核对”指需在入企感知阶段用企业真实口径确认。全部实验数据为合成数据。",
        st["note"]))
    story.append(PageBreak())

    # ---- 正文
    appx = False

    def flows_of(b, appx):
        """把一个 block 变成 flowable 列表（不含 h2 章节标题）。"""
        t_ = b["t"]
        if t_ in ("h3", "h4"):
            return [Paragraph(inline(b["text"]), st["h2"])]
        if t_ == "p":
            if b["text"].strip() == "\\newpage":
                return [PageBreak()]
            return [Paragraph(inline(b["text"]), st["body"])]
        if t_ == "ul":
            return [Paragraph(inline(b["text"]), st["bullet"], bulletText="•")]
        if t_ == "ol":
            return [Paragraph(inline(b["text"]), st["bullet"], bulletText="%s." % b["n"])]
        if t_ == "hr":
            return [Spacer(1, 3 * mm)]
        if t_ == "quote":
            if b["text"].startswith("图 1"):
                return [KeepTogether([
                    Timeline(),
                    Paragraph("图 1　M1 铣床上 J1、U、J2 的落位（A／B 同一时间轴）与整单交付时刻。合成数据。",
                              st["caption"])])]
            return [Paragraph(inline(b["text"]), st["note"])]
        if t_ == "code":
            if any("① 数据接入" in ln for ln in b["lines"]):
                return [Pipeline()]
            html = "<br/>".join(inline(ln).replace(" ", "&nbsp;") for ln in b["lines"]) or "&nbsp;"
            return [Paragraph(html, st["code"])]
        if t_ == "table":
            tb = build_table(b["rows"], st, FRAME_W, compact=appx)
            gap = Spacer(1, 2.4 * mm if appx else 4.5 * mm)
            if len(b["rows"]) <= 14:
                return [KeepTogether([tb, gap])]
            return [tb, gap]
        return []

    i2 = 0
    n_block = len(body)
    while i2 < n_block:
        b = body[i2]
        t_ = b["t"]
        if t_ == "h2":
            if b["text"].startswith("附录"):
                appx = True
            head_flows = [Paragraph(inline(b["text"]), st["h1"])]
            if collect:
                head_flows.append(Note(b["text"], store))
            rule = Table([[""]], colWidths=[FRAME_W], rowHeights=[1.2])
            rule.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#C9D8DB"))]))
            head_flows += [rule, Spacer(1, 2.6 * mm if appx else 3.4 * mm)]
            # 把紧跟的小标题/表一起绑定，避免章节标题孤悬页底
            step = 1
            if i2 + 1 < n_block and body[i2 + 1]["t"] in ("h3", "h4"):
                head_flows += flows_of(body[i2 + 1], appx)
                step = 2
                if (i2 + 2 < n_block and body[i2 + 2]["t"] == "table"
                        and len(body[i2 + 2]["rows"]) <= 14):
                    inner = flows_of(body[i2 + 2], appx)
                    for f in inner:
                        head_flows.extend(f._content if isinstance(f, KeepTogether) else [f])
                    step = 3
            if step > 1 or len(head_flows) > 4:
                story.append(KeepTogether(head_flows))
            else:
                story.extend(head_flows)
            i2 += step
            continue
        # 小标题与其后紧跟的表/代码/图绑定，避免标题落在页底
        is_bold_head = (t_ == "p" and len(b["text"]) <= 48
                        and b["text"].startswith("**") and "**" in b["text"][2:])
        if (t_ in ("h3", "h4") or is_bold_head) and i2 + 1 < n_block:
            nxt = body[i2 + 1]
            stays = nxt["t"] in ("table", "code") or (nxt["t"] == "quote" and nxt["text"].startswith("图 1"))
            if stays:
                head = Paragraph(inline(b["text"]), st["h2"] if t_ != "p" else st["body"])
                nxt_flows = flows_of(nxt, appx)
                if nxt["t"] == "table" and len(nxt["rows"]) > 14:
                    story.append(head)
                    story.extend(nxt_flows)
                else:
                    inner = []
                    for f in nxt_flows:
                        inner.extend(f._content if isinstance(f, KeepTogether) else [f])
                    story.append(KeepTogether([head] + inner))
                i2 += 2
                continue
        story.extend(flows_of(b, appx))
        i2 += 1

    doc = BaseDocTemplate(OUT, pagesize=A4, leftMargin=LM, rightMargin=RM,
                          topMargin=TM, bottomMargin=BM,
                          title="%s｜%s" % (CODE, TITLE), author="参赛团队", subject=SUBTITLE)
    frame = Frame(LM, BM, FRAME_W, PAGE_H - TM - BM, id="body",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="main", frames=[frame], onPage=decorate)])
    doc.build(story)
    return doc.page, store


def main():
    register_fonts()
    n1, store = build(None, collect=True)
    TOTAL_PAGES["n"] = n1
    pages = {k: v for k, v in store.items()}
    n2, _ = build(pages, collect=False)
    TOTAL_PAGES["n"] = n2
    if n2 != n1:
        n3, _ = build(pages, collect=False)
        TOTAL_PAGES["n"] = n3
    import pypdf
    r = pypdf.PdfReader(OUT)
    print("总页数:", len(r.pages))
    print("文件:", OUT)
    for k in [h for h in pages]:
        print("  p%-3d %s" % (pages[k], k))


if __name__ == "__main__":
    sys.exit(main())
