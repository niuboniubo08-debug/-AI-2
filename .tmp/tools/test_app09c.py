# -*- coding: utf-8 -*-
"""决赛第 09c 步 AppTest 实测：一级导航、资源汇总、筛选、缺口与 09b 状态保留。"""

import sys
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")

import streamlit as st
from streamlit.testing.v1 import AppTest

import resource_data as rd
import resource_page as rp

# 截获原生柱状图数据（确认图表随筛选同步）
CHARTS = []
_orig_bar_chart = st.bar_chart


def spy_bar_chart(data=None, *args, **kwargs):
    CHARTS.append(data.copy() if hasattr(data, "copy") else data)
    return _orig_bar_chart(data, *args, **kwargs)


st.bar_chart = spy_bar_chart

MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SAMPLE = ROOT / "数据" / "生产在制总表参考.xlsx"


def no_exc(at, tag):
    assert not at.exception, f"{tag}: 未预期异常 {[e.value for e in at.exception]}"


def btn(at, key):
    return next(b for b in at.button if b.key == key)


def sb(at, key):
    return next(s for s in at.selectbox if s.key == key)


def metrics(tab):
    return [(m.label, m.value) for m in tab.metric]


def md(tab, needle):
    vals = [m.value for m in tab.markdown]
    if isinstance(needle, str):
        return any(needle in v for v in vals)
    return vals


def all_text(tab):
    out = []
    for attr in ("markdown", "caption", "info", "error", "warning", "success"):
        out += [str(getattr(e, "value", "")) for e in getattr(tab, attr, [])]
    out += [f"{m.label}={m.value}" for m in tab.metric]
    for d in tab.dataframe:
        out.append(d.value.to_string())
    for s in tab.selectbox:
        out += [str(o) for o in s.options]
    return "\n".join(out)


def eq_metrics(tab):
    return metrics(tab)[:4]


def pe_metrics(tab):
    return metrics(tab)[4:9]


def chart_map():
    df = CHARTS[-1]
    return OrderedDict((str(a), float(b)) for a, b in zip(df["车间"], df["台数"]))


def norm_records(df):
    """NaN 归一成 None，便于比较两次渲染结果。"""
    import math
    out = []
    for r in df.to_dict("records"):
        out.append({k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in r.items()})
    return out


# ============ A. 首屏结构
at = AppTest.from_file(str(HERE / "app.py"), default_timeout=300)
at.run()
no_exc(at, "首屏")
assert len(at.tabs) == 3, len(at.tabs)
t0, t1 = at.tabs[0], at.tabs[1]
assert any("尚未载入数据" in i.value for i in t0.info), [i.value for i in t0.info]
assert any("尚" in i.value and "读取" in i.value for i in t1.info), [i.value for i in t1.info]
assert len(t1.metric) == 0 and len(t1.dataframe) == 0 and len(CHARTS) == 0
assert btn(at, "btn_sample") is not None and btn(at, "res_load_btn") is not None
print("A 首屏：2 个一级标签页（默认在制）；在制未导入也可使用资源页入口  [PASS]")

# ============ B. 读取资源资料
btn(at, "res_load_btn").click().run()
no_exc(at, "读取资源资料")
t0, t1 = at.tabs[0], at.tabs[1]
assert eq_metrics(t1) == [
    ("设备记录数", "30 条"), ("数量合计", "34 台"), ("设备类别数", "15 类"), ("数量待核", "0 条")], eq_metrics(t1)
assert pe_metrics(t1) == [
    ("当前人数", "32 人"), ("高级", "14 人"), ("中级", "12 人"),
    ("初级", "6 人"), ("待核", "0 人")], pe_metrics(t1)
assert any("含多个设备编号的记录 4 条" in m.value for m in t1.markdown) or any(
    "多个设备编号的记录 4 条" in c.value for c in t1.caption)
eq_df, pe_df = t1.dataframe[0].value, t1.dataframe[1].value
assert list(eq_df.columns) == ["车间", "设备类别", "记录数", "台数"], list(eq_df.columns)
assert list(pe_df.columns) == ["部门", "工种", "高级", "中级", "初级", "合计"], list(pe_df.columns)
assert int(eq_df["记录数"].sum()) == 30 and int(eq_df["台数"].sum()) == 34
assert int(pe_df["合计"].sum()) == 32 and int(pe_df["高级"].sum()) == 14
assert CHARTS, "未调用原生图表"
assert chart_map() == OrderedDict([
    ("空天车间", 9.0), ("精工车间", 9.0), ("车铣车间", 9.0), ("钳工", 7.0)]), chart_map()

# 缺口与未提供信息
assert any("行程范围 4 条" in v and "备注 2 条" in v for v in md(t1, None) if isinstance(v, str)), md(t1, None)
assert any("从业年限 9 条" in v for v in md(t1, None) if isinstance(v, str))
for item in rd.NOT_PROVIDED:
    assert any(item in v for v in md(t1, None)), item
assert any("技能等级只表示企业登记的技能水平" in v for v in md(t1, None))

# 匿名检查：设备编号与人员姓名不得进入页面文本/表格/图表
equip, _ = rd.read_equipment(str(ROOT / "数据" / "主要设备清单-YM2612.xls"))
people, _ = rd.read_personnel(str(ROOT / "数据" / "现有人员技能等级划分.xlsx"))
codes = [e.code for e in equip if e.code]
names = [p.name for p in people if p.name]
assert codes and names
blob = all_text(t1) + "\n".join(str(c) for c in CHARTS[-1].to_dict("records"))
assert not any(c in blob for c in codes), "设备编号进入页面"
assert not any(n in blob for n in names), "人员姓名进入页面"
print("B 读取资源资料：设备 30/34/15/0、人员 32/14/12/6/0，图表与汇总一致，页面无姓名/设备编号  [PASS]")

# ============ C. 设备筛选
sb(at, "res_f_eq_workshop").set_value("车铣车间").run()
no_exc(at, "设备车间筛选")
t1 = at.tabs[1]
assert eq_metrics(t1) == [
    ("设备记录数", "6 条"), ("数量合计", "9 台"), ("设备类别数", "2 类"), ("数量待核", "0 条")], eq_metrics(t1)
assert chart_map() == OrderedDict([("车铣车间", 9.0)]), chart_map()
assert set(t1.dataframe[0].value["车间"]) == {"车铣车间"}

sb(at, "res_f_eq_category").set_value("排刀车").run()
no_exc(at, "设备类别筛选")
t1 = at.tabs[1]
assert eq_metrics(t1) == [
    ("设备记录数", "3 条"), ("数量合计", "5 台"), ("设备类别数", "1 类"), ("数量待核", "0 条")], eq_metrics(t1)
assert chart_map() == OrderedDict([("车铣车间", 5.0)]), chart_map()
row = t1.dataframe[0].value.to_dict("records")
assert row == [{"车间": "车铣车间", "设备类别": "排刀车", "记录数": 3, "台数": 5.0}], row

btn(at, "res_reset_eq").click().run()
no_exc(at, "设备恢复全部")
t1 = at.tabs[1]
assert eq_metrics(t1)[0] == ("设备记录数", "30 条") and eq_metrics(t1)[1] == ("数量合计", "34 台")
assert sb(at, "res_f_eq_workshop").value == "全部" and sb(at, "res_f_eq_category").value == "全部"
assert len(CHARTS) and chart_map() == OrderedDict([
    ("空天车间", 9.0), ("精工车间", 9.0), ("车铣车间", 9.0), ("钳工", 7.0)])
print("C 设备筛选：车铣车间 6 条/9 台 → 排刀车 3 条/5 台，图表与汇总同步；恢复全部  [PASS]")

# ============ D. 人员筛选
sb(at, "res_f_pe_dept").set_value("精工车间").run()
no_exc(at, "人员部门筛选")
sb(at, "res_f_pe_trade").set_value("铣工").run()
no_exc(at, "人员工种筛选")
t1 = at.tabs[1]
pe = pe_metrics(t1)
assert pe[0] == ("当前人数", "6 人"), pe
df = t1.dataframe[1].value
assert list(df["部门"]) == ["精工车间"] and list(df["工种"]) == ["铣工"]
assert int(df["合计"].iloc[0]) == 6

sb(at, "res_f_pe_grade").set_value("高级").run()
no_exc(at, "人员等级筛选")
t1 = at.tabs[1]
pe = pe_metrics(t1)
assert pe[0] == ("当前人数", "3 人") and pe[1] == ("高级", "3 人"), pe

btn(at, "res_reset_pe").click().run()
no_exc(at, "人员恢复全部")
t1 = at.tabs[1]
assert pe_metrics(t1) == [
    ("当前人数", "32 人"), ("高级", "14 人"), ("中级", "12 人"),
    ("初级", "6 人"), ("待核", "0 人")], pe_metrics(t1)
assert sb(at, "res_f_pe_dept").value == "全部" and sb(at, "res_f_pe_trade").value == "全部" \
    and sb(at, "res_f_pe_grade").value == "全部"
assert any("行程范围 4 条" in v for v in md(t1, None))
assert any("从业年限 9 条" in v for v in md(t1, None))
print("D 人员筛选：精工+铣工 6 人 → +高级 3 人；恢复全部 32 人；缺失 行程范围 4 / 从业年限 9  [PASS]")

# ============ E. 09b 状态保留（样表 → 资源操作 → 返回）
btn(at, "btn_sample").click().run()
no_exc(at, "样表载入")
t0 = at.tabs[0]
risk_before = norm_records(t0.dataframe[0].value)
qual_before = norm_records(t0.dataframe[1].value)
assert len(risk_before) == 175 and len(qual_before) == 35, (len(risk_before), len(qual_before))

btn(at, "res_load_btn").click().run()          # 重新读取
no_exc(at, "重新读取资源")
assert btn(at, "res_load_btn").label == "重新读取"
sb(at, "res_f_eq_workshop").set_value("精工车间").run()
sb(at, "res_f_pe_dept").set_value("精工车间").run()
sb(at, "res_f_pe_grade").set_value("高级").run()
no_exc(at, "资源页筛选")
t0 = at.tabs[0]
assert len(t0.dataframe[0].value) == 175 and len(t0.dataframe[1].value) == 35
assert norm_records(t0.dataframe[0].value) == risk_before
assert norm_records(t0.dataframe[1].value) == qual_before
assert [(m.label, m.value) for m in t0.metric[:4]] == [
    ("待跟产", "405 条"), ("计划晚于要求", "175 条"),
    ("日期不可比", "218 条"), ("另待复核", "35 条")]
print("E 09b 状态保留：载入样表 → 重新读取资源并筛选 → 在制页 405/175/218/35 与表格行不变  [PASS]")

# 恢复资源筛选，便于后续断言
btn(at, "res_reset_eq").click().run()
btn(at, "res_reset_pe").click().run()

# ============ F. 上传导入 → 资源操作 → 移除上传文件
next(r for r in at.radio if r.label == "数据来源").set_value("上传在制表").run()
no_exc(at, "切到上传")
at.file_uploader[0].set_value(("生产在制总表参考.xlsx", SAMPLE.read_bytes(), MIME)).run()
no_exc(at, "上传样表扫描")
assert btn(at, "btn_import") is not None
btn(at, "btn_import").click().run()
no_exc(at, "上传样表导入")
t0 = at.tabs[0]
assert len(t0.dataframe[0].value) == 175 and len(t0.dataframe[1].value) == 35
assert [(m.label, m.value) for m in t0.metric[:4]] == [
    ("待跟产", "405 条"), ("计划晚于要求", "175 条"),
    ("日期不可比", "218 条"), ("另待复核", "35 条")]

btn(at, "res_load_btn").click().run()
sb(at, "res_f_eq_workshop").set_value("空天车间").run()
no_exc(at, "上传后资源操作")
t0 = at.tabs[0]
assert [(m.label, m.value) for m in t0.metric[:4]] == [
    ("待跟产", "405 条"), ("计划晚于要求", "175 条"),
    ("日期不可比", "218 条"), ("另待复核", "35 条")]
assert len(t0.dataframe[0].value) == 175
print("F1 上传导入后：资源读取/筛选不改变在制来源、工作表、交期结果与复核清单  [PASS]")

# 移除上传文件：沿用 09b 清理
at.file_uploader[0].clear().run()
no_exc(at, "移除上传文件")
t0, t1 = at.tabs[0], at.tabs[1]
assert len(t0.metric) == 0 and len(t0.dataframe) == 0, "移除文件后旧结果未清"
assert any("尚未载入数据" in i.value for i in t0.info)
assert eq_metrics(t1)[0] == ("设备记录数", "9 条") and eq_metrics(t1)[1] == ("数量合计", "9 台"), eq_metrics(t1)
assert pe_metrics(t1)[0] == ("当前人数", "32 人")
print("F2 移除上传文件：在制页按 09b 清空，资源页仍可用  [PASS]")

# ============ G. 读取失败只清该表并可重试
btn(at, "res_reset_eq").click().run()
btn(at, "res_reset_pe").click().run()
assert eq_metrics(at.tabs[1])[0] == ("设备记录数", "30 条")
next(r for r in at.radio if r.label == "数据来源").set_value("企业样表").run()
btn(at, "btn_sample").click().run()
no_exc(at, "重新载入样表")
assert [(m.label, m.value) for m in at.tabs[0].metric[:4]][0] == ("待跟产", "405 条")

orig_eq = rp.EQUIP_PATH
rp.EQUIP_PATH = ROOT / "数据" / "不存在的设备清单.xls"
try:
    btn(at, "res_load_btn").click().run()
    no_exc(at, "设备读取失败")
    # 载入样表后，在制页内部会出现二级标签页，一级资源页此时是最后一个 tab
    assert len(at.tabs) == 5, len(at.tabs)
    res = at.tabs[-2]
    t0 = at.tabs[0]
    assert any("设备清单读取失败" in e.value for e in res.error), [e.value for e in res.error]
    assert not any(m.label in ("设备记录数", "数量合计", "设备类别数", "数量待核") for m in res.metric), \
        "设备旧结果未清除"
    assert any((m.label, m.value) == ("当前人数", "32 人") for m in res.metric), "另一份表被误清"
    assert [(m.label, m.value) for m in t0.metric[:4]][0] == ("待跟产", "405 条"), "在制页被误清"
    # 恢复路径后重试
    rp.EQUIP_PATH = orig_eq
    btn(at, "res_load_btn").click().run()
    no_exc(at, "设备重试恢复")
    res = at.tabs[-2]
    assert eq_metrics(res)[0] == ("设备记录数", "30 条") and eq_metrics(res)[1] == ("数量合计", "34 台"), eq_metrics(res)
    assert not res.error
finally:
    rp.EQUIP_PATH = orig_eq
print("G 读取失败恢复：设备清单失败只清设备表并提示，人员表与在制页可用；修正后重试恢复 30/34  [PASS]")

print("ALL PASS")
