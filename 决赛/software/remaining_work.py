# -*- coding: utf-8 -*-
"""决赛第 03 步｜剩余工时计算核心（可复用函数，不依赖界面与排程）。

只做一件事：把“待完成工序 + 剩余件数 + 剩余准备分钟 + 单件分钟”换算成
逐工序、逐工单的剩余工时，并区分“可完整估算”与“无法完整估算”。

口径
  工序剩余工时 = 剩余准备分钟 + 剩余件数 × 单件分钟
  工时单位统一为分钟，对外展示时再折算小时（÷60）。

边界
  * 缺失或无效的工时按“无法完整估算”处理，不按 0 计入；保留已知工序小计，
    只要有一道工序字段不齐，就不给出完整工单总工时；
  * 不把企业样例工时套到企业待跟产单，不把企业缺失工时当作 0；
  * 本模块不含界面、排程算法、产能结论。

接入示例（下一步产能分析）
--------------------------------------------------------------
    from remaining_work import OpInput, OrderInput, compute

    orders = [OrderInput(code="甲", ops=[
        OpInput(seq=1, name="车", remain_qty=40, setup_min=30, unit_min=8),
        OpInput(seq=2, name="铣", remain_qty=40, setup_min=45, unit_min=12),
    ])]
    res = compute(orders)
    res.orders[0].total_minutes      # 完整工单才有值，否则 None
    res.orders[0].known_minutes      # 已知工序小计，缺项时也能用
    res.summary()["无法完整估算工单"]
--------------------------------------------------------------
"""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

FORMULA = "工序剩余工时 = 剩余准备分钟 + 剩余件数 × 单件分钟"
UNIT = "分钟"

F_QTY, F_SETUP, F_UNIT = "剩余件数", "剩余准备分钟", "单件分钟"
FIELD_ORDER = (F_QTY, F_SETUP, F_UNIT)

# 结论
OK = "可估算"
INCOMPLETE = "无法完整估算"


@dataclass
class OpInput:
    """一道待完成工序的输入。准备时间必须是“剩余”准备分钟。"""

    seq: int
    name: str
    remain_qty: object
    setup_min: object
    unit_min: object


@dataclass
class OpWork:
    seq: int
    name: str
    remain_qty: object
    setup_min: object
    unit_min: object
    minutes: float | None = None
    state: str = OK
    missing: list = field(default_factory=list)   # [(字段, 原因)]

    @property
    def complete(self):
        return self.minutes is not None

    @property
    def hours(self):
        return None if self.minutes is None else round(self.minutes / 60.0, 2)

    def missing_fields(self):
        return [f for f, _ in self.missing]

    def explain(self):
        return "；".join("%s（%s）" % (f, why) for f, why in self.missing)


@dataclass
class OrderInput:
    code: str
    ops: list


@dataclass
class OrderWork:
    code: str
    ops: list

    @property
    def complete(self):
        return bool(self.ops) and all(o.complete for o in self.ops)

    @property
    def known_minutes(self):
        return round(sum(o.minutes for o in self.ops if o.complete), 4)

    @property
    def total_minutes(self):
        return self.known_minutes if self.complete else None

    @property
    def known_hours(self):
        return round(self.known_minutes / 60.0, 2)

    @property
    def total_hours(self):
        return None if self.total_minutes is None else round(self.total_minutes / 60.0, 2)

    @property
    def state(self):
        return OK if self.complete else INCOMPLETE

    def missing_ops(self):
        return [o for o in self.ops if not o.complete]

    def missing_fields(self):
        c = Counter()
        for o in self.missing_ops():
            c.update(o.missing_fields())
        return OrderedDict((f, c[f]) for f in FIELD_ORDER if c[f])

    def as_dict(self):
        return OrderedDict([
            ("order", self.code),
            ("state", self.state),
            ("op_count", len(self.ops)),
            ("known_minutes", self.known_minutes),
            ("known_hours", self.known_hours),
            ("total_minutes", self.total_minutes),
            ("total_hours", self.total_hours),
            ("missing_fields", self.missing_fields()),
            ("ops", [OrderedDict([
                ("seq", o.seq), ("op", o.name), ("remain_qty", o.remain_qty),
                ("setup_min", o.setup_min), ("unit_min", o.unit_min),
                ("minutes", None if o.minutes is None else round(o.minutes, 4)),
                ("hours", o.hours), ("state", o.state),
                ("missing", [OrderedDict([("field", f), ("reason", w)]) for f, w in o.missing]),
            ]) for o in self.ops]),
        ])


@dataclass
class Result:
    orders: list
    simulated: bool = True

    def all_ops(self):
        return [o for w in self.orders for o in w.ops]

    def complete_orders(self):
        return [w for w in self.orders if w.complete]

    def incomplete_orders(self):
        return [w for w in self.orders if not w.complete]

    def summary(self):
        ops = self.all_ops()
        miss = Counter()
        for o in ops:
            miss.update(o.missing_fields())
        return OrderedDict([
            ("口径", FORMULA),
            ("单位", UNIT),
            ("工单数", len(self.orders)),
            ("工序数", len(ops)),
            ("可完整估算工单", len(self.complete_orders())),
            ("无法完整估算工单", len(self.incomplete_orders())),
            ("可估算工序", sum(1 for o in ops if o.complete)),
            ("缺字段工序", sum(1 for o in ops if not o.complete)),
            ("已知工时合计（分钟）", round(sum(o.minutes for o in ops if o.complete), 4)),
            ("已知工时合计（小时）", round(sum(o.minutes for o in ops if o.complete) / 60.0, 2)),
            ("缺失字段分布", OrderedDict((f, miss[f]) for f in FIELD_ORDER if miss[f])),
        ])

    def check(self):
        """不变量：逐工序不重复；已知小计 = 各工单已知小计之和。"""
        seqs = [(w.code, o.seq) for w in self.orders for o in w.ops]
        assert len(seqs) == len(set(seqs)), "同一工单内工序序号重复"
        s = round(sum(w.known_minutes for w in self.orders), 4)
        t = round(sum(o.minutes for o in self.all_ops() if o.complete), 4)
        assert abs(s - t) < 1e-6, "工单小计之和 != 工序合计：%s != %s" % (s, t)
        for w in self.orders:
            assert (w.total_minutes is None) == (not w.complete), "不完整工单不得给出总工时"
        return True

    def to_json(self):
        return OrderedDict([
            ("meta", OrderedDict([
                ("step", "决赛第 03 步"),
                ("kind", "模拟案例" if self.simulated else "实算"),
                ("unit", UNIT),
                ("formula", FORMULA),
                ("generated_at", dt.datetime.now().strftime("%Y-%m-%d %H:%M")),
                ("note", "模拟数据，仅用于演示计算流程，不含企业编号/图号/客户信息"),
            ])),
            ("summary", self.summary()),
            ("orders", [w.as_dict() for w in self.orders]),
        ])


# ---------------------------------------------------------------- 校验与计算

def _num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _judge(seq, name, qty, setup, unit):
    """单道工序：字段齐全且非负才可估算，否则记明缺什么。"""
    miss = []
    for val, fname in ((qty, F_QTY), (setup, F_SETUP), (unit, F_UNIT)):
        if val is None or (isinstance(val, str) and not val.strip()):
            miss.append((fname, "缺失"))
        elif isinstance(val, bool) or not _num(val):
            miss.append((fname, "不是数值：%r" % (val,)))
        elif val < 0:
            miss.append((fname, "为负：%s" % val))
    if miss:
        return OpWork(seq=seq, name=name, remain_qty=qty, setup_min=setup, unit_min=unit,
                      minutes=None, state=INCOMPLETE, missing=miss)
    minutes = round(float(setup) + float(qty) * float(unit), 4)
    return OpWork(seq=seq, name=name, remain_qty=qty, setup_min=setup, unit_min=unit,
                  minutes=minutes, state=OK, missing=[])


def op_work(op: OpInput) -> OpWork:
    return _judge(op.seq, op.name, op.remain_qty, op.setup_min, op.unit_min)


def order_work(order: OrderInput) -> OrderWork:
    if not order.ops:
        return OrderWork(code=order.code, ops=[])
    ops = [op_work(o) for o in sorted(order.ops, key=lambda o: o.seq)]
    return OrderWork(code=order.code, ops=ops)


def compute(orders) -> Result:
    """orders: [OrderInput]。返回逐工序、逐工单剩余工时及汇总（含缺失说明）。"""
    res = Result(orders=[order_work(o) for o in orders])
    res.check()
    return res


# ---------------------------------------------------------------- 输出

def print_report(res: Result, out=None):
    w = out or print
    w("=" * 70)
    w("剩余工时计算 · 模拟案例（单位：分钟，数据为虚构）")
    w("=" * 70)
    w("公式：%s" % FORMULA)
    w("说明：准备时间输入必须是“剩余”准备分钟；缺失工时按“无法完整估算”处理，不按 0 计入。")
    w("")
    for ow in res.orders:
        w("工单 %s ｜ %d 道工序 ｜ %s" % (ow.code, len(ow.ops), ow.state))
        for o in ow.ops:
            if o.complete:
                w("  %d %-2s 剩余 %-4s 件  准备 %-4s + %-4s×%-3s = %8.2f 分钟"
                  % (o.seq, o.name, _fmt(o.remain_qty), _fmt(o.setup_min),
                     _fmt(o.remain_qty), _fmt(o.unit_min), o.minutes))
            else:
                w("  %d %-2s 剩余 %-4s 件  无法估算：%s"
                  % (o.seq, o.name, _fmt(o.remain_qty), o.explain()))
        if ow.complete:
            w("  → 合计 %8.2f 分钟 = %s 小时" % (ow.total_minutes, ow.total_hours))
        else:
            w("  → 已知小计 %8.2f 分钟（%s 小时）；缺：%s"
              % (ow.known_minutes, ow.known_hours,
                 "、".join("%s×%d" % (k, v) for k, v in ow.missing_fields().items())))
            w("  → 不给出完整工单总工时")
        w("")

    s = res.summary()
    w("-" * 70)
    w("匿名汇总")
    for k, v in s.items():
        if isinstance(v, dict):
            w("  %-18s %s" % (k, "；".join("%s %d" % (a, b) for a, b in v.items()) or "（无）"))
        else:
            w("  %-18s %s" % (k, v))

    bad = res.incomplete_orders()
    w("-" * 70)
    if not bad:
        w("无法估算项：无")
        return
    w("无法估算项（%d 个工单）" % len(bad))
    n = 0
    for ow in bad:
        for o in ow.missing_ops():
            n += 1
            w("  %2d) 工单 %s 第 %d 道 %s：缺 %s"
              % (n, ow.code, o.seq, o.name, o.explain()))


def _fmt(v):
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


def write_json(res: Result, path):
    payload = res.to_json()
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    return path


# ---------------------------------------------------------------- 模拟案例

def demo_orders():
    """两张虚构工单，各三道有先后顺序的工序；乙单第 2 道缺单件工时。"""
    return [
        OrderInput(code="甲", ops=[
            OpInput(seq=1, name="车", remain_qty=40, setup_min=30, unit_min=8),
            OpInput(seq=2, name="铣", remain_qty=40, setup_min=45, unit_min=12),
            OpInput(seq=3, name="钳", remain_qty=40, setup_min=10, unit_min=3),
        ]),
        OrderInput(code="乙", ops=[
            OpInput(seq=1, name="车", remain_qty=12, setup_min=20, unit_min=10),
            OpInput(seq=2, name="磨", remain_qty=12, setup_min=25, unit_min=None),
            OpInput(seq=3, name="检", remain_qty=12, setup_min=5, unit_min=2),
        ]),
    ]


def demo():
    res = compute(demo_orders())
    # 甲单应可完整估算：350 + 525 + 130 = 1005 分钟
    a = res.orders[0]
    assert a.complete and abs(a.total_minutes - 1005) < 1e-6, "甲单合计应为 1005 分钟"
    b = res.orders[1]
    assert not b.complete and b.total_minutes is None, "乙单缺工时，不得给出总工时"
    assert abs(b.known_minutes - (140 + 29)) < 1e-6, "乙单已知小计应为 169 分钟"
    assert b.missing_fields() == {F_UNIT: 1}, "乙单缺的应是单件分钟 1 处"
    return res


if __name__ == "__main__":
    r = demo()
    print_report(r)
