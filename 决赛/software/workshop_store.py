# -*- coding: utf-8 -*-
"""决赛第 10b-1 / 10b-2 / 10b-3 步｜车间主管签收、工序开工、暂停恢复与完工报工（SQLite 持久化）。

四件事：
  * 模拟车间主管签收最新发布版：沿用 plan_versions.sign_state（待签收 → 已签收），
    另存签收角色与时间到 version_signoffs（version_id 主键）。
  * 工人按发布版任务确认开工：记录实际开工时间到 task_starts，
    (version_id, job, seq) 联合唯一，人员与设备取自核验后的任务，不信任前端传值。
  * 10b-2 工序完工报工：工人录入本次完成总数 / 合格数 / 不合格数，记录实际完工时间
    到 task_completions，(version_id, job, seq) 联合主键；人机取自已保存的开工记录。
    完工后该任务不再占用该版人员与设备（start_task 只按未完工的开工记录判占用）。
  * 10b-3 设备故障 / 其他暂停与恢复：每次暂停在 task_pauses 独立一行（自增 pause_id），
    保存原因、暂停时间、暂停时累计已做件数（可空）、恢复时间与故障恢复确认结果；
    SQLite 部分唯一索引保证同一任务至多一条 resumed_at IS NULL 的暂停记录。
    仅“已开工”可暂停、仅“已暂停”可恢复；暂停/恢复期间仍占用人机，仅成功完工释放；
    “设备故障”恢复必须勾选确认（设备已复位、试切合格、产能已恢复）并留存；
    complete_task 在事务中拦截暂停中直接完工、校验总数不低于已知累计、完工不早于最后恢复。

写入保护（签收 / 开工 / 完工一致）：
  同一连接 `BEGIN IMMEDIATE` 事务；事务内重新核对全库最大整数 version_id 与提交版本
  （旧页面遇到新发布 → “版本已更新”，禁止把旧点击转给新版）→ ps._record() 读取 +
  hp.verify_record() 核验 → 重复请求先识别并返回首次结果（保留首次时间）→
  签收检查 / 任务身份、计划状态、冻结检查 / 同版未完工的人机占用检查 →
  首次有效写入时才按需建表 → 插入并提交；任何异常整笔回滚。
读操作不建表、不写入，兼容只有 plan_versions 的旧库。
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime

import plan_history as hp
import plan_store as ps

SIGN_ROLE = "模拟车间主管"
SIGN_SIGNED = "已签收"
STARTED = "已开工"
PAUSED = "已暂停"
COMPLETED = "已完工"
NOT_STARTED = "未报工"

FAULT_REASON = "设备故障"
OTHER_REASON = "其他暂停"
PAUSE_REASONS = (FAULT_REASON, OTHER_REASON)
FAULT_CONFIRM_TEXT = "设备已复位、试切合格、产能已恢复"

TABLE_SIGNOFFS = "version_signoffs"
TABLE_STARTS = "task_starts"
TABLE_COMPLETIONS = "task_completions"
TABLE_PAUSES = "task_pauses"

_SCHEMA_SIGNOFFS = """
CREATE TABLE IF NOT EXISTS version_signoffs (
    version_id INTEGER PRIMARY KEY,
    role TEXT NOT NULL,
    signed_at TEXT NOT NULL
)
"""

_SCHEMA_STARTS = """
CREATE TABLE IF NOT EXISTS task_starts (
    version_id INTEGER NOT NULL,
    job TEXT NOT NULL,
    seq INTEGER NOT NULL,
    worker TEXT NOT NULL,
    machine TEXT NOT NULL,
    started_at TEXT NOT NULL,
    PRIMARY KEY (version_id, job, seq)
)
"""

_SCHEMA_COMPLETIONS = """
CREATE TABLE IF NOT EXISTS task_completions (
    version_id INTEGER NOT NULL,
    job TEXT NOT NULL,
    seq INTEGER NOT NULL,
    worker TEXT NOT NULL,
    machine TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    total INTEGER NOT NULL,
    qualified INTEGER NOT NULL,
    unqualified INTEGER NOT NULL,
    PRIMARY KEY (version_id, job, seq)
)
"""

_SCHEMA_PAUSES = """
CREATE TABLE IF NOT EXISTS task_pauses (
    pause_id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id INTEGER NOT NULL,
    job TEXT NOT NULL,
    seq INTEGER NOT NULL,
    reason TEXT NOT NULL,
    paused_at TEXT NOT NULL,
    done_qty INTEGER,
    resumed_at TEXT,
    fault_confirm TEXT
)
"""

# SQLite 部分唯一索引：同一任务至多一条尚未恢复（resumed_at IS NULL）的暂停记录
_SCHEMA_PAUSES_OPEN_IDX = """
CREATE UNIQUE INDEX IF NOT EXISTS ux_task_pauses_open
ON task_pauses(version_id, job, seq) WHERE resumed_at IS NULL
"""


class WorkshopError(Exception):
    """车间签收/开工的可读错误（未签收、版本已更新、占用冲突、核验失败、写入失败等）。"""


# ---------------------------------------------------------------- 只读查询（缺表/缺库返回空）

def _db_file(db_path):
    return ps._db_file(db_path)


def _table_exists(conn, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def get_signoff(version_id, db_path=None):
    """返回该版本签收记录 {version_id, role, signed_at}；未签收、缺表、缺库返回 None。"""
    db = _db_file(db_path)
    if not db.exists():
        return None
    try:
        conn = ps._connect(db)
    except sqlite3.Error:
        return None
    try:
        if not _table_exists(conn, TABLE_SIGNOFFS):
            return None
        row = conn.execute(
            "SELECT version_id, role, signed_at FROM version_signoffs WHERE version_id=?",
            (int(version_id),),
        ).fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    if row is None:
        return None
    return {"version_id": int(row["version_id"]), "role": row["role"], "signed_at": row["signed_at"]}


def starts_for_version(version_id, db_path=None) -> dict:
    """返回同一发布版的开工记录：{(job, seq): {worker, machine, started_at}}。

    只用于按 (version_id, job, seq) 判断报工状态与占用；缺表、缺库返回 {}。
    """
    db = _db_file(db_path)
    if not db.exists():
        return {}
    try:
        conn = ps._connect(db)
    except sqlite3.Error:
        return {}
    try:
        if not _table_exists(conn, TABLE_STARTS):
            return {}
        rows = conn.execute(
            "SELECT job, seq, worker, machine, started_at FROM task_starts WHERE version_id=?",
            (int(version_id),),
        ).fetchall()
    except sqlite3.Error:
        return {}
    finally:
        conn.close()
    return {
        (str(r["job"]), int(r["seq"])): {
            "worker": r["worker"],
            "machine": r["machine"],
            "started_at": r["started_at"],
        }
        for r in rows
    }


def completions_for_version(version_id, db_path=None) -> dict:
    """返回同一发布版的完工记录：{(job, seq): {worker, machine, completed_at, total, qualified, unqualified}}。

    只用于判断报工状态与资源是否已释放；缺表、缺库返回 {}（读操作不建表）。
    """
    db = _db_file(db_path)
    if not db.exists():
        return {}
    try:
        conn = ps._connect(db)
    except sqlite3.Error:
        return {}
    try:
        if not _table_exists(conn, TABLE_COMPLETIONS):
            return {}
        rows = conn.execute(
            "SELECT job, seq, worker, machine, completed_at, total, qualified, unqualified"
            " FROM task_completions WHERE version_id=?",
            (int(version_id),),
        ).fetchall()
    except sqlite3.Error:
        return {}
    finally:
        conn.close()
    return {
        (str(r["job"]), int(r["seq"])): {
            "worker": r["worker"],
            "machine": r["machine"],
            "completed_at": r["completed_at"],
            "total": int(r["total"]),
            "qualified": int(r["qualified"]),
            "unqualified": int(r["unqualified"]),
        }
        for r in rows
    }


def active_starts_for_version(version_id, db_path=None) -> dict:
    """返回尚未完工的开工记录（结构同 starts_for_version）；已完工任务不再占用人员与设备。"""
    starts = starts_for_version(version_id, db_path=db_path)
    if not starts:
        return {}
    done = completions_for_version(version_id, db_path=db_path)
    return {k: v for k, v in starts.items() if k not in done}


def _pause_dict(r) -> dict:
    return {
        "pause_id": int(r["pause_id"]),
        "version_id": int(r["version_id"]),
        "job": str(r["job"]),
        "seq": int(r["seq"]),
        "reason": str(r["reason"]),
        "paused_at": str(r["paused_at"]),
        "done_qty": None if r["done_qty"] is None else int(r["done_qty"]),
        "resumed_at": None if r["resumed_at"] is None else str(r["resumed_at"]),
        "fault_confirm": None if r["fault_confirm"] is None else str(r["fault_confirm"]),
    }


def pauses_for_version(version_id, db_path=None) -> list:
    """返回同一发布版全部暂停记录（按 pause_id 升序）；缺表、缺库返回 []（读操作不建表）。"""
    db = _db_file(db_path)
    if not db.exists():
        return []
    try:
        conn = ps._connect(db)
    except sqlite3.Error:
        return []
    try:
        if not _table_exists(conn, TABLE_PAUSES):
            return []
        rows = conn.execute(
            "SELECT pause_id, version_id, job, seq, reason, paused_at, done_qty,"
            " resumed_at, fault_confirm FROM task_pauses WHERE version_id=? ORDER BY pause_id",
            (int(version_id),),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    return [_pause_dict(r) for r in rows]


# ---------------------------------------------------------------- 事务内校验

def _max_version(conn) -> int | None:
    row = conn.execute("SELECT MAX(CAST(id AS INTEGER)) FROM plan_versions").fetchone()
    if row is None or row[0] is None:
        return None
    return int(row[0])


def _check_latest(conn, version_id: int) -> None:
    latest = _max_version(conn)
    label = ps.version_label(version_id)
    if latest is None:
        raise WorkshopError("尚无已发布版本，无法操作。")
    if int(latest) != int(version_id):
        raise WorkshopError(
            f"版本已更新：当前最新发布版为 {ps.version_label(latest)}，您正在操作旧版 {label}；"
            "请刷新页面后再试（旧版数据保留，可另行查看）。"
        )


def _load_verified(conn, version_id: int) -> tuple[dict, dict]:
    label = ps.version_label(version_id)
    row = conn.execute("SELECT * FROM plan_versions WHERE id=?", (int(version_id),)).fetchone()
    if row is None:
        raise WorkshopError(f"版本 {label} 不存在或数据库不可读。")
    try:
        rec = ps._record(row)
    except Exception as exc:  # noqa: BLE001 —— 正文 JSON 损坏等
        raise WorkshopError(f"版本 {label} 核验失败：正文读取失败（{type(exc).__name__}）。")
    ok, info, err = hp.verify_record(rec, version_id=int(version_id))
    if not ok:
        raise WorkshopError(f"版本 {label} 核验失败：{err}")
    return rec, info


def _now(now=None) -> str:
    if now is None:
        return ps._now_iso()
    if isinstance(now, datetime):
        return now.isoformat(timespec="seconds")
    return str(now)


def _task_pause_rows(conn, vid: int, job_s: str, seq_i: int) -> list:
    if not _table_exists(conn, TABLE_PAUSES):
        return []
    return conn.execute(
        "SELECT pause_id, version_id, job, seq, reason, paused_at, done_qty,"
        " resumed_at, fault_confirm FROM task_pauses"
        " WHERE version_id=? AND job=? AND seq=? ORDER BY pause_id",
        (vid, job_s, seq_i),
    ).fetchall()


def _known_done_qty(rows) -> int:
    """此前已知累计已做件数（各次暂停快照的最大值；未知不算）。"""
    vals = [int(r["done_qty"]) for r in rows if r["done_qty"] is not None]
    return max(vals) if vals else 0


def _optional_qty(value, name: str):
    """可空类型数量：None / 空字符串表示未知；其余按非负整数校验。"""
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    return _parse_count(value, name)


def _open_pause_row(rows):
    for r in rows:
        if r["resumed_at"] is None:
            return r
    return None


def _rollback(conn) -> None:
    try:
        conn.rollback()
    except sqlite3.Error:
        pass


def _open(db):
    if not db.exists():
        return None
    try:
        return ps._connect(db)
    except sqlite3.Error as exc:
        raise WorkshopError(f"数据库不可读（{type(exc).__name__}）。")


# ---------------------------------------------------------------- 签收

def signoff_version(version_id, db_path=None, now=None) -> dict:
    """模拟车间主管签收指定发布版（整版签收，与任务表筛选无关）。

    成功返回 {version_id, version, role, signed_at, duplicate}；
    重复签收返回首次记录（保留首次角色与时间）；任何异常抛 WorkshopError 且不落半条记录。
    """
    vid = int(version_id)
    conn = _open(_db_file(db_path))
    if conn is None:
        raise WorkshopError("数据库不存在，尚无已发布版本，无法签收。")
    try:
        conn.execute("BEGIN IMMEDIATE")
        _check_latest(conn, vid)
        rec, _info = _load_verified(conn, vid)
        if _table_exists(conn, TABLE_SIGNOFFS):
            row = conn.execute(
                "SELECT role, signed_at FROM version_signoffs WHERE version_id=?", (vid,)
            ).fetchone()
            if row is not None:
                _rollback(conn)
                return {"version_id": vid, "version": ps.version_label(vid), "role": row["role"],
                        "signed_at": row["signed_at"], "duplicate": True}
        if rec.get("sign_state") != ps.SIGN_PENDING:
            raise WorkshopError(
                f"版本 {ps.version_label(vid)} 当前签收状态为“{hp.sign_text(rec.get('sign_state'))}”，"
                "没有可签收的待签收记录。"
            )
        # 首次有效写入：按需建表
        conn.execute(_SCHEMA_SIGNOFFS)
        ts = _now(now)
        conn.execute("UPDATE plan_versions SET sign_state=? WHERE id=?", (SIGN_SIGNED, vid))
        conn.execute(
            "INSERT INTO version_signoffs (version_id, role, signed_at) VALUES (?, ?, ?)",
            (vid, SIGN_ROLE, ts),
        )
        conn.commit()
        return {"version_id": vid, "version": ps.version_label(vid), "role": SIGN_ROLE,
                "signed_at": ts, "duplicate": False}
    except WorkshopError:
        _rollback(conn)
        raise
    except sqlite3.Error as exc:
        _rollback(conn)
        raise WorkshopError(f"签收写入失败（{type(exc).__name__}）：{exc}")
    finally:
        conn.close()


# ---------------------------------------------------------------- 开工

def _locate_task(info: dict, job: str, seq: int):
    """从核验后的方案定位工序任务（复用 schedule_page.op_table 的排序、状态判断）。"""
    import schedule_page as sp  # 局部导入，避免与 schedule_page → workshop_tasks 的顶层循环
    ops = sp.op_table(info["plan"])
    hit = ops[(ops["工单"].astype(str) == str(job)) & (ops["工序号"].astype(int) == int(seq))]
    if len(hit) == 0:
        raise WorkshopError(
            f"任务不存在：版本 {info['meta'].get('version') or ''} / 工单 {job} 第 {seq} 道。"
        )
    if len(hit) > 1:
        raise WorkshopError(f"任务标识重复：工单 {job} 第 {seq} 道在方案中出现 {len(hit)} 次，不能报工。")
    return hit.iloc[0]


def start_task(version_id, job, seq, db_path=None, now=None) -> dict:
    """工人确认开工：在发布版中定位任务，人员/设备取自核验后的任务，写入实际开工时间。

    成功返回 {version_id, version, job, seq, worker, machine, started_at, duplicate}。
    重复提交同一任务返回首次记录（保留首次时间，先于占用检查）；任何异常抛 WorkshopError。
    """
    vid = int(version_id)
    job_s = str(job)
    try:
        seq_i = int(seq)
    except (TypeError, ValueError):
        raise WorkshopError(f"工序号无效：{seq!r}。")
    conn = _open(_db_file(db_path))
    if conn is None:
        raise WorkshopError("数据库不存在，尚无已发布版本，无法开工。")
    try:
        conn.execute("BEGIN IMMEDIATE")
        _check_latest(conn, vid)
        rec, info = _load_verified(conn, vid)
        label = ps.version_label(vid)

        # 1) 先识别重复（保留首次结果与首次时间），再判签收/状态/占用
        if _table_exists(conn, TABLE_STARTS):
            row = conn.execute(
                "SELECT worker, machine, started_at FROM task_starts"
                " WHERE version_id=? AND job=? AND seq=?",
                (vid, job_s, seq_i),
            ).fetchone()
            if row is not None:
                _rollback(conn)
                return {"version_id": vid, "version": label, "job": job_s, "seq": seq_i,
                        "worker": row["worker"], "machine": row["machine"],
                        "started_at": row["started_at"], "duplicate": True}

        # 2) 签收核对（沿用 plan_versions.sign_state + 签收表）
        signoff = None
        if _table_exists(conn, TABLE_SIGNOFFS):
            r = conn.execute(
                "SELECT role, signed_at FROM version_signoffs WHERE version_id=?", (vid,)
            ).fetchone()
            if r is not None:
                signoff = {"role": r["role"], "signed_at": r["signed_at"]}
        if rec.get("sign_state") != SIGN_SIGNED or signoff is None:
            raise WorkshopError(
                f"版本 {label} 尚未签收（{hp.sign_text(rec.get('sign_state'))}），"
                "请先由车间主管签收后再开工。"
            )

        # 3) 任务身份、计划状态与冻结（都来自核验后的方案）
        t = _locate_task(info, job_s, seq_i)
        state = str(t["状态"])
        frozen = str(t["冻结"])
        if frozen == "冻结":
            raise WorkshopError(
                f"{label} / 工单 {job_s} 第 {seq_i} 道为冻结工序（计划状态“{state}”），不能开工。"
            )
        if state != "待开工":
            raise WorkshopError(
                f"{label} / 工单 {job_s} 第 {seq_i} 道计划状态为“{state}”，"
                "只是按快照事件时刻推算，不能生成开工实绩。"
            )
        worker = str(t["人员"])
        machine = str(t["设备"])
        if not worker or not machine:
            raise WorkshopError(f"{label} / 工单 {job_s} 第 {seq_i} 道缺少计划人员或设备，不能开工。")

        # 4) 同一发布版未完工任务的人机占用（人员或设备任一冲突即拦截；已完工任务已释放资源）
        conflicts = []
        if _table_exists(conn, TABLE_STARTS):
            completed = set()
            if _table_exists(conn, TABLE_COMPLETIONS):
                completed = {
                    (str(c["job"]), int(c["seq"]))
                    for c in conn.execute(
                        "SELECT job, seq FROM task_completions WHERE version_id=?", (vid,)
                    ).fetchall()
                }
            rows = conn.execute(
                "SELECT job, seq, worker, machine FROM task_starts WHERE version_id=?", (vid,)
            ).fetchall()
            for r in rows:
                if (str(r["job"]), int(r["seq"])) in completed:
                    continue
                if str(r["machine"]) == machine:
                    conflicts.append(
                        f"设备 {machine} 已被工单 {r['job']} 第 {int(r['seq'])} 道占用"
                    )
                if str(r["worker"]) == worker:
                    conflicts.append(
                        f"人员 {worker} 已被工单 {r['job']} 第 {int(r['seq'])} 道占用"
                    )
        if conflicts:
            raise WorkshopError(
                "人机占用冲突：" + "；".join(conflicts)
                + f"。需等待占用任务完工释放后再开工 {job_s} 第 {seq_i} 道。"
            )

        # 5) 首次有效写入：按需建表并记录
        conn.execute(_SCHEMA_STARTS)
        ts = _now(now)
        conn.execute(
            "INSERT INTO task_starts (version_id, job, seq, worker, machine, started_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (vid, job_s, seq_i, worker, machine, ts),
        )
        conn.commit()
        return {"version_id": vid, "version": label, "job": job_s, "seq": seq_i,
                "worker": worker, "machine": machine, "started_at": ts, "duplicate": False}
    except WorkshopError:
        _rollback(conn)
        raise
    except sqlite3.Error as exc:
        _rollback(conn)
        raise WorkshopError(f"开工写入失败（{type(exc).__name__}）：{exc}")
    finally:
        conn.close()


# ---------------------------------------------------------------- 完工报工（10b-2）

def _parse_count(value, name: str) -> int:
    """非负整数校验：拒绝布尔值、负数、小数、空值与不可解析文本；纯数字字符串可接受。"""
    if value is None:
        raise WorkshopError(f"{name}不能为空，必须是非负整数。")
    if isinstance(value, bool):
        raise WorkshopError(f"{name}必须是非负整数，不接受布尔值。")
    if isinstance(value, int):
        n = value
    elif isinstance(value, float):
        raise WorkshopError(f"{name}必须是非负整数，不接受小数：{value!r}。")
    elif isinstance(value, str):
        s = value.strip()
        if not s:
            raise WorkshopError(f"{name}不能为空，必须是非负整数。")
        if s.startswith("-"):
            raise WorkshopError(f"{name}必须是非负整数，不接受负数：{s}。")
        if re.fullmatch(r"[0-9]+", s) is None:
            raise WorkshopError(f"{name}必须是非负整数（不接受小数、符号或空值），收到“{s}”。")
        n = int(s)
    else:
        raise WorkshopError(f"{name}必须是非负整数，收到 {value!r}。")
    if n < 0:
        raise WorkshopError(f"{name}必须是非负整数，不接受负数：{n}。")
    return n


def validate_counts(total, qualified, unqualified):
    """校验三个数量并返回 (完成总数, 合格数, 不合格数) 整数三元组；失败抛 WorkshopError。"""
    total_n = _parse_count(total, "完成总数")
    qual_n = _parse_count(qualified, "合格数量")
    bad_n = _parse_count(unqualified, "不合格数量")
    if total_n <= 0:
        raise WorkshopError("完成总数必须大于 0。")
    if total_n != qual_n + bad_n:
        raise WorkshopError(
            f"数量不相等：完成总数 {total_n} 必须等于合格数量 {qual_n} + 不合格数量 {bad_n}"
            f"（={qual_n + bad_n}）。"
        )
    return total_n, qual_n, bad_n


def _parse_aware_time(text, name: str):
    try:
        dt = datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        raise WorkshopError(f"{name}格式无效（{text!r}），需为带时区的本地时间。")
    if dt.tzinfo is None:
        raise WorkshopError(f"{name}必须带时区信息（{text}）。")
    return dt


def complete_task(version_id, job, seq, total, qualified, unqualified,
                  db_path=None, now=None) -> dict:
    """工序完工报工（可单独测试）。

    同一个 BEGIN IMMEDIATE 事务内重新核对：目标仍为全库最新版本、版本正文有效、
    已由主管签收、该任务存在有效开工记录且尚未完工；数量为非负整数，完成总数 > 0
    且 = 合格数 + 不合格数；实际完工时刻为带时区本地时间，不早于已记录的实际开工时间。
    人、设备取自已保存的开工记录，不接受前端传值。完全重复的请求返回首次记录
    （duplicate=True，不新增行、不改首次时间）；不同数量拒绝覆盖；任何失败整笔回滚。
    """
    vid = int(version_id)
    job_s = str(job)
    try:
        seq_i = int(seq)
    except (TypeError, ValueError):
        raise WorkshopError(f"工序号无效：{seq!r}。")
    conn = _open(_db_file(db_path))
    if conn is None:
        raise WorkshopError("数据库不存在，尚无已发布版本，无法完工。")
    try:
        conn.execute("BEGIN IMMEDIATE")
        _check_latest(conn, vid)
        rec, info = _load_verified(conn, vid)
        label = ps.version_label(vid)

        # 1) 签收核对（沿用 plan_versions.sign_state + 签收表）
        signoff = None
        if _table_exists(conn, TABLE_SIGNOFFS):
            r = conn.execute(
                "SELECT role, signed_at FROM version_signoffs WHERE version_id=?", (vid,)
            ).fetchone()
            if r is not None:
                signoff = {"role": r["role"], "signed_at": r["signed_at"]}
        if rec.get("sign_state") != SIGN_SIGNED or signoff is None:
            raise WorkshopError(
                f"版本 {label} 尚未签收（{hp.sign_text(rec.get('sign_state'))}），"
                "请先由车间主管签收后再完工。"
            )

        # 2) 任务身份（来自核验后的方案）
        _locate_task(info, job_s, seq_i)

        # 3) 有效开工记录（人、设备取自已保存的开工记录，不信任前端）
        srow = None
        if _table_exists(conn, TABLE_STARTS):
            srow = conn.execute(
                "SELECT worker, machine, started_at FROM task_starts"
                " WHERE version_id=? AND job=? AND seq=?",
                (vid, job_s, seq_i),
            ).fetchone()
        if srow is None:
            raise WorkshopError(f"{label} / 工单 {job_s} 第 {seq_i} 道尚未开工，不能完工。请先确认开工。")
        worker = str(srow["worker"])
        machine = str(srow["machine"])
        started_at = str(srow["started_at"])
        if not worker or not machine:
            raise WorkshopError(f"{label} / 工单 {job_s} 第 {seq_i} 道开工记录缺少人员或设备，不能完工。")

        # 3b) 数量校验放在版本/签收/任务/开工核对之后：旧页面提交时优先提示版本已更新
        total_n, qual_n, bad_n = validate_counts(total, qualified, unqualified)

        # 4) 已有完工记录：完全重复返回首次记录；不同数量拒绝覆盖
        if _table_exists(conn, TABLE_COMPLETIONS):
            crow = conn.execute(
                "SELECT worker, machine, completed_at, total, qualified, unqualified"
                " FROM task_completions WHERE version_id=? AND job=? AND seq=?",
                (vid, job_s, seq_i),
            ).fetchone()
            if crow is not None:
                same = (
                    int(crow["total"]) == total_n
                    and int(crow["qualified"]) == qual_n
                    and int(crow["unqualified"]) == bad_n
                )
                if same:
                    _rollback(conn)
                    return {"version_id": vid, "version": label, "job": job_s, "seq": seq_i,
                            "worker": worker, "machine": machine, "started_at": started_at,
                            "completed_at": crow["completed_at"], "total": int(crow["total"]),
                            "qualified": int(crow["qualified"]),
                            "unqualified": int(crow["unqualified"]), "duplicate": True}
                raise WorkshopError(
                    f"{label} / 工单 {job_s} 第 {seq_i} 道已完工（实际完工时间 {crow['completed_at']}："
                    f"完成 {int(crow['total'])}、合格 {int(crow['qualified'])}、"
                    f"不合格 {int(crow['unqualified'])}），不能以不同数量覆盖；请查询已有完工记录。"
                )

        # 4b) 10b-3 暂停：仅“已开工”可完工；“已暂停”拦截直接完工；
        #     总数不得低于暂停时已知累计已做件数；完工不得早于最后一次恢复
        prows = _task_pause_rows(conn, vid, job_s, seq_i)
        open_row = _open_pause_row(prows)
        if open_row is not None:
            raise WorkshopError(
                f"{label} / 工单 {job_s} 第 {seq_i} 道当前处于暂停状态（暂停记录 #{int(open_row['pause_id'])}，"
                f"原因 {open_row['reason']}，暂停时间 {open_row['paused_at']}），不能直接完工；请先恢复。"
            )
        known = _known_done_qty(prows)
        if int(total_n) < known:
            raise WorkshopError(
                f"完成总数 {total_n} 低于暂停时已累计的 {known} 件，不能完工。"
            )

        # 5) 实际完工时刻：本地带时区、精确到秒，不早于已记录的实际开工时间，
        #    有暂停记录时也不得早于最后一次恢复时间
        ts = _now(now)
        st_dt = _parse_aware_time(started_at, "已记录的实际开工时间")
        dn_dt = _parse_aware_time(ts, "实际完工时间")
        if dn_dt < st_dt:
            raise WorkshopError(f"实际完工时间 {ts} 早于已记录的实际开工时间 {started_at}，不能完工。")
        if prows:
            last_resumed = str(prows[-1]["resumed_at"])
            if dn_dt < _parse_aware_time(last_resumed, "最后一次恢复时间"):
                raise WorkshopError(
                    f"实际完工时间 {ts} 早于最后一次恢复时间 {last_resumed}，不能完工。"
                )

        # 6) 首次有效写入：按需建表并记录（人、设备来自开工记录）
        conn.execute(_SCHEMA_COMPLETIONS)
        conn.execute(
            "INSERT INTO task_completions"
            " (version_id, job, seq, worker, machine, completed_at, total, qualified, unqualified)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (vid, job_s, seq_i, worker, machine, ts, total_n, qual_n, bad_n),
        )
        conn.commit()
        return {"version_id": vid, "version": label, "job": job_s, "seq": seq_i,
                "worker": worker, "machine": machine, "started_at": started_at,
                "completed_at": ts, "total": total_n, "qualified": qual_n,
                "unqualified": bad_n, "duplicate": False}
    except WorkshopError:
        _rollback(conn)
        raise
    except sqlite3.Error as exc:
        _rollback(conn)
        raise WorkshopError(f"完工写入失败（{type(exc).__name__}）：{exc}")
    finally:
        conn.close()


# ---------------------------------------------------------------- 暂停与恢复（10b-3）

def pause_task(version_id, job, seq, reason, done_qty=None, expected_pause_id=None,
               db_path=None, now=None) -> dict:
    """工序暂停上报（可单独测试）。

    在同一个 BEGIN IMMEDIATE 事务内复核最新版本、正文有效、已签收、任务存在、
    已有实际开工记录且尚未完工；只有“已开工”的工序可暂停（当前已暂停则拦截）。
    reason 必填（至少支持“设备故障”“其他暂停”）；done_qty 可空，填写时须为非负整数
    且不低于该任务此前已知累计已做件数。暂停时间不得早于实际开工时间，也不得早于
    上次恢复时间。expected_pause_id 为页面看到的上一条暂停 ID（首次为 None），
    与库中最新暂停记录不符即提示状态已变化。完全重复的同一暂停（同一 now）返回原记录。
    """
    vid = int(version_id)
    job_s = str(job)
    try:
        seq_i = int(seq)
    except (TypeError, ValueError):
        raise WorkshopError(f"工序号无效：{seq!r}。")
    reason_s = str(reason).strip() if reason is not None else ""
    if not reason_s:
        raise WorkshopError("暂停原因必选：请选择“设备故障”或“其他暂停”。")
    if reason_s not in PAUSE_REASONS:
        raise WorkshopError(f"暂停原因无效：“{reason_s}”。请选择“设备故障”或“其他暂停”。")
    qty_n = _optional_qty(done_qty, "暂停时累计已做件数")
    if expected_pause_id in (None, ""):
        exp = None
    else:
        try:
            exp = int(expected_pause_id)
        except (TypeError, ValueError):
            raise WorkshopError(f"上一条暂停记录标识无效：{expected_pause_id!r}。")
    conn = _open(_db_file(db_path))
    if conn is None:
        raise WorkshopError("数据库不存在，尚无已发布版本，无法暂停。")
    try:
        conn.execute("BEGIN IMMEDIATE")
        _check_latest(conn, vid)
        rec, info = _load_verified(conn, vid)
        label = ps.version_label(vid)

        # 签收核对
        signoff = None
        if _table_exists(conn, TABLE_SIGNOFFS):
            r = conn.execute(
                "SELECT role, signed_at FROM version_signoffs WHERE version_id=?", (vid,)
            ).fetchone()
            if r is not None:
                signoff = {"role": r["role"], "signed_at": r["signed_at"]}
        if rec.get("sign_state") != SIGN_SIGNED or signoff is None:
            raise WorkshopError(
                f"版本 {label} 尚未签收（{hp.sign_text(rec.get('sign_state'))}），"
                "请先由车间主管签收后再暂停。"
            )

        # 任务身份与开工记录（人员/设备取自开工记录，不信任前端）
        _locate_task(info, job_s, seq_i)
        srow = None
        if _table_exists(conn, TABLE_STARTS):
            srow = conn.execute(
                "SELECT worker, machine, started_at FROM task_starts"
                " WHERE version_id=? AND job=? AND seq=?",
                (vid, job_s, seq_i),
            ).fetchone()
        if srow is None:
            raise WorkshopError(
                f"{label} / 工单 {job_s} 第 {seq_i} 道尚未开工，不能暂停。请先确认开工。"
            )
        started_at = str(srow["started_at"])

        # 已完工不能暂停
        if _table_exists(conn, TABLE_COMPLETIONS):
            crow = conn.execute(
                "SELECT completed_at FROM task_completions"
                " WHERE version_id=? AND job=? AND seq=?",
                (vid, job_s, seq_i),
            ).fetchone()
            if crow is not None:
                raise WorkshopError(
                    f"{label} / 工单 {job_s} 第 {seq_i} 道已完工（实际完工时间 {crow['completed_at']}），不能暂停。"
                )

        rows = _task_pause_rows(conn, vid, job_s, seq_i)
        open_row = _open_pause_row(rows)
        latest = rows[-1] if rows else None
        ts = _now(now)

        # 完全重复的同一暂停（同一时刻、原因、已做件数）返回原记录
        if open_row is not None:
            same = (
                str(open_row["reason"]) == reason_s
                and _optional_qty(open_row["done_qty"], "暂停时累计已做件数") == qty_n
                and str(open_row["paused_at"]) == ts
            )
            if same:
                _rollback(conn)
                return {
                    "pause_id": int(open_row["pause_id"]), "version_id": vid, "version": label,
                    "job": job_s, "seq": seq_i, "reason": reason_s, "paused_at": str(open_row["paused_at"]),
                    "done_qty": qty_n, "resumed_at": None, "fault_confirm": None,
                    "worker": str(srow["worker"]), "machine": str(srow["machine"]), "duplicate": True,
                }

        # 核对页面看到的上一条暂停 ID（首次为空）
        cur_txt = "无" if latest is None else f"#{int(latest['pause_id'])}"
        if exp is None:
            if latest is not None:
                raise WorkshopError(
                    f"状态已变化：工单 {job_s} 第 {seq_i} 道已有暂停记录 {cur_txt}"
                    "（页面看到的上一条为“无”），请刷新后重试。"
                )
        elif latest is None or int(latest["pause_id"]) != exp:
            raise WorkshopError(
                f"状态已变化：工单 {job_s} 第 {seq_i} 道最新暂停记录为 {cur_txt}"
                f"（页面看到的上一条为 #{exp}），请刷新后重试。"
            )

        if open_row is not None:
            raise WorkshopError(
                f"{label} / 工单 {job_s} 第 {seq_i} 道当前已处于暂停状态（暂停记录 #{int(open_row['pause_id'])}，"
                f"原因 {open_row['reason']}，暂停时间 {open_row['paused_at']}），不能重复暂停；请先恢复。"
            )

        # 时间校验：不早于开工；不早于上次恢复
        p_dt = _parse_aware_time(ts, "暂停时间")
        if p_dt < _parse_aware_time(started_at, "已记录的实际开工时间"):
            raise WorkshopError(
                f"暂停时间 {ts} 早于已记录的实际开工时间 {started_at}，不能暂停。"
            )
        if latest is not None and latest["resumed_at"] is not None:
            last_resumed = str(latest["resumed_at"])
            if p_dt < _parse_aware_time(last_resumed, "上次恢复时间"):
                raise WorkshopError(f"暂停时间 {ts} 早于上次恢复时间 {last_resumed}，不能暂停。")

        # 已做件数：不低于此前已知累计
        known = _known_done_qty(rows)
        if qty_n is not None and qty_n < known:
            raise WorkshopError(
                f"暂停时累计已做 {qty_n} 件低于此前已知累计 {known} 件，不能回退。"
            )

        # 首次有效写入：按需建表与部分唯一索引
        conn.execute(_SCHEMA_PAUSES)
        conn.execute(_SCHEMA_PAUSES_OPEN_IDX)
        cur = conn.execute(
            "INSERT INTO task_pauses"
            " (version_id, job, seq, reason, paused_at, done_qty, resumed_at, fault_confirm)"
            " VALUES (?, ?, ?, ?, ?, ?, NULL, NULL)",
            (vid, job_s, seq_i, reason_s, ts, qty_n),
        )
        pid = int(cur.lastrowid)
        conn.commit()
        return {
            "pause_id": pid, "version_id": vid, "version": label, "job": job_s, "seq": seq_i,
            "reason": reason_s, "paused_at": ts, "done_qty": qty_n, "resumed_at": None,
            "fault_confirm": None, "worker": str(srow["worker"]), "machine": str(srow["machine"]),
            "duplicate": False,
        }
    except WorkshopError:
        _rollback(conn)
        raise
    except sqlite3.Error as exc:
        _rollback(conn)
        raise WorkshopError(f"暂停写入失败（{type(exc).__name__}）：{exc}")
    finally:
        conn.close()


def resume_task(version_id, job, seq, pause_id, fault_checked=False,
                db_path=None, now=None) -> dict:
    """确认恢复某一次暂停（绑定具体暂停记录 pause_id）。

    只有“已暂停”（该次暂停尚未恢复）可恢复；恢复时间不得早于本次暂停时间。
    “设备故障”必须显式勾选确认（fault_checked is True）并在记录中留存确认结果；
    其他暂停无需确认。已恢复的暂停再次提交返回首次恢复记录（duplicate=True），
    不会影响之后的新一轮暂停。任何失败整笔回滚。
    """
    vid = int(version_id)
    job_s = str(job)
    try:
        seq_i = int(seq)
    except (TypeError, ValueError):
        raise WorkshopError(f"工序号无效：{seq!r}。")
    try:
        pid = int(pause_id)
    except (TypeError, ValueError):
        raise WorkshopError(f"暂停记录标识无效：{pause_id!r}。")
    conn = _open(_db_file(db_path))
    if conn is None:
        raise WorkshopError("数据库不存在，尚无已发布版本，无法恢复。")
    try:
        conn.execute("BEGIN IMMEDIATE")
        _check_latest(conn, vid)
        rec, info = _load_verified(conn, vid)
        label = ps.version_label(vid)

        signoff = None
        if _table_exists(conn, TABLE_SIGNOFFS):
            r = conn.execute(
                "SELECT role, signed_at FROM version_signoffs WHERE version_id=?", (vid,)
            ).fetchone()
            if r is not None:
                signoff = {"role": r["role"], "signed_at": r["signed_at"]}
        if rec.get("sign_state") != SIGN_SIGNED or signoff is None:
            raise WorkshopError(
                f"版本 {label} 尚未签收（{hp.sign_text(rec.get('sign_state'))}），"
                "请先由车间主管签收后再恢复。"
            )

        _locate_task(info, job_s, seq_i)
        srow = None
        if _table_exists(conn, TABLE_STARTS):
            srow = conn.execute(
                "SELECT worker, machine, started_at FROM task_starts"
                " WHERE version_id=? AND job=? AND seq=?",
                (vid, job_s, seq_i),
            ).fetchone()
        if srow is None:
            raise WorkshopError(
                f"{label} / 工单 {job_s} 第 {seq_i} 道尚未开工，不能恢复。"
            )
        if _table_exists(conn, TABLE_COMPLETIONS):
            crow = conn.execute(
                "SELECT completed_at FROM task_completions"
                " WHERE version_id=? AND job=? AND seq=?",
                (vid, job_s, seq_i),
            ).fetchone()
            if crow is not None:
                raise WorkshopError(
                    f"{label} / 工单 {job_s} 第 {seq_i} 道已完工（实际完工时间 {crow['completed_at']}），不能恢复。"
                )

        prow = None
        if _table_exists(conn, TABLE_PAUSES):
            prow = conn.execute(
                "SELECT pause_id, version_id, job, seq, reason, paused_at, done_qty,"
                " resumed_at, fault_confirm FROM task_pauses WHERE pause_id=?",
                (pid,),
            ).fetchone()
        if prow is None or int(prow["version_id"]) != vid or str(prow["job"]) != job_s \
                or int(prow["seq"]) != seq_i:
            raise WorkshopError(
                f"暂停记录 #{pid} 不存在或不属于 {label} / 工单 {job_s} 第 {seq_i} 道，不能恢复。"
            )

        reason_s = str(prow["reason"])
        qty_n = None if prow["done_qty"] is None else int(prow["done_qty"])
        if prow["resumed_at"] is not None:
            _rollback(conn)
            return {
                "pause_id": pid, "version_id": vid, "version": label, "job": job_s, "seq": seq_i,
                "reason": reason_s, "paused_at": str(prow["paused_at"]), "done_qty": qty_n,
                "resumed_at": str(prow["resumed_at"]),
                "fault_confirm": None if prow["fault_confirm"] is None else str(prow["fault_confirm"]),
                "worker": str(srow["worker"]), "machine": str(srow["machine"]),
                "duplicate": True,
            }

        ts = _now(now)
        r_dt = _parse_aware_time(ts, "恢复时间")
        if r_dt < _parse_aware_time(str(prow["paused_at"]), "本次暂停时间"):
            raise WorkshopError(
                f"恢复时间 {ts} 早于本次暂停时间 {prow['paused_at']}，不能恢复。"
            )

        confirm = None
        if reason_s == FAULT_REASON:
            if fault_checked is not True:
                raise WorkshopError(
                    "设备故障恢复需先勾选确认“设备已复位、试切合格、产能已恢复”，未勾选不能恢复。"
                )
            confirm = FAULT_CONFIRM_TEXT

        conn.execute(
            "UPDATE task_pauses SET resumed_at=?, fault_confirm=?"
            " WHERE pause_id=? AND resumed_at IS NULL",
            (ts, confirm, pid),
        )
        conn.commit()
        return {
            "pause_id": pid, "version_id": vid, "version": label, "job": job_s, "seq": seq_i,
            "reason": reason_s, "paused_at": str(prow["paused_at"]), "done_qty": qty_n,
            "resumed_at": ts, "fault_confirm": confirm,
            "worker": str(srow["worker"]), "machine": str(srow["machine"]), "duplicate": False,
        }
    except WorkshopError:
        _rollback(conn)
        raise
    except sqlite3.Error as exc:
        _rollback(conn)
        raise WorkshopError(f"恢复写入失败（{type(exc).__name__}）：{exc}")
    finally:
        conn.close()
