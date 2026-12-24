"""Persistent scheduled jobs and a lightweight background scheduler thread."""
from __future__ import annotations

import calendar
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .. import config as app_config
from .. import db
from ..util import dumps, loads, now_iso, parse_date, today
from . import tasks as task_service

ALLOWED_JOB_TYPES = {"report_generate", "report_email", "external_fetch"}
ALLOWED_SCHEDULE = {"daily", "weekly", "monthly"}
ALLOWED_REPORT_TYPES = {"daily", "weekly", "monthly"}

_stop_event = threading.Event()
_thread: threading.Thread | None = None
_started_at: str | None = None
_lock = threading.Lock()


def _tz() -> ZoneInfo:
    try:
        return ZoneInfo(app_config.timezone_name())
    except Exception:
        return ZoneInfo("Asia/Shanghai")


def _parse_hhmm(s: str) -> tuple[int, int]:
    try:
        h, m = str(s).strip().split(":")
        h, m = int(h), int(m)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except Exception:
        pass
    raise ValueError("执行时间格式应为 HH:MM（例如 08:00）")


def compute_next_run(schedule_type: str, time_of_day: str, day_of_week: int | None = None, day_of_month: int | None = None, after: datetime | None = None) -> str:
    tz = _tz()
    now = after.astimezone(tz) if after else datetime.now(tz)
    if now.tzinfo is None:
        now = now.replace(tzinfo=tz)
    h, m = _parse_hhmm(time_of_day)
    if schedule_type == "daily":
        cand = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if cand <= now:
            cand = cand + timedelta(days=1)
    elif schedule_type == "weekly":
        dow = int(day_of_week if day_of_week is not None else 0) % 7
        cand = (now + timedelta(days=(dow - now.weekday()) % 7)).replace(hour=h, minute=m, second=0, microsecond=0)
        if cand <= now:
            cand = cand + timedelta(days=7)
    elif schedule_type == "monthly":
        dom = max(1, min(28, int(day_of_month if day_of_month is not None else 1)))
        cand = now.replace(day=dom, hour=h, minute=m, second=0, microsecond=0)
        if cand <= now:
            y, mo = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
            last = calendar.monthrange(y, mo)[1]
            cand = now.replace(year=y, month=mo, day=min(dom, last), hour=h, minute=m, second=0, microsecond=0)
    else:
        raise ValueError("不支持的调度周期")
    return cand.isoformat()


def _clean_list(v) -> list[str]:
    from .email_service import _norm_list
    return _norm_list(v)


def validate_job_payload(payload: dict, existing: dict | None = None) -> dict:
    base = dict(existing or {})
    name = str(payload.get("name", base.get("name") or "")).strip()
    if not name:
        raise ValueError("任务名称不能为空")
    job_type = payload.get("job_type", base.get("job_type") or "report_generate")
    if job_type not in ALLOWED_JOB_TYPES:
        raise ValueError("任务类型仅支持 report_generate / report_email / external_fetch")
    report_type = payload.get("report_type", base.get("report_type"))
    if job_type in ("report_generate", "report_email"):
        if report_type not in ALLOWED_REPORT_TYPES:
            raise ValueError("报告类型仅支持 daily / weekly / monthly")
    else:
        report_type = None
    schedule_type = payload.get("schedule_type", base.get("schedule_type") or "daily")
    if schedule_type not in ALLOWED_SCHEDULE:
        raise ValueError("调度周期仅支持 daily / weekly / monthly")
    time_of_day = str(payload.get("time_of_day", base.get("time_of_day") or "08:00")).strip()
    _parse_hhmm(time_of_day)
    try:
        day_of_week = int(payload.get("day_of_week", base.get("day_of_week") if base.get("day_of_week") is not None else 0))
    except Exception:
        raise ValueError("星期参数应为 0-6")
    if not (0 <= day_of_week <= 6):
        raise ValueError("星期参数应为 0-6（0=周一）")
    try:
        day_of_month = int(payload.get("day_of_month", base.get("day_of_month") if base.get("day_of_month") is not None else 1))
    except Exception:
        raise ValueError("日期参数应为 1-28")
    if not (1 <= day_of_month <= 28):
        raise ValueError("每月执行日建议设置 1-28，避免月末缺失")
    filters = payload.get("filters", loads(base.get("filters_json"), {}) if base else {}) or {}
    if not isinstance(filters, dict):
        raise ValueError("过滤条件格式不正确")
    recipients = _clean_list(payload.get("recipients", loads(base.get("recipients_json"), []) if base else []))
    cc = _clean_list(payload.get("cc", loads(base.get("cc_json"), []) if base else []))
    if job_type == "report_email":
        from .email_service import validate_emails
        if recipients:
            validate_emails(recipients, "定时收件人")
        if cc:
            validate_emails(cc, "定时抄送")
    enabled = payload.get("enabled", base.get("enabled", 1))
    allow_real = payload.get("allow_real_send", base.get("allow_real_send", 0))
    confirm_real = payload.get("confirm_real_send", base.get("confirm_real_send", 0))
    subject_tpl = payload.get("subject_template", base.get("subject_template") or "") or ""
    body_tpl = payload.get("body_template", base.get("body_template") or "") or ""
    return {
        "name": name, "job_type": job_type, "report_type": report_type,
        "schedule_type": schedule_type, "time_of_day": time_of_day,
        "day_of_week": day_of_week, "day_of_month": day_of_month,
        "filters_json": dumps(filters), "recipients_json": dumps(recipients), "cc_json": dumps(cc),
        "subject_template": subject_tpl, "body_template": body_tpl,
        "allow_real_send": 1 if allow_real else 0, "confirm_real_send": 1 if confirm_real else 0,
        "enabled": 1 if enabled else 0,
    }


def _decorate(row: dict) -> dict:
    out = dict(row)
    out["filters"] = loads(out.pop("filters_json", None), {})
    out["recipients"] = loads(out.pop("recipients_json", None), [])
    out["cc"] = loads(out.pop("cc_json", None), [])
    out["enabled"] = bool(out.get("enabled"))
    out["allow_real_send"] = bool(out.get("allow_real_send"))
    out["confirm_real_send"] = bool(out.get("confirm_real_send"))
    return out


def list_jobs() -> list[dict]:
    rows = db.query_all("SELECT * FROM scheduled_jobs ORDER BY id DESC")
    out = []
    for r in rows:
        d = _decorate(r)
        if d["enabled"] and not d.get("next_run_at"):
            d["next_run_at"] = compute_next_run(d["schedule_type"], d["time_of_day"], d.get("day_of_week"), d.get("day_of_month"))
            db.execute("UPDATE scheduled_jobs SET next_run_at=? WHERE id=?", (d["next_run_at"], d["id"]))
        out.append(d)
    return out


def get_job(job_id: int) -> dict:
    row = db.query_one("SELECT * FROM scheduled_jobs WHERE id=?", (job_id,))
    if not row:
        raise ValueError("定时任务不存在")
    return _decorate(row)


def create_job(payload: dict) -> dict:
    data = validate_job_payload(payload)
    ts = now_iso()
    next_run = compute_next_run(data["schedule_type"], data["time_of_day"], data["day_of_week"], data["day_of_month"]) if data["enabled"] else None
    with db.connect() as conn:
        cur = conn.execute(
            """INSERT INTO scheduled_jobs(name, job_type, report_type, schedule_type, time_of_day,
               day_of_week, day_of_month, filters_json, recipients_json, cc_json, subject_template,
               body_template, allow_real_send, confirm_real_send, enabled, next_run_at, created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                data["name"], data["job_type"], data["report_type"], data["schedule_type"],
                data["time_of_day"], data["day_of_week"], data["day_of_month"], data["filters_json"],
                data["recipients_json"], data["cc_json"], data["subject_template"], data["body_template"],
                data["allow_real_send"], data["confirm_real_send"], data["enabled"], next_run, ts, ts,
            ),
        )
        job_id = cur.lastrowid
    return get_job(job_id)


def update_job(job_id: int, payload: dict) -> dict:
    existing = get_job(job_id)
    existing_db = {
        "name": existing["name"], "job_type": existing["job_type"], "report_type": existing.get("report_type"),
        "schedule_type": existing["schedule_type"], "time_of_day": existing["time_of_day"],
        "day_of_week": existing["day_of_week"], "day_of_month": existing["day_of_month"],
        "filters_json": dumps(existing.get("filters") or {}), "recipients_json": dumps(existing.get("recipients") or []),
        "cc_json": dumps(existing.get("cc") or []), "subject_template": existing.get("subject_template") or "",
        "body_template": existing.get("body_template") or "", "allow_real_send": 1 if existing["allow_real_send"] else 0,
        "confirm_real_send": 1 if existing["confirm_real_send"] else 0, "enabled": 1 if existing["enabled"] else 0,
    }
    data = validate_job_payload(payload, existing_db)
    next_run = None
    if data["enabled"]:
        next_run = compute_next_run(data["schedule_type"], data["time_of_day"], data["day_of_week"], data["day_of_month"])
    with db.connect() as conn:
        conn.execute(
            """UPDATE scheduled_jobs SET name=?, job_type=?, report_type=?, schedule_type=?, time_of_day=?,
               day_of_week=?, day_of_month=?, filters_json=?, recipients_json=?, cc_json=?, subject_template=?,
               body_template=?, allow_real_send=?, confirm_real_send=?, enabled=?, next_run_at=?, updated_at=?
               WHERE id=?""",
            (
                data["name"], data["job_type"], data["report_type"], data["schedule_type"], data["time_of_day"],
                data["day_of_week"], data["day_of_month"], data["filters_json"], data["recipients_json"],
                data["cc_json"], data["subject_template"], data["body_template"], data["allow_real_send"],
                data["confirm_real_send"], data["enabled"], next_run, now_iso(), job_id,
            ),
        )
    return get_job(job_id)


def delete_job(job_id: int) -> dict:
    get_job(job_id)
    with db.connect() as conn:
        conn.execute("DELETE FROM scheduled_jobs WHERE id=?", (job_id,))
    return {"ok": True, "deleted_id": job_id}


def run_job_now(job_id: int) -> dict:
    job = get_job(job_id)
    scheduled_for = now_iso()
    task = task_service.submit(
        "scheduled_job", f"立即执行定时任务：{job['name']}",
        params={"job_id": job_id, "scheduled_for": scheduled_for},
        idempotency_key=f"job:{job_id}:manual:{scheduled_for}",
        result_ref=f"scheduled_jobs:{job_id}",
    )
    db.execute("UPDATE scheduled_jobs SET last_task_id=?, updated_at=? WHERE id=?", (task["id"], now_iso(), job_id))
    return {"job_id": job_id, "task": task}


def scheduled_job_task(task_id: int, params: dict) -> dict:
    job_id = params["job_id"]
    scheduled_for = params.get("scheduled_for") or now_iso()
    ts = now_iso()
    conn = db.get_connection()
    try:
        job_row = conn.execute("SELECT * FROM scheduled_jobs WHERE id=?", (job_id,)).fetchone()
        if not job_row:
            raise ValueError("定时任务不存在或已删除")
        job = _decorate(dict(job_row))
        conn.execute(
            "UPDATE scheduled_jobs SET last_run_at=?, last_status='running', last_error=NULL, last_task_id=?, updated_at=? WHERE id=?",
            (ts, task_id, ts, job_id),
        )
        conn.commit()
        task_service.log(task_id, f"开始执行定时任务：{job['name']}（{job['job_type']}）")

        if job["job_type"] == "external_fetch":
            from .external import refresh_external
            res = refresh_external(conn)
            conn.execute("UPDATE scheduled_jobs SET last_status='success', last_error=NULL, updated_at=? WHERE id=?", (now_iso(), job_id))
            conn.commit()
            task_service.log(task_id, f"外部数据抓取完成：{res.get('fetched_points')} 条")
            return res

        # report jobs
        from .reports import create_report_record, run_report_generation
        try:
            anchor = datetime.fromisoformat(scheduled_for).astimezone(_tz()).date()
        except Exception:
            anchor = today()
        report = create_report_record(conn, job["report_type"], anchor, job.get("filters") or {}, created_by="scheduler", task_id=task_id)
        task_service.log(task_id, f"已创建报告 #{report['id']}（{job['report_type']}，周期 {report['period_start']} ~ {report['period_end']}）")
        res = run_report_generation(conn, report["id"])
        result = {"report_id": report["id"], "file_name": res.get("file_name"), "report_type": job["report_type"]}
        email_result = None
        if job["job_type"] == "report_email":
            from .email_service import create_email_send, email_capabilities
            caps = email_capabilities(conn)
            recipients = job.get("recipients") or []
            cc = job.get("cc") or []
            real_requested = bool(job.get("allow_real_send") and job.get("confirm_real_send"))
            if real_requested and not caps["can_real_send"]:
                task_service.log(task_id, "定时任务请求真实发送，但邮件真实发送条件未满足，自动降级为 dry-run：" + "；".join(caps["real_send_blockers"]), "warning")
            payload = {
                "report_id": report["id"],
                "recipients": recipients or None,
                "cc": cc,
                "subject_template": job.get("subject_template") or None,
                "body_template": job.get("body_template") or None,
                "confirm_real_send": real_requested,
                "idempotency_key": f"job:{job_id}:email:{report['id']}:{scheduled_for}",
            }
            email_result = create_email_send(payload)
            result["email_log_id"] = email_result["email_log"]["id"]
            result["email_mode"] = email_result["email_log"]["mode"]
            task_service.log(task_id, f"已创建邮件发送记录 #{email_result['email_log']['id']}（模式：{email_result['email_log']['mode']}）")
        conn.execute(
            "UPDATE scheduled_jobs SET last_status='success', last_error=NULL, last_run_at=?, updated_at=? WHERE id=?",
            (now_iso(), now_iso(), job_id),
        )
        conn.commit()
        return result
    except Exception as e:
        try:
            conn.execute(
                "UPDATE scheduled_jobs SET last_status='failed', last_error=?, updated_at=? WHERE id=?",
                (str(e)[:500], now_iso(), job_id),
            )
            conn.commit()
        except Exception:
            pass
        task_service.log(task_id, f"定时任务执行失败：{str(e)[:300]}", "error")
        raise
    finally:
        conn.close()


def _scheduler_tick_impl() -> int:
    submitted = 0
    now = datetime.now(_tz())
    try:
        with db.connect() as conn:
            jobs = [dict(r) for r in conn.execute("SELECT * FROM scheduled_jobs WHERE enabled=1").fetchall()]
        for job in jobs:
            try:
                next_run = job.get("next_run_at")
                due = False
                if not next_run:
                    due = False
                    new_next = compute_next_run(job["schedule_type"], job["time_of_day"], job.get("day_of_week"), job.get("day_of_month"), after=now)
                    db.execute("UPDATE scheduled_jobs SET next_run_at=? WHERE id=?", (new_next, job["id"]))
                    continue
                nr = datetime.fromisoformat(next_run)
                if nr.tzinfo is None:
                    nr = nr.replace(tzinfo=_tz())
                if nr <= now:
                    due = True
            except Exception as e:
                continue
            if not due:
                continue
            new_next = compute_next_run(job["schedule_type"], job["time_of_day"], job.get("day_of_week"), job.get("day_of_month"), after=now)
            # claim the run slot before submitting
            with db.connect() as conn:
                cur = conn.execute(
                    "UPDATE scheduled_jobs SET next_run_at=?, updated_at=? WHERE id=? AND (next_run_at=? OR next_run_at IS NULL)",
                    (new_next, now_iso(), job["id"], next_run),
                )
                claimed = cur.rowcount
            if not claimed:
                continue
            task = task_service.submit(
                "scheduled_job", f"定时任务：{job['name']}",
                params={"job_id": job["id"], "scheduled_for": next_run},
                idempotency_key=f"job:{job['id']}:{next_run}",
                result_ref=f"scheduled_jobs:{job['id']}",
            )
            db.execute("UPDATE scheduled_jobs SET last_task_id=? WHERE id=?", (task["id"], job["id"]))
            submitted += 1
    except Exception:
        pass
    return submitted


def _loop():
    while not _stop_event.wait(15):
        try:
            _scheduler_tick_safe()
        except Exception:
            pass


def _scheduler_tick_safe() -> int:
    with _lock:
        return _scheduler_tick_impl()


def start_scheduler():
    global _thread, _started_at
    if _thread and _thread.is_alive():
        return
    _stop_event.clear()
    _started_at = now_iso()
    _thread = threading.Thread(target=_loop, name="chain-scheduler", daemon=True)
    _thread.start()


def stop_scheduler():
    _stop_event.set()


def scheduler_status() -> dict:
    return {
        "running": bool(_thread and _thread.is_alive()),
        "started_at": _started_at,
        "timezone": app_config.timezone_name(),
        "tick_seconds": 15,
    }


def tick_now() -> int:
    return _scheduler_tick_safe()
