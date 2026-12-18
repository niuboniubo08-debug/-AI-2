# ---------------------------------------------------------------- 图 1：行分层漏斗
FUNNEL_SEG = {
    "row0": [("数据区 2751 行", 2751, NAVY, colors.white)],
    "row1": [("明细 2370", 2370, TEAL, colors.white), ("订单层 354", 354, GREY, colors.white),
             ("待核 26", 26, AMBER, colors.white), ("无法识别 1", 1, RED, colors.white)],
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
    BH, LEG, GAP, LABW = 20, 13, 22, 62

    def __init__(self, width):
        Chart.__init__(self, width, 2 * (self.BH + self.LEG) + self.GAP + 22)

    def paint(self, c):
        w = self.width - self.LABW - 2
        for i, (name, segs, total) in enumerate(DATE_ROWS):
            y = self.height - 18 - self.BH - i * (self.BH + self.LEG + self.GAP)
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
        txt(c, 0, 0, "口径：AE 要求交期与 N 已报计划交付日期逐行比较；J 实际交付日期样表全空", 6.6, GREY)


