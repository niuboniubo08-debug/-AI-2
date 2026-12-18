# -*- coding: utf-8 -*-
r"""决赛第 09c 步：计划员工作台（在制与交期 / 设备与人员资源）

启动（项目根目录）
    .\.venv\Scripts\python.exe -m streamlit run .\决赛\software\app.py --server.address 127.0.0.1 --server.port 8501

一级导航（顶层标签页，默认“在制与交期”）：
1) 在制与交期：企业样表一键载入 / 上传一份 .xlsx 在制表（自动识别候选工作表），
   生成交期风险清单与数据质量视图（待复核明细与无法识别行）；
2) 设备与人员：只读读取企业设备清单与人员技能等级表，展示匿名资源汇总、筛选与
   资料缺口（实现见同目录 resource_page.py）。

只在本机只读使用工作簿；上传内容先写入每次导入独立的临时目录（固定内部文件名），
写完并关闭后再解析，完成或失败均清理；解析结果仅保留在当前会话。
页面只展示业务字段与匿名信息，不输出人员、客户、图号、生产编号与临时路径。
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import sys
import tempfile
import uuid
from collections import Counter
from pathlib import Path

import openpyxl
import streamlit as st

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]                      # app.py -> software -> 决赛 -> 项目根
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import due_risk as dr                       # noqa: E402  交期对比
import instock_classify as ic               # noqa: E402  分类、表头定位、数据质量
import resource_page as rp                  # noqa: E402  第 09c 步：设备与人员资源工作台
import schedule_page as sp                  # noqa: E402  第 09d-1 步：排程结果工作台

SAMPLE = ROOT / "数据" / "生产在制总表参考.xlsx"
SAMPLE_LABEL = "企业历史样表 · 生产总表"
SOURCES = ("企业样表", "上传在制表")
SRC_SAMPLE = "sample"
SRC_UPLOAD = "upload"

# 筛选 → 说明
FILTER_KEY = "filter"
DEFAULT_FILTER = "计划晚于要求"
FILTERS = {
    "计划晚于要求": "计划日期晚于要求交期，按相差天数从大到小，同日按原表行号升序",
    "日期不可比": "至少一列不是可用日期，按原表行号升序，逐行标出缺失或异常的那一列",
    "同日": "计划日期与要求交期是同一天",
    "提前": "计划日期早于要求交期",
    "全部待跟产": "全部待跟产明细，按原表行号升序",
}
STATE_LABEL = {
    dr.LATE: "计划晚于要求", dr.SAME: "同日", dr.EARLY: "计划提前",
    dr.ONLY_DUE: "仅要求可用", dr.ONLY_PLAN: "仅计划可用", dr.NEITHER: "均不可用",
}
# 状态 → 颜色（计划冲突 / 资料缺口 / 无异常）
STATE_COLOR = {
    dr.LATE: "#B3261E", dr.SAME: "#1B5E20", dr.EARLY: "#1B5E20",
    dr.ONLY_DUE: "#B26A00", dr.ONLY_PLAN: "#B26A00", dr.NEITHER: "#6A1B9A",
}
COLS = ["原表行号", "要求交期", "已报计划交付日期", "相差天数", "状态", "日期异常原因"]

# 字段键 → 页面使用的中文字段名
FIELD_LABELS = {
    "pid": "生产编号", "order_no": "订单编号", "drawing": "图号", "part_name": "零件名称",
    "total_qty": "订单总数", "remain_qty": "未完成数量", "status": "交付状态",
    "actual_date": "实际交付日期", "due_date": "要求交期",
}
# 复核原因类别（沿用既有规则常量；顺序用于前缀匹配）
REASON_CATEGORIES = (
    ic.R_DUP_ID, ic.R_UNKNOWN_STATUS, ic.R_ORDER_CONFLICT, ic.R_FORMULA_NO_CACHE,
    ic.R_TOTAL_MISSING, ic.R_TOTAL_NOT_NUM, ic.R_REMAIN_MISSING, ic.R_REMAIN_NOT_NUM,
    ic.R_REMAIN_NEG, ic.R_REMAIN_OVER_TOTAL, ic.R_TERMINAL_WITH_REMAIN,
    ic.R_DELIVERED_NO_DATE, ic.R_EMPTY_STATUS_ZERO, ic.R_EMPTY_STATUS_INCOMPLETE,
)


# ---------------------------------------------------------------- 数据读取
def _analyze_path(path: Path, label: str):
    """读取一次工作簿 → 分类 Report + 交期 DueResult（只做一次分类）。"""
    rep = ic.load_report(str(path))
    res = dr.analyze_report(str(path), rep)
    res.check()
    rep.file = label
    res.file = label
    return rep, res


def analyze_sample(path: Path = SAMPLE):
    """读企业样表，返回 (Report, DueResult)；异常转成简短中文原因。"""
    if not path.exists():
        raise ic.InputError("未找到样表（应放在项目“数据”目录下）。")
    try:
        return _analyze_path(path, SAMPLE_LABEL)
    except PermissionError as exc:
        raise ic.InputError("样表正被其他程序占用（可能正在 Excel 中打开），关闭后重试。") from exc
    except ic.InputError:
        raise
    except OSError as exc:
        raise ic.InputError("读取样表失败，请确认文件可读后重试。") from exc


def load_sample(path: Path = SAMPLE):
    """兼容 09a：只返回 DueResult。"""
    return analyze_sample(path)[1]


def _new_temp_dir() -> str:
    """每次导入独立的临时目录（唯一名）；系统临时区不可写时退回工作区 .tmp。"""
    token = uuid.uuid4().hex
    for base in (os.path.join(tempfile.gettempdir(), "dsh09b_imports"),
                 os.path.join(str(ROOT), ".tmp", "dsh09b_imports")):
        path = os.path.join(base, token)
        try:
            os.makedirs(path, exist_ok=False)
            return path
        except OSError:
            continue
    raise ic.InputError("无法创建导入用的临时目录，请稍后重试。")


def _import_bytes(data: bytes, sheet: str):
    """把上传字节写入本次导入独立的临时目录（固定文件名），关闭后再解析，结束即清理。"""
    tmpdir = _new_temp_dir()
    tmp = os.path.join(tmpdir, "incoming.xlsx")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        rep = ic.load_report(tmp, sheet)
        res = dr.analyze_report(tmp, rep)
        res.check()
        rep.file = "上传在制表"
        res.file = "上传在制表"
        return rep, res
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def scan_sheets(data: bytes):
    """上传字节 → (合格工作表, 未通过工作表)。合格 = 现有表头规则 locate_header 通过。"""
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except PermissionError as exc:
        raise ic.InputError("文件正被其他程序占用，关闭后重试。") from exc
    except Exception as exc:  # 非 xlsx / 损坏 / 加密等
        raise ic.InputError("无法打开该文件，请确认上传的是有效的 .xlsx 工作簿。") from exc
    try:
        good, bad = [], []
        for name in wb.sheetnames:
            ws = wb[name]
            try:
                hr, _cols, start = ic.locate_header(ws, name)
            except ic.InputError as exc:
                bad.append({"sheet": name, "problem": friendly_error(exc)})
            except Exception:
                bad.append({"sheet": name, "problem": "读取表头失败，无法定位字段标签。"})
            else:
                good.append({"sheet": name, "header_rows": hr, "data_start": start})
        return good, bad
    finally:
        wb.close()


def _cn_fields(text: str) -> str:
    parts = [p.strip() for p in re.split(r"[、,，]", text) if p.strip()]
    return "、".join(FIELD_LABELS.get(p, p) for p in parts)


def friendly_error(exc: Exception) -> str:
    """把读取/表头异常转成简短中文原因，去掉任何路径与临时目录。"""
    msg = str(exc) or exc.__class__.__name__

    m = re.search(r"表头（第\s*(\d+)\s*[-–—~]\s*(\d+)\s*行）(?:里)?找不到必需列：([^；]+)", msg)
    if m:
        return "表头（第 %s-%s 行）缺少必需列：%s。" % (
            m.group(1), m.group(2), _cn_fields(m.group(3)))

    m = re.search(r"工作表“([^”]*)”前\s*(\d+)\s*行找不到任何已知字段标签", msg)
    if m:
        return "工作表“%s”前 %s 行未找到表头（生产编号/订单总数/未完成数量/交付状态等字段）。" % (
            m.group(1), m.group(2))

    m = re.search(r"表头（第\s*(\d+)\s*[-–—~]\s*(\d+)\s*行）找不到“([^”]+)”列", msg)
    if m:
        return "表头（第 %s-%s 行）缺少“%s”列。" % (m.group(1), m.group(2), m.group(3))

    if "没有识别到任何生产明细行" in msg:
        m = re.search(r"数据起始行\s*(\d+)", msg)
        return "没有识别到生产明细行%s。" % ("（从第 %s 行起）" % m.group(1) if m else "")

    if "文件正被" in msg or "占用" in msg:
        return "文件正被其他程序占用，关闭后重试。"
    if "文件不存在" in msg:
        return "文件不存在。"
    m = re.search(r"工作表“([^”]*)”不存在", msg)
    if m:
        return "找不到工作表“%s”，请重新选择工作表后重试。" % m.group(1)
    if "文件无法读取" in msg:
        return "文件无法读取，请确认是有效的 .xlsx 工作簿。"

    # 兜底：去掉路径片段后截断（不把临时路径拼进报错）
    msg = re.sub(r"[A-Za-z]:[\\/][^\s，。；：、）]*", "上传文件", msg)
    msg = re.sub(r"(?<!\w)/(?:[^/\s]+/)+[^\s，。；：、）]*", "上传文件", msg)
    msg = re.sub(r"\s+", " ", msg).strip()
    return msg[:160] + ("…" if len(msg) > 160 else "")


# ---------------------------------------------------------------- 交期风险明细
def _mask_kind(p: dr.Parsed) -> str:
    """日期异常只用 Parsed.kind 类别，不拼接原单元格文本或备注。"""
    return p.kind


def reason_text(r: dr.DueRow) -> str:
    """只描述异常的那一列，保留另一列已取到的日期。"""
    parts = []
    if not r.due.ok:
        parts.append(f"要求交期：{_mask_kind(r.due)}")
    if not r.plan.ok:
        parts.append(f"计划日期：{_mask_kind(r.plan)}")
    return "；".join(parts)


def rows_for(res: dr.DueResult, key: str) -> list:
    if key == "计划晚于要求":
        rows = [r for r in res.rows if r.state == dr.LATE]
        rows.sort(key=lambda r: (-r.days, r.row))
    elif key == "日期不可比":
        rows = res.unusable()
        rows.sort(key=lambda r: r.row)
    elif key == "同日":
        rows = sorted((r for r in res.rows if r.state == dr.SAME), key=lambda r: r.row)
    elif key == "提前":
        rows = sorted((r for r in res.rows if r.state == dr.EARLY), key=lambda r: r.row)
    else:
        rows = sorted(res.rows, key=lambda r: r.row)
    return rows


def table_rows(rows) -> list:
    out = []
    for r in rows:
        out.append({
            "原表行号": r.row,
            "要求交期": r.due.value.isoformat() if r.due.ok else "",
            "已报计划交付日期": r.plan.value.isoformat() if r.plan.ok else "",
            "相差天数": r.days,          # 不可比时为 None，页面上留空
            "状态": STATE_LABEL.get(r.state, r.state),
            "日期异常原因": reason_text(r),
        })
    return out


# ---------------------------------------------------------------- 数据质量视图
def reason_category(reason: str) -> str:
    """复核原因 → 规则类别名（不含括号里的补充说明）。"""
    for cat in REASON_CATEGORIES:
        if reason.startswith(cat):
            return cat
    return re.split(r"[（：]", reason, 1)[0]


def _num(v):
    """可用的数值字段原样展示（整数值浮点转 int）；不可用留空（None）。"""
    if ic._is_num(v):
        if isinstance(v, float) and v.is_integer():
            return int(v)
        return v
    return None


def quality_rows(details) -> list:
    out = []
    for d in sorted(details, key=lambda x: x.row):
        out.append({
            "原表行号": d.row,
            "复核原因": d.reason,
            "订单总数": _num(d.total_qty),
            "未完成数量": _num(d.remain_qty),
            "重复组号": d.dup_group or None,
        })
    return out


# ---------------------------------------------------------------- 页面
def _styled(data: list):
    """给状态列着色；pandas 不在时退回普通表。"""
    try:
        import pandas as pd
    except ImportError:  # pragma: no cover
        return data
    df = pd.DataFrame(data, columns=COLS)

    def paint(col):
        return [f"color: {STATE_COLOR.get(k, '#333')}; font-weight: 600"
                if col.name == "状态" else "" for k in col]

    sty = df.style.apply(paint, axis=0)
    sty = sty.format({"相差天数": lambda v: "" if pd.isna(v) else f"{int(v)}"})
    return sty


def _store(ss, rep, res, source: str, label: str, sig: str | None = None) -> None:
    res.check()
    ss["seq"] = int(ss.get("seq", 0)) + 1
    ss["analysis"] = {
        "rep": rep, "res": res, "source": source, "label": label,
        "sheet": rep.sheet, "header_rows": rep.header_rows,
        "sig": sig, "seq": ss["seq"],
    }
    ss["error"] = ""


def _sample_controls(ss) -> None:
    an = ss["analysis"]
    label = "重新读取" if an is not None and an.get("source") == SRC_SAMPLE else "载入企业样表"
    left, right = st.columns([1, 5])
    with left:
        clicked = st.button(label, type="primary", width="stretch", key="btn_sample")
    with right:
        st.caption("本机只读读取样表；工作簿原始内容、人员、客户、图号与生产编号不进入页面。")

    if clicked:
        ss["analysis"] = None
        ss["error"] = ""
        try:
            with st.status("读取工作簿并检查数据质量…", expanded=False) as box:
                st.write("打开企业样表（只读，不写入）")
                rep, res = analyze_sample()
                _store(ss, rep, res, SRC_SAMPLE, "企业历史样表")
                st.write(f"工作表：{rep.sheet}；表头行 {rep.header_rows[0]}-{rep.header_rows[-1]}；"
                         f"识别明细 {len(rep.details)} 条；待跟产 {len(res.rows)} 条，"
                         f"待复核 {res.review_count} 条，已结束 {res.finished_count} 条")
                box.update(label="读取完成", state="complete")
        except Exception as exc:
            ss["analysis"] = None
            ss["error"] = friendly_error(exc)


def _upload_controls(ss) -> None:
    up = st.file_uploader("上传在制表（单个 .xlsx）", type=["xlsx"],
                          accept_multiple_files=False, key="upload_file")
    st.caption("仅在本机解析上传文件；临时副本用完即删；同名不同内容按新文件处理。")

    if up is None:
        if ss["upload_sig"] is not None:
            ss["upload_sig"] = None
            ss["upload_cands"] = None
            ss["upload_bad"] = []
            if ss["analysis"] is not None and ss["analysis"].get("source") == SRC_UPLOAD:
                ss["analysis"] = None
            ss["error"] = ""
        st.caption("选择一份 .xlsx 开始；上传后自动识别候选工作表与表头。")
        return

    data = up.getvalue()
    sig = hashlib.sha256(data).hexdigest()
    if sig != ss["upload_sig"]:
        # 新文件（含同名不同内容）：旧指标、明细与复核结果立即失效
        ss["upload_sig"] = sig
        ss["upload_cands"] = None
        ss["upload_bad"] = []
        ss["analysis"] = None
        ss["error"] = ""
        try:
            good, bad = scan_sheets(data)
            ss["upload_cands"] = good
            ss["upload_bad"] = bad
        except Exception as exc:
            ss["error"] = friendly_error(exc)

    cands = ss["upload_cands"] or []
    if not cands:
        if not ss["error"] and ss["upload_bad"]:
            st.error("上传文件中没有符合要求的工作表。")
            for item in ss["upload_bad"]:
                st.warning(f"工作表“{item['sheet']}”：{item['problem']}")
        st.caption("请改选其他 .xlsx 文件重新上传；也可切回“企业样表”。")
        return

    names = [c["sheet"] for c in cands]
    if "生产总表" in names:
        default = "生产总表"
    elif len(names) == 1:
        default = names[0]
    else:
        default = None

    sel_key = f"sheet_sel_{sig[:16]}"
    if default is not None:
        sheet = st.selectbox("工作表", names, index=names.index(default), key=sel_key)
    else:
        sheet = st.selectbox("工作表（请选择）", names, index=None,
                             placeholder="请选择一个符合要求的工作表", key=sel_key)

    if sheet:
        hr = next(c["header_rows"] for c in cands if c["sheet"] == sheet)
        st.caption(f"已选工作表：{sheet}（表头行 {hr[0]}-{hr[-1]}）")
    if ss["upload_bad"]:
        with st.expander(f"另有 {len(ss['upload_bad'])} 个工作表未通过表头检查"):
            for item in ss["upload_bad"]:
                st.write(f"工作表“{item['sheet']}”：{item['problem']}")
    if sheet is None:
        st.info("存在多个符合要求的工作表，且没有默认的“生产总表”。请先选择一个工作表。")
        return

    # 更换工作表 → 上一工作表的结果失效
    an = ss["analysis"]
    stale = (an is not None and (an.get("source") != SRC_UPLOAD
                                 or an.get("sig") != sig
                                 or an.get("sheet") != sheet))
    if stale:
        ss["analysis"] = None
        st.info("工作表已更换，请点击“导入并检查”重新生成结果。")

    clicked = st.button("导入并检查", type="primary", key="btn_import")
    if clicked:
        ss["analysis"] = None
        ss["error"] = ""
        try:
            with st.status("正在导入并检查…", expanded=False) as box:
                st.write("写入本次导入的临时工作副本（企业原表与上传源文件只读）")
                rep, res = _import_bytes(data, sheet)
                _store(ss, rep, res, SRC_UPLOAD, "上传在制表", sig=sig)
                st.write(f"工作表：{rep.sheet}；表头行 {rep.header_rows[0]}-{rep.header_rows[-1]}；"
                         f"识别明细 {len(rep.details)} 条；待跟产 {len(res.rows)} 条，"
                         f"待复核 {res.review_count} 条，已结束 {res.finished_count} 条")
                box.update(label="导入并检查完成", state="complete")
        except Exception as exc:
            ss["analysis"] = None
            ss["error"] = friendly_error(exc)


def _render_risk_tab(res: dr.DueResult) -> None:
    key = st.radio("查看", list(FILTERS), key=FILTER_KEY,
                   horizontal=True, label_visibility="collapsed")
    st.caption(FILTERS[key])

    rows = rows_for(res, key)           # 复用已解析结果，不再读工作簿
    st.markdown(f"**{key}**：{len(rows)} 条（待跟产总数固定 {len(res.rows)} 条）")

    data = table_rows(rows)
    if not data:
        st.info("该筛选下没有命中行。可切换“全部待跟产”查看口径，或核对样表日期列。")
        return

    df = _styled(data)
    st.dataframe(
        df, width="stretch", hide_index=True, height=520,
        column_config={
            "原表行号": st.column_config.NumberColumn("原表行号", width="small",
                                                     help="回查原表用，与工作簿行号一致"),
            "要求交期": st.column_config.TextColumn("要求交期", width="medium"),
            "已报计划交付日期": st.column_config.TextColumn("已报计划交付日期", width="medium"),
            "相差天数": st.column_config.NumberColumn("相差天数", format="%d", width="small",
                                                     help="计划减要求；正数为晚、负数为提前，不可比留空"),
            "状态": st.column_config.TextColumn("状态", width="medium"),
            "日期异常原因": st.column_config.TextColumn("日期异常原因", width="large"),
        },
    )
    st.caption("红色＝计划冲突（晚于要求）；橙/紫＝资料缺口（缺日期或日期不可用）；绿色＝同日或提前。")


def _render_quality_tab(rep: ic.Report, seq: int) -> None:
    c = rep.counts
    fin = c.get(ic.FINISHED, 0)
    pend = c.get(ic.PENDING, 0)
    rev = c.get(ic.REVIEW, 0)
    total = len(rep.details)

    q1, q2, q3, q4 = st.columns(4)
    q1.metric("已结束", f"{fin} 条")
    q2.metric("待跟产", f"{pend} 条")
    q3.metric("待复核", f"{rev} 条")
    q4.metric("识别明细总数", f"{total} 条")
    if fin + pend + rev == total:
        st.caption(f"分类核对：已结束 {fin} + 待跟产 {pend} + 待复核 {rev} = {total}（识别明细总数），一致。")
    else:
        st.error("分类核对不一致：已结束 + 待跟产 + 待复核 与识别明细总数不符。")

    reviews = sorted((d for d in rep.details if d.verdict == ic.REVIEW), key=lambda d: d.row)
    st.divider()
    st.markdown(f"**待复核明细**：{len(reviews)} 条")
    if not reviews:
        st.info("本次没有待复核明细。")
    else:
        cats = Counter(reason_category(d.reason) for d in reviews)
        order = sorted(cats, key=lambda k: (-cats[k], k))
        opt_to_cat = {f"全部原因（{len(reviews)} 条）": None}
        for k in order:
            opt_to_cat[f"{k}（{cats[k]} 条）"] = k
        choice = st.selectbox("按复核原因筛选", list(opt_to_cat),
                              key=f"quality_reason_{seq}")
        cat = opt_to_cat.get(choice)
        shown = reviews if cat is None else [d for d in reviews if reason_category(d.reason) == cat]
        rows = quality_rows(shown)
        if cat:
            st.caption(f"已筛选原因：{cat}；显示 {len(rows)} / {len(reviews)} 条。")
        else:
            st.caption(f"按原表行号升序显示全部 {len(rows)} 条；原因类别见筛选框。")
        st.dataframe(
            rows, width="stretch", hide_index=True, height=420,
            column_config={
                "原表行号": st.column_config.NumberColumn("原表行号", width="small",
                                                         help="回查原表用，与工作簿行号一致"),
                "复核原因": st.column_config.TextColumn("复核原因", width="large"),
                "订单总数": st.column_config.NumberColumn("订单总数", width="small",
                                                         help="仅展示可用的数值，缺失或不可用留空"),
                "未完成数量": st.column_config.NumberColumn("未完成数量", width="small",
                                                           help="仅展示可用的数值，缺失或不可用留空"),
                "重复组号": st.column_config.NumberColumn("重复组号", width="small",
                                                         help="同号多行属同一组；组号仅本次分析内有效"),
            },
        )
        st.caption("重复生产编号保留每一行并按组关联；复核原因只使用既有规则类别与字段名。")

    unrec = sorted(o.row for o in rep.others if o.kind == "无法识别")
    st.divider()
    st.markdown(f"**无法识别行**：{len(unrec)} 行（单独计数，不计入 {total} 条识别明细）")
    if unrec:
        st.dataframe([{"原表行号": r} for r in unrec], width="stretch", hide_index=True,
                     column_config={"原表行号": st.column_config.NumberColumn("原表行号", width="small")})


def _render_analysis(analysis: dict) -> None:
    rep: ic.Report = analysis["rep"]
    res: dr.DueResult = analysis["res"]
    st.caption(f"来源：{analysis['label']}　｜　工作表：{analysis['sheet']}　｜　"
               f"表头行：{rep.header_rows[0]}-{rep.header_rows[-1]}")

    c = res.counts()
    n_unusable = sum(c[k] for k in (dr.ONLY_DUE, dr.ONLY_PLAN, dr.NEITHER))
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("待跟产", f"{len(res.rows)} 条", help="本次统计对象；明细行不等于独立订单")
    m2.metric("计划晚于要求", f"{c['其中计划晚于要求']} 条",
              help=f"最大差值 {c['最大晚交天数']} 天；属于待跟产")
    m3.metric("日期不可比", f"{n_unusable} 条", help="至少一列不是可用日期；属于待跟产")
    m4.metric("另待复核", f"{res.review_count} 条", help="单列统计，不计入上面的待跟产")
    st.caption("日期差按计划日期减要求交期计算，实际交付情况需核对收货记录。")

    st.divider()
    tab_risk, tab_quality = st.tabs(["交期风险清单", "数据质量"])
    with tab_risk:
        _render_risk_tab(res)
    with tab_quality:
        _render_quality_tab(rep, analysis["seq"])


def _init_state(ss) -> None:
    ss.setdefault("source", SOURCES[0])
    ss.setdefault("active_source", SOURCES[0])
    ss.setdefault("analysis", None)
    ss.setdefault("error", "")
    ss.setdefault("upload_sig", None)
    ss.setdefault("upload_cands", None)
    ss.setdefault("upload_bad", [])
    ss.setdefault("seq", 0)
    ss.setdefault(FILTER_KEY, DEFAULT_FILTER)


def _render_instock(ss) -> None:
    """“在制与交期”页：09b 原逻辑整体迁入；未导入时的提前返回只影响本页。"""
    cap_slot = st.empty()

    src = st.radio("数据来源", SOURCES, key="source", horizontal=True)
    if src != ss["active_source"]:
        # 更换来源：清除上一来源的指标、明细与复核结果
        ss["active_source"] = src
        ss["analysis"] = None
        ss["error"] = ""
        ss["upload_sig"] = None
        ss["upload_cands"] = None
        ss["upload_bad"] = []

    if src == SOURCES[0]:
        _sample_controls(ss)
    else:
        _upload_controls(ss)

    an = ss["analysis"]
    top_src = f"{an['label']} · {an['sheet']}" if an else SAMPLE_LABEL
    cap_slot.caption(f"当前页面：交期风险　｜　数据来源：{top_src}")

    if ss["error"]:
        st.error(f"读取失败：{ss['error']}")
        st.caption("可修正文件后直接重试；换表时重新上传 .xlsx 文件。")

    if an is None:
        if not ss["error"]:
            st.info("尚未载入数据。选择来源后点击“载入企业样表”或“导入并检查”；本页只读。")
        return
    _render_analysis(an)


def main() -> None:
    st.set_page_config(page_title="精密加工 · 计划员工作台", layout="wide")
    st.title("精密加工 · 计划员工作台")

    ss = st.session_state
    _init_state(ss)

    tab_instock, tab_res, tab_sched = st.tabs(["在制与交期", "设备与人员", "排程结果"])
    with tab_instock:
        _render_instock(ss)
    with tab_res:
        rp.render(ss)
    with tab_sched:
        sp.render(ss)


if __name__ == "__main__":
    main()
