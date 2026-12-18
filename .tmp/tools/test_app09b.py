# -*- coding: utf-8 -*-
"""决赛第 09b 步 AppTest 实测（只读企业样表，输出匿名信息）。"""
import datetime as dt
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding="utf-8")

import openpyxl
import instock_classify as ic
import due_risk as dr
from streamlit.testing.v1 import AppTest

SAMPLE = ROOT / "数据" / "生产在制总表参考.xlsx"
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# 调用计数：确认筛选/复核只复用本次分析
CALLS = Counter()
_orig_ic_load = ic.load_report
_orig_dr_analyze = dr.analyze_report


def counting_load(path, sheet=None):
    CALLS["load_report"] += 1
    return _orig_ic_load(path, sheet)


def counting_analyze(path, rep):
    CALLS["analyze_report"] += 1
    return _orig_dr_analyze(path, rep)


ic.load_report = counting_load
dr.analyze_report = counting_analyze

# ---------------- 合成工作簿（放工作区 .tmp，不进企业目录）
FIX = ROOT / ".tmp" / "tools" / "fixtures_09b"
FIX.mkdir(parents=True, exist_ok=True)


def build_variant(path, same_days: bool):
    dr._build_sample(str(path))
    wb = openpyxl.load_workbook(str(path))
    wb["生产总表"].title = "在制明细"
    if not same_days:
        # 第 5 行（同日用例）改为晚 1 天
        ws = wb["在制明细"]
        ws.cell(5, 14).value = dt.date(2026, 4, 11)
        ws.cell(5, 14).number_format = "yyyy-mm-dd"
    note = wb.create_sheet("说明", 0)
    note["A1"] = "合成测试工作簿说明页（无表头字段）"
    wb.save(str(path))
    return path.read_bytes()


P1 = FIX / "synth_orig.xlsx"
P2 = FIX / "synth_mod.xlsx"
B1 = build_variant(P1, same_days=True)
B2 = build_variant(P2, same_days=False)


def baseline(path):
    res = dr._orig_assess(str(path)) if hasattr(dr, "_orig_assess") else dr.assess(str(path))
    rep = ic.load_report(str(path))
    return res, rep


# ---------------- AppTest 辅助
def assert_no_exc(at, tag):
    assert not at.exception, f"{tag}: 未预期异常 {[e.value for e in at.exception]}"


def top_metrics(at):
    return {m.label: m.value for m in at.metric[:4]}


def quality_metrics(at):
    return {m.label: m.value for m in at.metric[4:8]}


def frame_rows(at, idx):
    df = at.dataframe[idx].value
    if hasattr(df, "data") and not hasattr(df, "columns"):   # pandas Styler
        df = df.data
    return df.to_dict("records")


def radio(at, label):
    return next(r for r in at.radio if r.label == label)


def selectbox(at, label):
    return next(s for s in at.selectbox if s.label == label)


def texts(at):
    out = []
    for attr in ("caption", "markdown", "info", "error", "warning", "success"):
        coll = getattr(at, attr, [])
        out += [(attr, getattr(e, "value", "") or "") for e in coll]
    return out


def has_text(at, needle):
    return any(needle in v for _k, v in texts(at))


# ---------------- 基线
res0 = _orig_dr_analyze(str(SAMPLE), _orig_ic_load(str(SAMPLE)))
rep0 = _orig_ic_load(str(SAMPLE))
exp = {
    "计划晚于要求": sorted((r for r in res0.rows if r.state == dr.LATE), key=lambda r: (-r.days, r.row)),
    "日期不可比": sorted(res0.unusable(), key=lambda r: r.row),
    "同日": sorted((r for r in res0.rows if r.state == dr.SAME), key=lambda r: r.row),
    "提前": sorted((r for r in res0.rows if r.state == dr.EARLY), key=lambda r: r.row),
    "全部待跟产": sorted(res0.rows, key=lambda r: r.row),
}
exp_ids = {k: [r.row for r in v] for k, v in exp.items()}
print("基线：明细", len(rep0.details), "待跟产", len(res0.rows), "待复核", res0.review_count)

at = AppTest.from_file(str(HERE / "app.py"), default_timeout=300)
at.run()
assert_no_exc(at, "首屏")
assert has_text(at, "尚未载入数据")

# ============ A. 企业样表入口
next(b for b in at.button if b.label == "载入企业样表").click()
at.run()
assert_no_exc(at, "样表载入")
tm = top_metrics(at)
print("样表指标：", tm)
assert tm == {"待跟产": "405 条", "计划晚于要求": "175 条",
              "日期不可比": "218 条", "另待复核": "35 条"}, tm
caps = [c.value for c in at.caption]
assert any("来源：企业历史样表" in c for c in caps), caps
assert any("工作表：生产总表" in c for c in caps), caps
assert any("表头行：2-3" in c for c in caps), caps
risk0 = frame_rows(at, 0)
assert [int(r["原表行号"]) for r in risk0] == exp_ids["计划晚于要求"]
assert int(risk0[0]["原表行号"]) == 609 and int(risk0[0]["相差天数"]) == 164
q0 = frame_rows(at, 1)
assert len(q0) == 35
assert list(q0[0].keys()) == ["原表行号", "复核原因", "订单总数", "未完成数量", "重复组号"]
import math


def _miss(v):
    return v in ("", None) or (isinstance(v, float) and math.isnan(v))


dup = [int(r["重复组号"]) for r in q0 if not _miss(r["重复组号"])]
assert len(dup) == 22 and sorted(set(dup)) == [1, 2, 3, 4], (len(dup), set(dup))
un0 = frame_rows(at, 2)
assert [int(r["原表行号"]) for r in un0] == [o.row for o in rep0.others if o.kind == "无法识别"] == [10]
qm = quality_metrics(at)
print("样表质量指标：", qm)
assert qm == {"已结束": "1930 条", "待跟产": "405 条", "待复核": "35 条", "识别明细总数": "2370 条"}, qm
assert has_text(at, "分类核对：已结束 1930 + 待跟产 405 + 待复核 35 = 2370")
assert has_text(at, "无法识别行**：1 行") or has_text(at, "无法识别行：1 行")
print(f"样表：风险首行 {risk0[0]['原表行号']}（{risk0[0]['相差天数']} 天），待复核 {len(q0)} 条，"
      f"重复编号行 {len(dup)} 条 / 组 {sorted(set(dup))}，无法识别 {len(un0)} 行")

# 筛选五种（只复用结果）
for key in ["日期不可比", "同日", "提前", "全部待跟产", "计划晚于要求"]:
    radio(at, "查看").set_value(key).run()
    assert_no_exc(at, f"筛选 {key}")
    recs = frame_rows(at, 0)
    assert [int(r["原表行号"]) for r in recs] == exp_ids[key], f"{key} 行号不符"
print("样表五种筛选行号与基线一致；load/analyze 调用：", dict(CALLS))

# 质量原因筛选
opts = list(selectbox(at, "按复核原因筛选").options)
print("质量原因选项：", opts)
assert len(opts) == 7, opts  # 全部 + 6 类
opt_term = next(o for o in opts if o.startswith("终结状态仍有余量"))
selectbox(at, "按复核原因筛选").set_value(opt_term).run()
q = frame_rows(at, 1)
assert len(q) == 6 and all(r["复核原因"].startswith("终结状态仍有余量") for r in q)
opt_dup = next(o for o in opts if o.startswith("重复生产编号"))
selectbox(at, "按复核原因筛选").set_value(opt_dup).run()
q = frame_rows(at, 1)
assert len(q) == 22 and all(r["复核原因"].startswith("重复生产编号") for r in q)
opt_all = next(o for o in opts if o.startswith("全部原因"))
selectbox(at, "按复核原因筛选").set_value(opt_all).run()
assert len(frame_rows(at, 1)) == 35
print("质量视图原因筛选：终结状态仍有余量 6、重复生产编号 22、全部 35  [PASS]")
assert CALLS["load_report"] == 1 and CALLS["analyze_report"] == 1, dict(CALLS)
sample_top = top_metrics(at)
sample_qual_rows = [int(r["原表行号"]) for r in frame_rows(at, 1)]

# ============ B. 上传同一工作簿，两入口一致
radio(at, "数据来源").set_value("上传在制表").run()
assert_no_exc(at, "切到上传")
assert len(at.metric) == 0 and len(at.dataframe) == 0, "切来源后旧结果未清"
assert len(at.file_uploader) == 1
print("uploader allowed_type:", at.file_uploader[0].allowed_type)
assert ".xlsx" in list(at.file_uploader[0].allowed_type)
at.file_uploader[0].set_value(("企业在制样表.xlsx", SAMPLE.read_bytes(), MIME)).run()
assert_no_exc(at, "上传样表扫描")
assert len(at.metric) == 0, "仅上传未导入就出现指标"
sb = selectbox(at, "工作表")
print("上传样表候选工作表：", list(sb.options), "选中：", sb.value)
assert list(sb.options) == ["生产总表"] and sb.value == "生产总表"
assert has_text(at, "已选工作表：生产总表（表头行 2-3）")
n_before = CALLS["load_report"]
next(b for b in at.button if b.label == "导入并检查").click().run()
assert_no_exc(at, "上传样表导入")
assert CALLS["load_report"] == n_before + 1 and CALLS["analyze_report"] == n_before + 1, dict(CALLS)
assert top_metrics(at) == sample_top
risk_up = [int(r["原表行号"]) for r in frame_rows(at, 0)]
assert risk_up == exp_ids["计划晚于要求"]
q_up = frame_rows(at, 1)
assert [int(r["原表行号"]) for r in q_up] == sample_qual_rows
assert quality_metrics(at) == qm
for key in ["日期不可比", "同日", "提前", "全部待跟产", "计划晚于要求"]:
    radio(at, "查看").set_value(key).run()
    assert [int(r["原表行号"]) for r in frame_rows(at, 0)] == exp_ids[key], key
print("上传企业样表：两入口指标/行号集合/复核明细一致  [PASS]")

# ============ C. 换表（改名 + 说明页在前）
fu = at.file_uploader[0]
fu.set_value(("换表.xlsx", B1, MIME)).run()
assert_no_exc(at, "换表上传")
assert len(at.metric) == 0 and len(at.dataframe) == 0, "换表后旧结果未清"
sb = selectbox(at, "工作表")
print("合成表候选：", list(sb.options), "选中：", sb.value)
assert list(sb.options) == ["在制明细"] and sb.value == "在制明细"
assert not has_text(at, "工作表已更换")
next(b for b in at.button if b.label == "导入并检查").click().run()
assert_no_exc(at, "合成表导入")
tm = top_metrics(at)
print("合成表指标：", tm)
assert tm == {"待跟产": "7 条", "计划晚于要求": "2 条", "日期不可比": "3 条", "另待复核": "0 条"}, tm
qm1 = quality_metrics(at)
assert qm1 == {"已结束": "0 条", "待跟产": "7 条", "待复核": "0 条", "识别明细总数": "7 条"}, qm1
assert has_text(at, "工作表：在制明细")
assert has_text(at, "来源：上传在制表")
assert has_text(at, "本次没有待复核明细")
res1 = _orig_dr_analyze(str(P1), _orig_ic_load(str(P1), "在制明细"))
for key, st in [("计划晚于要求", dr.LATE), ("日期不可比", None), ("同日", dr.SAME), ("提前", dr.EARLY)]:
    radio(at, "查看").set_value(key).run()
    recs = [int(r["原表行号"]) for r in frame_rows(at, 0)]
    if st is None:
        want = [r.row for r in sorted(res1.unusable(), key=lambda r: r.row)]
    else:
        want = [r.row for r in sorted((x for x in res1.rows if x.state == st),
                                      key=lambda r: (-r.days, r.row) if st == dr.LATE else r.row)]
    assert recs == want, (key, recs, want)
radio(at, "查看").set_value("全部待跟产").run()
assert len(frame_rows(at, 0)) == 7
print("换表：候选自动选对，旧数据已清，7/2/3/1/1/0  [PASS]")

# 同名不同内容
at.file_uploader[0].set_value(("换表.xlsx", B2, MIME)).run()
assert_no_exc(at, "同名替换上传")
assert len(at.metric) == 0 and len(at.dataframe) == 0, "同名新内容未清旧结果"
sb = selectbox(at, "工作表")
assert sb.value == "在制明细"
next(b for b in at.button if b.label == "导入并检查").click().run()
assert_no_exc(at, "同名替换导入")
tm2 = top_metrics(at)
print("同名替换后指标：", tm2)
assert tm2 == {"待跟产": "7 条", "计划晚于要求": "3 条", "日期不可比": "3 条", "另待复核": "0 条"}, tm2
radio(at, "查看").set_value("同日").run()
assert has_text(at, "该筛选下没有命中行") or len(frame_rows(at, 0)) == 0
radio(at, "查看").set_value("计划晚于要求").run()
assert len(frame_rows(at, 0)) == 3
print("同名替换：旧结果清空，新内容 3 晚于 / 0 同日  [PASS]")

# ============ D. 错误恢复
bad = (HERE / "samples" / "bad_headers.xlsx").read_bytes()
at.file_uploader[0].set_value(("bad_headers.xlsx", bad, MIME)).run()
assert_no_exc(at, "缺列上传")
assert len(at.metric) == 0 and len(at.dataframe) == 0, "缺列文件仍展示旧结果"
assert has_text(at, "未完成数量"), [v for _k, v in texts(at)]
print("bad_headers 提示：", [e.value for e in at.error], [w.value for w in at.warning])
assert not any(b.label == "导入并检查" for b in at.button)

syn = (HERE / "samples" / "instock_synthetic.xlsx").read_bytes()
at.file_uploader[0].set_value(("instock_synthetic.xlsx", syn, MIME)).run()
assert_no_exc(at, "交期缺列上传")
assert len(at.metric) == 0
next(b for b in at.button if b.label == "导入并检查").click().run()
assert_no_exc(at, "交期缺列导入")
assert len(at.metric) == 0 and len(at.dataframe) == 0, "交期缺列仍展示结果"
errs = [e.value for e in at.error]
print("instock_synthetic 提示：", errs)
assert any("要求交期" in e and "缺" in e for e in errs), errs

# 恢复：再传有效合成表，直接导入并筛选
at.file_uploader[0].set_value(("恢复表.xlsx", B1, MIME)).run()
assert_no_exc(at, "恢复上传")
assert len(at.metric) == 0
next(b for b in at.button if b.label == "导入并检查").click().run()
assert_no_exc(at, "恢复导入")
assert top_metrics(at) == {"待跟产": "7 条", "计划晚于要求": "2 条",
                          "日期不可比": "3 条", "另待复核": "0 条"}
radio(at, "查看").set_value("计划晚于要求").run()
assert len(frame_rows(at, 0)) == 2
print("错误恢复后能直接导入并筛选  [PASS]")

# 移除上传文件 → 旧结果清空
at.file_uploader[0].clear().run()
assert_no_exc(at, "移除上传文件")
assert len(at.metric) == 0 and len(at.dataframe) == 0, "移除文件后仍展示旧结果"
assert has_text(at, "选择一份 .xlsx 开始"), [v for _k, v in texts(at)]
print("移除上传文件后旧结果清空  [PASS]")
print("ALL PASS")
print("调用计数：", dict(CALLS))
