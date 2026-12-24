"""System status, storage stats and operational overview."""
from __future__ import annotations

import os
import platform
import shutil
import sys
from datetime import datetime
from pathlib import Path

from .. import config, db
from ..util import loads, now_iso, today
from .analytics import data_updated_at, is_simulated_data
from . import data_env
from .scheduler import scheduler_status

APP_VERSION = "4.0-core"


def _dir_stats(path: Path) -> dict:
    count = 0
    size = 0
    if path.exists():
        for p in path.rglob("*"):
            if p.is_file():
                count += 1
                try:
                    size += p.stat().st_size
                except Exception:
                    pass
    return {"path": str(path), "files": count, "size_bytes": size}


def system_status() -> dict:
    with db.connect() as conn:
        def cnt(table: str) -> int:
            try:
                return conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"]
            except Exception:
                return 0
        task_rows = conn.execute("SELECT status, COUNT(*) AS c FROM tasks GROUP BY status").fetchall()
        task_counts = {r["status"]: r["c"] for r in task_rows}
        email_caps = None
        try:
            from .email_service import email_capabilities
            email_caps = email_capabilities(conn)
        except Exception as e:
            email_caps = {"error": str(e)}
        ext = conn.execute("SELECT code, status, last_run_at, last_error, last_result FROM data_sources ORDER BY code").fetchall()
        data_sources = []
        for r in ext:
            r = dict(r)
            r["last_result"] = loads(r.get("last_result"), {})
            data_sources.append(r)
        meta_rows = conn.execute("SELECT key, value FROM demo_meta").fetchall()
        demo_meta = {r["key"]: r["value"] for r in meta_rows}
        mode = data_env.get_mode(conn)
        env_flag = 1 if mode == data_env.MODE_SIMULATED else 0
        db_size = 0
        try:
            db_size = config.db_path().stat().st_size
        except Exception:
            pass
        wal_size = 0
        try:
            wal = Path(str(config.db_path()) + "-wal")
            if wal.exists():
                wal_size = wal.stat().st_size
        except Exception:
            pass
        # latest import/report/task scoped to the active data environment
        if mode == data_env.MODE_EXTERNAL:
            last_import = None
            last_report = None
            env_op_counts = {t: 0 for t in ("sales_orders", "production_plans", "bom_lines", "inventory_snapshots", "purchase_orders")}
            env_alerts = 0
            env_open_alerts = 0
            env_mrp_runs = 0
            env_reports = 0
            env_batches = 0
        else:
            last_import = conn.execute(
                "SELECT id, dataset_type, filename, status, total_rows, inserted_rows, updated_rows, skipped_rows, completed_at FROM import_batches WHERE is_simulated=? ORDER BY id DESC LIMIT 1",
                (env_flag,),
            ).fetchone()
            last_report = conn.execute(
                "SELECT id, report_type, period_label, status, file_name, file_size, created_at FROM reports WHERE data_env=? ORDER BY id DESC LIMIT 1",
                (mode,),
            ).fetchone()
            env_op_counts = {
                t: conn.execute(f"SELECT COUNT(*) AS c FROM {t} WHERE is_simulated=?", (env_flag,)).fetchone()["c"]
                for t in ("sales_orders", "production_plans", "bom_lines", "inventory_snapshots", "purchase_orders")
            }
            env_alerts = conn.execute("SELECT COUNT(*) AS c FROM alerts WHERE data_env=?", (mode,)).fetchone()["c"]
            env_open_alerts = conn.execute("SELECT COUNT(*) AS c FROM alerts WHERE data_env=? AND status='open'", (mode,)).fetchone()["c"]
            env_mrp_runs = conn.execute("SELECT COUNT(*) AS c FROM mrp_runs WHERE data_env=?", (mode,)).fetchone()["c"]
            env_reports = conn.execute("SELECT COUNT(*) AS c FROM reports WHERE data_env=?", (mode,)).fetchone()["c"]
            env_batches = conn.execute("SELECT COUNT(*) AS c FROM import_batches WHERE is_simulated=?", (env_flag,)).fetchone()["c"]
        last_task = conn.execute("SELECT id, task_type, title, status, error, created_at, ended_at FROM tasks ORDER BY id DESC LIMIT 1").fetchone()
        counts = {
            "factories": cnt("factories"), "warehouses": cnt("warehouses"), "products": cnt("products"),
            "materials": cnt("materials"), "suppliers": cnt("suppliers"), "customers": cnt("customers"),
            "sales_orders": env_op_counts["sales_orders"], "production_plans": env_op_counts["production_plans"],
            "bom_lines": env_op_counts["bom_lines"], "inventory_snapshots": env_op_counts["inventory_snapshots"],
            "purchase_orders": env_op_counts["purchase_orders"], "external_points": cnt("external_points"),
            "alerts": env_alerts, "open_alerts": env_open_alerts,
            "mrp_runs": env_mrp_runs, "reports": env_reports,
            "email_logs": cnt("email_logs"), "scheduled_jobs": cnt("scheduled_jobs"),
            "enabled_jobs": conn.execute("SELECT COUNT(*) AS c FROM scheduled_jobs WHERE enabled=1").fetchone()["c"],
            "tasks": cnt("tasks"), "import_batches": env_batches,
        }
        data_updated = data_updated_at(conn)
        simulated = is_simulated_data(conn)

    disk = shutil.disk_usage(str(config.data_dir()))
    uploads = _dir_stats(config.uploads_dir())
    reports = _dir_stats(config.reports_dir())
    uploads["path"] = "data/uploads"
    reports["path"] = "data/reports"
    return {
        "app": {
            "name": "供应链运营数据自动化分析平台",
            "version": APP_VERSION,
            "server_time": now_iso(),
            "timezone": config.timezone_name(),
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "data_dir": str(config.data_dir()),
            "db_path": str(config.db_path()),
            "db_size_bytes": db_size,
            "db_wal_size_bytes": wal_size,
            "disk_total_bytes": disk.total,
            "disk_used_bytes": disk.used,
            "disk_free_bytes": disk.free,
        },
        "counts": counts,
        "data_environment": {
            "mode": mode,
            "label": data_env.MODE_META[mode]["label"],
            "description": data_env.MODE_META[mode]["description"],
            "source": data_env.MODE_META[mode]["source"],
        },
        "task_counts": task_counts,
        "running_tasks": task_counts.get("running", 0) + task_counts.get("pending", 0),
        "storage": {"uploads": uploads, "reports": reports},
        "scheduler": scheduler_status(),
        "email": email_caps,
        "data_sources": data_sources,
        "data_updated_at": data_updated,
        "is_simulated": simulated,
        "demo_meta": demo_meta,
        "last_import": dict(last_import) if last_import else None,
        "last_report": dict(last_report) if last_report else None,
        "last_task": dict(last_task) if last_task else None,
        "max_upload_mb": config.max_upload_mb(),
    }
