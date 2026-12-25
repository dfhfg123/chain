"""Data environment modes: simulated demo data, manually uploaded data, external real data.

Data environments isolate operational facts and derived results by the
``is_simulated`` flag (1 = simulated, 0 = manually uploaded) or by the dedicated
``data_env`` column for derived tables. External public indicators are stored in
``external_points`` and never mixed into internal operational KPI totals.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import config, db
from ..util import now_iso

MODE_SIMULATED = "simulated"
MODE_MANUAL = "manual"
MODE_EXTERNAL = "external"
MODES = [MODE_SIMULATED, MODE_MANUAL, MODE_EXTERNAL]

MODE_META: dict[str, dict[str, Any]] = {
    MODE_SIMULATED: {
        "key": MODE_SIMULATED,
        "label": "模拟数据",
        "short_label": "模拟数据",
        "description": "内置合成演示数据（is_simulated=1），用于验证完整业务流程与交互，不代表真实企业运营结果。",
        "source": "系统内置演示数据生成器",
    },
    MODE_MANUAL: {
        "key": MODE_MANUAL,
        "label": "手动上传数据",
        "short_label": "手动上传",
        "description": "通过 CSV / XLSX 导入的真实业务数据（is_simulated=0），按数据集映射并写入业务表。",
        "source": "CSV / XLSX 手工导入",
    },
    MODE_EXTERNAL: {
        "key": MODE_EXTERNAL,
        "label": "外部真实数据",
        "short_label": "外部真实",
        "description": "从公开外部 API 自动采集的行业背景指标（当前为 World Bank WDI），仅作行业参考，不与企业内部运营数据混合汇总。",
        "source": "World Bank WDI 公开 API",
    },
}

OPERATIONAL_TABLES = ["sales_orders", "production_plans", "bom_lines", "inventory_snapshots", "purchase_orders"]
MASTER_TABLES = ["factories", "warehouses", "products", "materials", "suppliers", "customers"]


def _has_simulated_rows(conn) -> bool:
    row = conn.execute("SELECT value FROM demo_meta WHERE key='simulated_data'").fetchone()
    if row and row["value"] == "1":
        return True
    for t in ("sales_orders", "production_plans", "inventory_snapshots", "purchase_orders"):
        r = conn.execute(f"SELECT 1 FROM {t} WHERE is_simulated=1 LIMIT 1").fetchone()
        if r:
            return True
    return False


def get_mode(conn=None) -> str:
    """Return the active data environment; falls back by inspecting existing data."""
    if conn is None:
        with db.connect() as c:
            return get_mode(c)
    row = conn.execute("SELECT value FROM app_settings WHERE key='data_environment'").fetchone()
    if row and row["value"] in MODE_META:
        return row["value"]
    return MODE_SIMULATED if _has_simulated_rows(conn) else MODE_MANUAL


def set_mode(mode: str, conn=None) -> str:
    if mode not in MODE_META:
        raise ValueError("数据环境仅支持 simulated / manual / external")
    ts = now_iso()
    sql = (
        "INSERT INTO app_settings(key, value, updated_at) VALUES('data_environment', ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at"
    )
    if conn is None:
        db.execute(sql, (mode, ts))
    else:
        conn.execute(sql, (mode, ts))
    return mode


def sim_flag(mode: str | None = None) -> int | None:
    mode = mode or get_mode()
    if mode == MODE_EXTERNAL:
        return None
    return 1 if mode == MODE_SIMULATED else 0


def env_filter(alias: str, conn_or_mode) -> tuple[str, list[Any]]:
    """Return an SQL fragment + params to scope an alias to the active environment.

    In external mode there are no internal operational rows, so ``AND 1=0`` is returned.
    """
    mode = conn_or_mode if isinstance(conn_or_mode, str) else get_mode(conn_or_mode)
    if mode == MODE_EXTERNAL:
        return " AND 1=0", []
    flag = 1 if mode == MODE_SIMULATED else 0
    return f" AND {alias}.is_simulated=?", [flag]


def _env_counts(conn, mode: str) -> tuple[dict[str, int], int, str | None]:
    if mode == MODE_EXTERNAL:
        ext = conn.execute("SELECT COUNT(*) AS c FROM external_points").fetchone()["c"]
        row = conn.execute("SELECT MAX(fetched_at) AS m FROM external_points").fetchone()
        return {"external_points": ext}, ext, (row["m"] if row else None)
    flag = 1 if mode == MODE_SIMULATED else 0
    counts: dict[str, int] = {}
    for t in OPERATIONAL_TABLES:
        counts[t] = conn.execute(f"SELECT COUNT(*) AS c FROM {t} WHERE is_simulated=?", (flag,)).fetchone()["c"]
    master_total = 0
    master_all = 0
    for t in MASTER_TABLES:
        master_total += conn.execute(f"SELECT COUNT(*) AS c FROM {t} WHERE is_simulated=?", (flag,)).fetchone()["c"]
        master_all += conn.execute(f"SELECT COUNT(*) AS c FROM {t}").fetchone()["c"]
    counts["masters"] = master_total
    counts["masters_all"] = master_all
    total = sum(counts[t] for t in OPERATIONAL_TABLES)
    latest = None
    for t in OPERATIONAL_TABLES:
        row = conn.execute(f"SELECT MAX(updated_at) AS m FROM {t} WHERE is_simulated=?", (flag,)).fetchone()
        if row and row["m"] and (latest is None or row["m"] > latest):
            latest = row["m"]
    return counts, total, latest


CLEAR_MANUAL_TABLES = MASTER_TABLES + OPERATIONAL_TABLES


def clear_manual_data(conn) -> dict:
    """Delete everything produced by manual CSV/XLSX uploads.

    Removes rows with ``is_simulated=0`` from master and operational tables, the
    manual import batch history, and derived manual results (alerts / MRP runs /
    reports). Simulated demo data is untouched. If the active environment was
    ``manual`` it is switched back to ``simulated``.
    """
    deleted: dict[str, int] = {}
    for t in CLEAR_MANUAL_TABLES:
        cur = conn.execute(f"DELETE FROM {t} WHERE is_simulated=0")
        deleted[t] = max(cur.rowcount or 0, 0)
    cur = conn.execute("DELETE FROM import_batches WHERE is_simulated=0")
    deleted["import_batches"] = max(cur.rowcount or 0, 0)
    for t in ("alerts", "mrp_runs"):
        cur = conn.execute(f"DELETE FROM {t} WHERE data_env=?", (MODE_MANUAL,))
        deleted[t] = max(cur.rowcount or 0, 0)
    report_files: list[str] = []
    for r in conn.execute("SELECT file_path FROM reports WHERE data_env=?", (MODE_MANUAL,)).fetchall():
        if r["file_path"]:
            report_files.append(r["file_path"])
    cur = conn.execute("DELETE FROM reports WHERE data_env=?", (MODE_MANUAL,))
    deleted["reports"] = max(cur.rowcount or 0, 0)

    previous_mode = get_mode(conn)
    current_mode = previous_mode
    if previous_mode == MODE_MANUAL:
        current_mode = set_mode(MODE_SIMULATED, conn)

    # Report XLSX files live under data/reports; remove the manual ones after DB cleanup.
    for p in report_files:
        try:
            path = Path(p)
            if not path.is_absolute():
                path = Path(config.ROOT_DIR) / path
            if path.exists() and path.is_file():
                path.unlink()
        except Exception:
            pass

    deleted["total_facts"] = sum(deleted[t] for t in OPERATIONAL_TABLES)
    deleted["total_masters"] = sum(deleted[t] for t in MASTER_TABLES)
    return {
        "cleared": True,
        "deleted": deleted,
        "previous_mode": previous_mode,
        "current_mode": current_mode,
    }


def environment_payload(conn=None) -> dict:
    if conn is None:
        with db.connect() as c:
            return environment_payload(c)
    current = get_mode(conn)
    modes = []
    for key in MODES:
        meta = dict(MODE_META[key])
        counts, total, latest = _env_counts(conn, key)
        meta.update({
            "counts": counts,
            "total_records": total,
            "ready": total > 0,
            "last_updated_at": latest,
            "active": key == current,
        })
        modes.append(meta)
    return {
        "current": current,
        "current_label": MODE_META[current]["label"],
        "current_description": MODE_META[current]["description"],
        "modes": modes,
        "note": "切换数据环境仅改变看板、MRP、预警、报表与任务读取的数据范围；基础主数据按编码共享。",
    }
