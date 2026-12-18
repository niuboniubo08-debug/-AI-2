# -*- coding: utf-8 -*-
"""第 09a 步 AppTest 交互检查（只读样表，输出匿名汇总）。

检查：
  1) 首屏未载入时显示提示与按钮；
  2) 点“载入企业样表”后指标与明细正确，assess 只调用 1 次；
  3) 依次切换 5 个筛选，行号集合/排序与 due_risk 基线一致，且 assess 不增加；
  4) 点“重新读取”，数据不重复，assess 增加 1 次；
  5) 表格列名固定为 6 个业务字段，无姓名/客户/图号/编号。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "决赛" / "software"
sys.path.insert(0, str(HERE))

import due_risk as dr                                    # noqa: E402
from streamlit.testing.v1 import AppTest                 # noqa: E402

CALLS = {"n": 0}
_orig_assess = dr.assess


def counting_assess(path, sheet=None):
    CALLS["n"] += 1
    return _orig_assess(path, sheet)


dr.assess = counting_assess

SAMPLE = ROOT / "数据" / "生产在制总表参考.xlsx"
res = _orig_assess(str(SAMPLE))
c = res.counts()
exp = {
    "计划晚于要求": sorted((r for r in res.rows if r.state == dr.LATE), key=lambda r: (-r.days, r.row)),
    "日期不可比": sorted(res.unusable(), key=lambda r: r.row),
    "同日": sorted((r for r in res.rows if r.state == dr.SAME), key=lambda r: r.row),
    "提前": sorted((r for r in res.rows if r.state == dr.EARLY), key=lambda r: r.row),
    "全部待跟产": sorted(res.rows, key=lambda r: r.row),
}
print(f"基线：待跟产 {len(res.rows)}，晚于 {c['其中计划晚于要求']}，"
      f"同日 {c['其中同日']}，提前 {c['其中计划提前']}，"
      f"不可比 {sum(c[k] for k in (dr.ONLY_DUE, dr.ONLY_PLAN, dr.NEITHER))}，"
      f"待复核 {res.review_count}")

at = AppTest.from_file(str(HERE / "app.py"), default_timeout=180)
at.run()
print("首屏 info：", [i.value for i in at.info])
assert any("尚未载入样表" in (i.value or "") for i in at.info), "首屏缺少载入提示"
assert CALLS["n"] == 0

btn = next(b for b in at.button if b.label == "载入企业样表")
btn.click()
at.run()
print("assess 调用：", CALLS["n"])
assert CALLS["n"] == 1, "载入应只调用一次 assess"
metrics = {m.label: m.value for m in at.metric}
print("指标：", metrics)
assert metrics["待跟产"] == f"{len(res.rows)} 条"
assert metrics["计划晚于要求"] == f"{c['其中计划晚于要求']} 条"
assert metrics["日期不可比"] == f"{sum(c[k] for k in (dr.ONLY_DUE, dr.ONLY_PLAN, dr.NEITHER))} 条"
assert metrics["另待复核"] == f"{res.review_count} 条"

radios = at.radio[0]
print("筛选项：", list(radios.options), "默认：", radios.value)
assert radios.value == "计划晚于要求"
assert list(radios.options) == ["计划晚于要求", "日期不可比", "同日", "提前", "全部待跟产"]

def frame_rows(at_):
    """从 dataframe 取出行（dict 列表）。"""
    df = at_.dataframe[0].value
    if hasattr(df, "data") and not hasattr(df, "columns"):   # Styler
        df = df.data
    recs = df.to_dict("records") if hasattr(df, "to_dict") else list(df)
    return recs

def row_ids(recs):
    return [int(r["原表行号"]) for r in recs]

# 默认筛选
recs = frame_rows(at)
print("默认表头：", list(recs[0].keys()))
assert list(recs[0].keys()) == ["原表行号", "要求交期", "已报计划交付日期", "相差天数", "状态", "日期异常原因"]
assert row_ids(recs) == [r.row for r in exp["计划晚于要求"]]
assert int(recs[0]["相差天数"]) == 164
assert len(recs) == 175
print(f"默认首行：行号 {recs[0]['原表行号']}，差 {recs[0]['相差天数']} 天")

for key in ["日期不可比", "同日", "提前", "全部待跟产", "计划晚于要求"]:
    n_before = CALLS["n"]
    at.radio[0].set_value(key).run()
    recs = frame_rows(at)
    ids = row_ids(recs)
    assert ids == [r.row for r in exp[key]], f"{key} 行号不符"
    assert len(ids) == len(set(ids)), f"{key} 行号重复"
    assert CALLS["n"] == n_before, f"{key} 切换重新调用了 assess"
    if key == "日期不可比":
        # 没有差值的行留空；保留另一列有效日期
        blanks = [r for r in recs if r["相差天数"] in ("", None)]
        assert len(blanks) == len(recs) == 218
        only_due = [r for r in recs if r["要求交期"] and not r["已报计划交付日期"]]
        only_plan = [r for r in recs if r["已报计划交付日期"] and not r["要求交期"]]
        neither = [r for r in recs if not r["要求交期"] and not r["已报计划交付日期"]]
        print(f"日期不可比：仅要求可用 {len(only_due)}，仅计划可用 {len(only_plan)}，均不可用 {len(neither)}")
        assert (len(only_due), len(only_plan), len(neither)) == (141, 59, 18)
        assert all(r["状态"] and r["日期异常原因"] for r in recs)
    if key == "同日":
        assert all(int(r["相差天数"]) == 0 for r in recs)
    if key == "提前":
        assert all(int(r["相差天数"]) < 0 for r in recs)
        print(f"提前首行：行号 {recs[0]['原表行号']}，差 {recs[0]['相差天数']} 天")
    if key == "全部待跟产":
        assert [int(r["原表行号"]) for r in recs] == sorted(r.row for r in res.rows)
    print(f"筛选 [{key}]：{len(ids)} 条，首行 {ids[0]}，assess 调用 {CALLS['n']}")

# 重新读取
n_before = CALLS["n"]
btn2 = next(b for b in at.button if b.label == "重新读取")
btn2.click().run()
assert CALLS["n"] == n_before + 1, "重新读取应再调用一次 assess"
recs = frame_rows(at)
assert row_ids(recs) == [r.row for r in exp["计划晚于要求"]]
assert len(recs) == 175
metrics2 = {m.label: m.value for m in at.metric}
assert metrics2 == metrics
print(f"重新读取后：指标 {metrics2}，晚于 {len(recs)} 条，assess 共 {CALLS['n']} 次")

# 表格不得含个人/客户/图号/编号字段
banned = ("姓名", "人员", "客户", "图号", "编号", "零件")
text = str([list(r.keys()) for r in frame_rows(at)]) + str([m.label for m in at.metric])
for w in banned:
    if w in text:
        raise AssertionError(f"页面出现禁用字段：{w}")
print("字段检查：通过（仅 6 个业务字段）")
print("ALL PASS")
