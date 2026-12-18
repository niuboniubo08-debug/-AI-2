# -*- coding: utf-8 -*-
"""决赛第 09g-1 步｜排产方案的发布前复核、本地版本保存与按版本读取。

范围：仅 09f-3 合成案例（工况 A/B 的原计划、仅借设备、仅借人员）。
只用标准库 sqlite3/json 与既有内核函数；不调用求解器，不读企业工作簿。

数据库
    Path(__file__).resolve().parent / "data" / "plans.sqlite3"（首次发布自动建目录与表）
    单表 plan_versions：
      id INTEGER PRIMARY KEY AUTOINCREMENT  —— 全局版本号（显示 V000001）
      case_code  A/B、run_id、plan_kind base/device/worker、plan_name、published_at（带时区）、
      role、reason、sign_state（待签收）、prev_version_id（同工况上一版，首版为空）、payload（JSON）
    UNIQUE(run_id, plan_kind)：同一轮同一方案重复提交返回已有版本，保留首次记录。
    payload 保存选中方案的完整 snapshot/rows/state/metrics，以及本轮原计划快照与工序、
    冻结行、相对原计划的变动明细与发布时摘要。

对外接口
    review_row(base, row)             发布前复核（独立校验 + 重算交期/变动 + 与预览比对）
    publish_version(...)              复核 → 写事务 → 按 ID 读回回执（重复提交复用已有版本）
    read_version(version_id, db_path) 按版本号读取完整记录（payload 已解析）
    list_versions(db_path)            按版本号升序列出全部记录
    list_summaries(db_path)           按版本号降序列出版本摘要（不解析 payload 正文）
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import plan_compare as pc
import run_step08a as a
import sched_core as sc

DB_PATH = Path(__file__).resolve().parent / "data" / "plans.sqlite3"

DEMO_ROLE = "模拟生产副总"
SIGN_PENDING = "待签收"
SIGN_PENDING_TEXT = "待车间主管签收"
PLAN_KINDS = ("base", "device", "worker")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS plan_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_code TEXT NOT NULL,
    case_label TEXT NOT NULL,
    run_id TEXT NOT NULL,
    plan_kind TEXT NOT NULL,
    plan_name TEXT NOT NULL,
    published_at TEXT NOT NULL,
    role TEXT NOT NULL,
    reason TEXT NOT NULL,
    sign_state TEXT NOT NULL,
    prev_version_id INTEGER,
    payload TEXT NOT NULL,
    UNIQUE (run_id, plan_kind)
)
"""

_INSERT_SQL = (
    "INSERT INTO plan_versions (case_code, case_label, run_id, plan_kind, plan_name,"
    " published_at, role, reason, sign_state, prev_version_id, payload)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

_PREVIEW_NAMES = {
    "on_time": "按时单数",
    "weighted_tardiness": "总加权延期",
    "makespan": "最晚完工分钟",
    "makespan_hhmm": "最晚完工时刻",
    "changed_ops": "变动工序数",
    "tardy_jobs": "剩余延期工单",
}


class PlanStoreError(Exception):
    """发布流程中的可读错误（写入失败、复核未通过、读回失败等）。"""


class PublishRejected(PlanStoreError):
    """参数或复核未通过，未写入任何版本。"""


class ReadBackError(PlanStoreError):
    """版本已写入但按 ID 读回失败。"""


# ---------------------------------------------------------------- 小工具

def version_label(version_id) -> str:
    """整数主键 → 显示用版本号（V000001）。"""
    return f"V{int(version_id):06d}"


def _now_iso() -> str:
    """带时区的当前时间（秒级），例如 2026-12-17T21:00:00+08:00。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _db_file(db_path) -> Path:
    return Path(db_path) if db_path else DB_PATH


def _connect(db: Path, create: bool = False) -> sqlite3.Connection:
    if create:
        db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db), timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(_SCHEMA_SQL)


# ---------------------------------------------------------------- 预览与复核（纯函数）

def preview_summary(metrics: dict, changed_ops) -> dict:
    """交期/变动摘要：按时单数、加权延期、最晚完工、变动道数、剩余延期工单。"""
    metrics = metrics or {}
    per_job = metrics.get("per_job") or {}
    late = []
    for job in sorted(per_job):
        td = per_job[job].get("tardiness")
        if td is not None and td > 0:
            late.append(job)
    return {
        "on_time": metrics.get("on_time"),
        "weighted_tardiness": metrics.get("weighted_tardiness"),
        "makespan": metrics.get("makespan"),
        "makespan_hhmm": metrics.get("makespan_hhmm"),
        "changed_ops": int(changed_ops or 0),
        "tardy_jobs": late,
    }


def preview_of_row(row: dict) -> dict:
    """本轮结果行在对比时给出的预览（行内保存的指标与变动数）。"""
    row = row or {}
    return preview_summary(row.get("metrics"), row.get("changed_ops") or 0)


def _same(a, b) -> bool:
    num = (int, float)
    if isinstance(a, num) and isinstance(b, num) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(float(a) - float(b)) < 1e-6
    return a == b


def _diff_preview(stored: dict, now: dict) -> list:
    """比较预览与重算结果，返回中文差异描述列表。"""
    out = []
    for key, name in _PREVIEW_NAMES.items():
        s, n = stored.get(key), now.get(key)
        if not _same(s, n):
            if key == "tardy_jobs":
                s_txt = "、".join(s or []) or "无"
                n_txt = "、".join(n or []) or "无"
                out.append(f"{name} {s_txt}→{n_txt}")
            else:
                out.append(f"{name} {s}→{n}")
    return out


def review_row(base: dict, row: dict) -> dict:
    """发布前复核：独立校验人机/顺序/日历/冻结，并重算交期与变动，与预览比对。

    返回 {"ok", "problems", "metrics", "changes", "frozen_rows", "preview"}。
    不访问数据库、不调用求解器。
    """
    problems = []
    out = {"ok": False, "problems": problems, "metrics": None, "changes": None,
           "frozen_rows": None, "preview": None}
    if not row or not row.get("usable") or not row.get("plan"):
        problems.append("所选方案不可用，不能发布")
        return out
    plan = row["plan"]
    snap = plan.get("snapshot")
    rows = plan.get("rows")
    if not snap or not rows:
        problems.append("所选方案缺少快照或工序行，请重新对比")
        return out
    state = plan.get("state") or {}
    if not state.get("usable"):
        problems.append("方案状态为不可用，请重新对比")
    if not base or not base.get("snapshot") or base.get("rows") is None:
        problems.append("本轮原计划结果缺失，请重新对比")
        return out
    try:
        frozen = a.frozen_rows(base["snapshot"])
    except Exception as exc:  # noqa: BLE001
        problems.append(f"冻结行无法生成（{type(exc).__name__}），请重新对比")
        return out
    out["frozen_rows"] = frozen
    try:
        problems.extend(sc.validate(snap, rows, frozen_rows=frozen))
    except Exception as exc:  # noqa: BLE001
        problems.append(f"独立校验异常（{type(exc).__name__}），请重新对比")
    try:
        metrics = pc.plan_metrics(snap, rows)
        changes = sc.changes(base["snapshot"], base["rows"], rows)
    except Exception as exc:  # noqa: BLE001
        problems.append(f"交期或变动复核异常（{type(exc).__name__}），请重新对比")
        return out
    out["metrics"] = metrics
    out["changes"] = changes
    now_prev = preview_summary(metrics, len(changes))
    out["preview"] = now_prev

    diffs = _diff_preview(preview_of_row(row), now_prev)
    if diffs:
        problems.append("复核结果与预览不一致（" + "；".join(diffs) + "），请重新对比")
    plan_metrics_stored = plan.get("metrics")
    if not plan_metrics_stored:
        problems.append("所选方案缺少指标数据，请重新对比")
    else:
        plan_prev = preview_summary(plan_metrics_stored, len(changes))
        diffs2 = _diff_preview(plan_prev, now_prev)
        if diffs2:
            problems.append("方案保存的指标与重算结果不一致（" + "；".join(diffs2) + "），请重新对比")
    out["ok"] = not problems
    return out


# ---------------------------------------------------------------- 记录读写

def _record(row: sqlite3.Row, duplicate: bool = False) -> dict:
    d = dict(row)
    payload = json.loads(d["payload"]) if d.get("payload") else {}
    prev_id = d.get("prev_version_id")
    return {
        "version_id": int(d["id"]),
        "version": version_label(d["id"]),
        "case_code": d["case_code"],
        "case_label": d["case_label"],
        "run_id": d["run_id"],
        "kind": d["plan_kind"],
        "plan_name": d["plan_name"],
        "published_at": d["published_at"],
        "role": d["role"],
        "reason": d["reason"],
        "sign_state": d["sign_state"],
        "prev_version_id": int(prev_id) if prev_id else None,
        "prev_version": version_label(prev_id) if prev_id else None,
        "payload": payload,
        "duplicate": bool(duplicate),
    }


def read_version(version_id, db_path=None):
    """按版本号（整数主键）读取完整记录；不存在或库表缺失返回 None。"""
    db = _db_file(db_path)
    if not db.exists():
        return None
    try:
        conn = _connect(db)
    except sqlite3.Error:
        return None
    try:
        row = conn.execute("SELECT * FROM plan_versions WHERE id=?", (int(version_id),)).fetchone()
    except (sqlite3.Error, ValueError, TypeError):
        return None
    finally:
        conn.close()
    return _record(row) if row is not None else None


def list_versions(db_path=None) -> list:
    """按版本号升序列出全部记录（不含 payload 之外的额外处理）。"""
    db = _db_file(db_path)
    if not db.exists():
        return []
    conn = _connect(db)
    try:
        rows = conn.execute("SELECT * FROM plan_versions ORDER BY id ASC").fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    return [_record(r) for r in rows]


def list_summaries(db_path=None) -> list:
    """按版本号降序列出摘要（不解析 payload 正文）；缺库、缺表或不可读时返回 []。

    供历史页列表/筛选使用：只读版本元信息，选中某版后再用 read_version() 取正文。
    """
    db = _db_file(db_path)
    if not db.exists():
        return []
    try:
        conn = _connect(db)
    except sqlite3.Error:
        return []
    try:
        rows = conn.execute(
            "SELECT id, case_code, case_label, run_id, plan_kind, plan_name,"
            " published_at, role, reason, sign_state, prev_version_id"
            " FROM plan_versions ORDER BY id DESC"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        prev_id = d.get("prev_version_id")
        out.append({
            "version_id": int(d["id"]),
            "version": version_label(d["id"]),
            "case_code": d["case_code"],
            "case_label": d["case_label"],
            "run_id": d["run_id"],
            "kind": d["plan_kind"],
            "plan_name": d["plan_name"],
            "published_at": d["published_at"],
            "role": d["role"],
            "reason": d["reason"],
            "sign_state": d["sign_state"],
            "prev_version_id": int(prev_id) if prev_id else None,
            "prev_version": version_label(prev_id) if prev_id else None,
        })
    return out


def _find_existing(conn: sqlite3.Connection, run_id: str, kind: str):
    return conn.execute(
        "SELECT * FROM plan_versions WHERE run_id=? AND plan_kind=?", (run_id, kind)
    ).fetchone()


# ---------------------------------------------------------------- 发布

def publish_version(*, case_code: str, case_label: str, run_id: str, row: dict, base: dict,
                    reason: str, role: str = DEMO_ROLE, db_path=None, now=None) -> dict:
    """复核并发布选中方案。

    - 未填原因 / 方案不可用 / 复核未通过：抛 PublishRejected，不打开数据库（零写入）。
    - 同一 (run_id, plan_kind) 已存在：返回该版本（duplicate=True），不新增记录。
    - 写入失败：回滚，抛 PlanStoreError；调用方可保留试算结果并重试。
    - 提交成功后按 ID 读回回执；读回失败抛 ReadBackError（重试会复用已有版本）。
    """
    reason = (reason or "").strip()
    if not reason:
        raise PublishRejected("请先填写发布原因，再点击“确认发布”。")
    if not run_id:
        raise PublishRejected("缺少本轮轮次标识，请重新点击“一键对比”后再发布。")
    if not row or not row.get("usable") or not row.get("plan"):
        raise PublishRejected("所选方案不可用，不能发布。")
    kind = row.get("kind")
    if kind not in PLAN_KINDS:
        raise PublishRejected("未知的方案类型，不能发布。")
    if not case_code:
        raise PublishRejected("缺少工况编号，不能发布。")

    review = review_row(base, row)
    if not review["ok"]:
        raise PublishRejected("发布前复核未通过：" + "；".join(review["problems"]) + "。请重新对比后再发布。")

    plan = row["plan"]
    label = row.get("label") or plan.get("label") or kind
    db = _db_file(db_path)
    try:
        conn = _connect(db, create=True)
    except (sqlite3.Error, OSError) as exc:
        raise PlanStoreError(f"数据库无法打开（{type(exc).__name__}），未保存任何版本；请重试。") from exc
    try:
        try:
            ensure_schema(conn)
        except sqlite3.Error as exc:
            raise PlanStoreError(f"数据库表无法创建（{exc}），未保存任何版本；请重试。") from exc

        # 同一轮同一方案：返回已有版本，保留首次记录
        existing = _find_existing(conn, run_id, kind)
        if existing is not None:
            return _record(existing, duplicate=True)

        published_at = now or _now_iso()
        payload = {
            "case_code": case_code,
            "case_label": case_label,
            "run_id": run_id,
            "plan_kind": kind,
            "plan_name": label,
            "published_at": published_at,
            "role": role,
            "reason": reason,
            "snapshot": plan.get("snapshot"),
            "rows": plan.get("rows"),
            "state": plan.get("state"),
            "metrics": review["metrics"],
            "base_snapshot": base.get("snapshot"),
            "base_rows": base.get("rows"),
            "frozen_rows": review["frozen_rows"],
            "changes": review["changes"],
            "preview": review["preview"],
        }
        payload_text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

        vid = None
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = _find_existing(conn, run_id, kind)
            if existing is not None:
                conn.execute("COMMIT")
                return _record(existing, duplicate=True)
            prev = conn.execute(
                "SELECT id FROM plan_versions WHERE case_code=? ORDER BY id DESC LIMIT 1",
                (case_code,),
            ).fetchone()
            prev_id = int(prev["id"]) if prev is not None else None
            cur = conn.execute(
                _INSERT_SQL,
                (case_code, case_label, run_id, kind, label, published_at, role, reason,
                 SIGN_PENDING, prev_id, payload_text),
            )
            vid = int(cur.lastrowid)
            conn.execute("COMMIT")
        except sqlite3.Error as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise PlanStoreError(
                f"写入数据库失败（{exc}），未保存任何版本；试算结果仍保留，可重试。"
            ) from exc
    finally:
        conn.close()

    # 提交成功后按 ID 读回回执
    try:
        rec = read_version(vid, db)
    except sqlite3.Error as exc:
        raise ReadBackError(
            f"版本 {version_label(vid)} 已提交但读回失败（{exc}）；请核对或重试，"
            "同一轮次与方案重试会复用该版本。") from exc
    if rec is None:
        raise ReadBackError(
            f"版本 {version_label(vid)} 已提交但读回失败；请核对或重试，"
            "同一轮次与方案重试会复用该版本。")
    return rec
