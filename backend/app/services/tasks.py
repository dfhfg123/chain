"""Lightweight background task queue with persistent status, logs and safe retries."""
from __future__ import annotations

import json
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from .. import db
from ..util import dumps, loads, now_iso

EXECUTORS: dict[str, Callable] = {}
_EXECUTOR_LOCK = threading.Lock()
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="chain-task")


def register_executor(task_type: str, fn: Callable) -> None:
    EXECUTORS[task_type] = fn


def log(task_id: int, message: str, level: str = "info") -> None:
    try:
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO task_logs(task_id, ts, level, message) VALUES(?, ?, ?, ?)",
                (task_id, now_iso(), level, message),
            )
    except Exception:
        # logging must never break task execution
        pass


def _existing_idempotent(idempotency_key: str | None) -> dict | None:
    if not idempotency_key:
        return None
    return db.query_one(
        "SELECT * FROM tasks WHERE idempotency_key=? AND status IN ('pending','running','success') ORDER BY id DESC LIMIT 1",
        (idempotency_key,),
    )


def submit(
    task_type: str,
    title: str,
    params: dict | None = None,
    idempotency_key: str | None = None,
    retryable: bool = True,
    result_ref: str | None = None,
    retry_of: int | None = None,
    attempt: int = 1,
) -> dict:
    existing = _existing_idempotent(idempotency_key)
    if existing:
        return existing
    if task_type not in EXECUTORS:
        raise RuntimeError(f"未注册任务处理器: {task_type}")
    ts = now_iso()
    with db.connect() as conn:
        cur = conn.execute(
            """INSERT INTO tasks(task_type, title, status, params_json, result_ref, retryable,
               idempotency_key, retry_of, attempt, created_at, updated_at)
               VALUES(?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                task_type,
                title,
                dumps(params or {}),
                result_ref,
                1 if retryable else 0,
                idempotency_key,
                retry_of,
                attempt,
                ts,
                ts,
            ),
        )
        task_id = cur.lastrowid
    log(task_id, f"任务已创建：{title}（{task_type}）")
    _POOL.submit(_run_task, task_id)
    return get_task(task_id) or {"id": task_id, "status": "pending"}


def _run_task(task_id: int) -> None:
    task = get_task(task_id)
    if not task:
        return
    executor = EXECUTORS.get(task["task_type"])
    params = loads(task.get("params_json"), {})
    started = now_iso()
    with db.connect() as conn:
        conn.execute(
            "UPDATE tasks SET status='running', started_at=?, updated_at=? WHERE id=?",
            (started, started, task_id),
        )
    log(task_id, "任务开始执行")
    biz_conn = None
    buffered_logs: list[tuple[str, str, str]] = []
    try:
        if executor is None:
            raise RuntimeError(f"未注册任务处理器: {task['task_type']}")
        biz_conn = db.get_connection()

        def task_log(message: str, level: str = "info") -> None:
            # Write through the executor's business connection so log inserts never
            # wait on a write lock held by that same uncommitted transaction.
            ts = now_iso()
            buffered_logs.append((ts, level, message))
            try:
                biz_conn.execute(
                    "INSERT INTO task_logs(task_id, ts, level, message) VALUES(?, ?, ?, ?)",
                    (task_id, ts, level, message),
                )
            except Exception:
                pass

        result = executor(biz_conn, task_id, params, task_log)
        biz_conn.commit()
        result = result or {}
        result_ref = result.get("result_ref") if isinstance(result, dict) else None
        ended = now_iso()
        with db.connect() as conn:
            conn.execute(
                """UPDATE tasks SET status='success', ended_at=?, updated_at=?, result_json=?,
                   result_ref=COALESCE(?, result_ref) WHERE id=?""",
                (ended, ended, dumps(result), str(result_ref) if result_ref is not None else None, task_id),
            )
        log(task_id, "任务执行成功")
    except Exception as exc:  # noqa: BLE001
        if biz_conn is not None:
            try:
                biz_conn.rollback()
            except Exception:
                pass
        # Business writes are rolled back on failure, but executor logs must survive
        # for troubleshooting. Re-insert buffered lines that were not already committed.
        if buffered_logs:
            try:
                with db.connect() as log_conn:
                    for ts_i, level_i, message_i in buffered_logs:
                        exists = log_conn.execute(
                            "SELECT 1 FROM task_logs WHERE task_id=? AND ts=? AND level=? AND message=? LIMIT 1",
                            (task_id, ts_i, level_i, message_i),
                        ).fetchone()
                        if not exists:
                            log_conn.execute(
                                "INSERT INTO task_logs(task_id, ts, level, message) VALUES(?, ?, ?, ?)",
                                (task_id, ts_i, level_i, message_i),
                            )
            except Exception:
                pass
        ended = now_iso()
        short = f"{type(exc).__name__}: {exc}"
        log(task_id, f"任务失败：{short}", "error")
        tb = traceback.format_exc().strip().splitlines()
        if tb:
            log(task_id, " | ".join(tb[-4:]), "error")
        with db.connect() as conn:
            conn.execute(
                "UPDATE tasks SET status='failed', ended_at=?, updated_at=?, error=? WHERE id=?",
                (ended, ended, short[:2000], task_id),
            )
    finally:
        if biz_conn is not None:
            try:
                biz_conn.close()
            except Exception:
                pass


def get_task(task_id: int, include_logs: bool = False) -> dict | None:
    task = db.query_one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not task:
        return None
    task["params"] = loads(task.get("params_json"), {})
    task["result"] = loads(task.get("result_json"), None)
    if include_logs:
        task["logs"] = db.query_all(
            "SELECT id, ts, level, message FROM task_logs WHERE task_id=? ORDER BY id ASC", (task_id,)
        )
    return task


def list_tasks(limit: int = 100, task_type: str | None = None) -> list[dict]:
    sql = "SELECT * FROM tasks"
    params: list[Any] = []
    if task_type:
        sql += " WHERE task_type=?"
        params.append(task_type)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    rows = db.query_all(sql, params)
    for r in rows:
        r["params"] = loads(r.get("params_json"), {})
        r["result"] = loads(r.get("result_json"), None)
    return rows


def retry_task(task_id: int) -> dict:
    original = get_task(task_id)
    if not original:
        raise ValueError("任务不存在")
    if original["status"] != "failed":
        raise ValueError("只有失败的任务可以重试")
    if not original.get("retryable"):
        raise ValueError("该任务被标记为不可重试")
    existing = _existing_idempotent(original.get("idempotency_key"))
    if existing:
        return existing
    handler_check = original["task_type"]
    if handler_check not in EXECUTORS:
        raise ValueError("任务处理器不可用")
    return submit(
        original["task_type"],
        f"重试：{original.get('title') or original['task_type']}",
        original.get("params") or {},
        idempotency_key=original.get("idempotency_key"),
        retryable=bool(original.get("retryable")),
        result_ref=original.get("result_ref"),
        retry_of=task_id,
        attempt=int(original.get("attempt") or 1) + 1,
    )


def fail_interrupted_tasks() -> int:
    rows = db.query_all("SELECT id FROM tasks WHERE status IN ('pending','running')")
    if not rows:
        return 0
    ts = now_iso()
    with db.connect() as conn:
        conn.execute(
            "UPDATE tasks SET status='failed', ended_at=?, updated_at=?, error=? WHERE status IN ('pending','running')",
            (ts, ts, "服务重启导致任务中断，可重试"),
        )
    for r in rows:
        log(r["id"], "服务重启，任务被标记为中断失败", "error")
    return len(rows)
