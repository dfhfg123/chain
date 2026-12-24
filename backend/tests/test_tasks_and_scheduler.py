"""Task queue retry/idempotency and scheduler next-run calculations."""
from __future__ import annotations

import time
from datetime import datetime

from backend.app import db
from backend.app.services import scheduler, tasks


def _wait(task_id: int, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = tasks.get_task(task_id, include_logs=True) or {}
        if last.get("status") in ("success", "failed"):
            return last
        time.sleep(0.05)
    return last


def test_task_retry_logs_and_idempotency(isolated_data):
    calls = {"n": 0}

    def flaky(conn, task_id, params, log_fn):
        calls["n"] += 1
        log_fn(f"第 {calls['n']} 次尝试")
        if calls["n"] == 1:
            log_fn("模拟失败", "error")
            raise RuntimeError("boom")
        return {"ok": True, "attempt": calls["n"]}

    tasks.register_executor("test_flaky", flaky)
    t = tasks.submit("test_flaky", "失败重试测试", {"x": 1}, idempotency_key="retry-test-1")
    failed = _wait(t["id"])
    assert failed["status"] == "failed"
    assert "boom" in failed["error"]
    assert any("模拟失败" in l["message"] for l in failed["logs"])
    assert any("任务失败" in l["message"] for l in failed["logs"])

    # failed task can be retried and creates a new attempt
    retried = tasks.retry_task(failed["id"])
    assert retried["id"] != failed["id"] and retried["attempt"] == 2 and retried["retry_of"] == failed["id"]
    done = _wait(retried["id"])
    assert done["status"] == "success", done
    assert done["result"]["attempt"] == 2
    assert any("第 2 次尝试" in l["message"] for l in done["logs"])

    # idempotent submit with existing success key returns same task
    again = tasks.submit("test_flaky", "重复提交", {"x": 1}, idempotency_key="retry-test-1")
    assert again["id"] == retried["id"]
    assert calls["n"] == 2


def test_scheduler_next_run_daily_weekly_monthly():
    base = datetime(2026, 12, 23, 9, 30, tzinfo=scheduler._tz())
    daily = scheduler.compute_next_run("daily", "08:00", after=base)
    assert daily.startswith("2026-12-24T08:00:00")
    later_same_day = scheduler.compute_next_run("daily", "18:00", after=base)
    assert later_same_day.startswith("2026-12-23T18:00:00")
    weekly = scheduler.compute_next_run("weekly", "08:00", day_of_week=4, after=base)
    assert weekly.startswith("2026-12-25T08:00:00")  # Friday
    monthly = scheduler.compute_next_run("monthly", "08:00", day_of_month=1, after=base)
    assert monthly.startswith("2027-01-01T08:00:00")


def test_fail_interrupted_tasks(isolated_data):
    tasks.register_executor("test_noop", lambda conn, tid, p, log: {"ok": True})
    ts = "2026-12-23 10:00:00"
    with db.connect() as conn:
        cur = conn.execute(
            """INSERT INTO tasks(task_type,title,status,params_json,retryable,created_at,updated_at)
               VALUES('test_noop','中断任务','running','{}',1,?,?)""",
            (ts, ts),
        )
        tid = cur.lastrowid
    assert tasks.fail_interrupted_tasks() >= 1
    row = tasks.get_task(tid, include_logs=True)
    assert row["status"] == "failed" and "中断" in row["error"]
    assert any("服务重启" in l["message"] for l in row["logs"])
