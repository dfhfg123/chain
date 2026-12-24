"""SQLite access layer and schema definition."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterable

from . import config
from .util import now_iso

_SCHEMA_LOCK = threading.Lock()
_INITIALIZED = False

WORLD_BANK_DEFAULT_API_URL = (
    "https://api.worldbank.org/v2/country/WLD/indicator/{indicator}?format=json&per_page=100"
)
WORLD_BANK_DEFAULT_INDICATORS: list[dict[str, str]] = [
    {"code": "NV.IND.MANF.KD", "name": "全球制造业增加值（不变价）", "unit": "constant 2015 US$", "category": "制造"},
    {"code": "NV.IND.MANF.ZS", "name": "制造业增加值占GDP比重", "unit": "% of GDP", "category": "制造"},
    {"code": "NV.IND.TOTL.ZS", "name": "工业增加值占GDP比重", "unit": "% of GDP", "category": "制造"},
    {"code": "NV.AGR.TOTL.ZS", "name": "农业增加值占GDP比重", "unit": "% of GDP", "category": "宏观"},
    {"code": "TG.VAL.TOTL.GD.ZS", "name": "商品贸易占GDP比重", "unit": "% of GDP", "category": "贸易"},
    {"code": "NE.EXP.GNFS.ZS", "name": "出口占GDP比重", "unit": "% of GDP", "category": "贸易"},
    {"code": "NE.IMP.GNFS.ZS", "name": "进口占GDP比重", "unit": "% of GDP", "category": "贸易"},
    {"code": "BX.GSR.MRCH.CD", "name": "商品出口额", "unit": "current US$", "category": "贸易"},
    {"code": "BM.GSR.MRCH.CD", "name": "商品进口额", "unit": "current US$", "category": "贸易"},
    {"code": "TX.VAL.TECH.MF.ZS", "name": "高技术产品出口占比", "unit": "% of manufactured exports", "category": "贸易"},
    {"code": "LP.LPI.OVRL.XQ", "name": "物流绩效指数", "unit": "1-5 分", "category": "物流"},
    {"code": "FP.CPI.TOTL.ZG", "name": "通货膨胀率", "unit": "annual %", "category": "风险"},
    {"code": "SL.UEM.TOTL.ZS", "name": "失业率", "unit": "% of labor force", "category": "风险"},
    {"code": "NY.GDP.MKTP.CD", "name": "全球GDP（现价美元）", "unit": "current US$", "category": "宏观"},
    {"code": "SP.POP.TOTL", "name": "全球人口", "unit": "people", "category": "宏观"},
]
LEGACY_WORLD_BANK_CODES = {"NV.IND.MANF.KD", "NV.IND.MANF.ZS"}

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS units (
    code TEXT PRIMARY KEY,
    name TEXT
);

CREATE TABLE IF NOT EXISTS unit_conversions (
    from_unit TEXT NOT NULL,
    to_unit TEXT NOT NULL,
    factor REAL NOT NULL,
    PRIMARY KEY (from_unit, to_unit)
);

CREATE TABLE IF NOT EXISTS factories (
    code TEXT PRIMARY KEY,
    name TEXT,
    location TEXT,
    is_simulated INTEGER DEFAULT 0,
    batch_id INTEGER,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS warehouses (
    code TEXT PRIMARY KEY,
    name TEXT,
    factory_code TEXT,
    shareable INTEGER DEFAULT 1,
    is_simulated INTEGER DEFAULT 0,
    batch_id INTEGER,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS products (
    code TEXT PRIMARY KEY,
    name TEXT,
    category TEXT,
    unit TEXT,
    is_simulated INTEGER DEFAULT 0,
    batch_id INTEGER,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS materials (
    code TEXT PRIMARY KEY,
    name TEXT,
    category TEXT,
    unit TEXT,
    safety_stock REAL,
    lead_time_days REAL,
    is_simulated INTEGER DEFAULT 0,
    batch_id INTEGER,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS suppliers (
    code TEXT PRIMARY KEY,
    name TEXT,
    contact TEXT,
    is_simulated INTEGER DEFAULT 0,
    batch_id INTEGER,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS customers (
    code TEXT PRIMARY KEY,
    name TEXT,
    is_simulated INTEGER DEFAULT 0,
    batch_id INTEGER,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS sales_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no TEXT NOT NULL,
    line_no TEXT NOT NULL DEFAULT '1',
    customer_code TEXT NOT NULL,
    product_code TEXT NOT NULL,
    order_date TEXT NOT NULL,
    required_date TEXT NOT NULL,
    ordered_qty REAL NOT NULL,
    delivered_qty REAL NOT NULL DEFAULT 0,
    delivery_date TEXT,
    unit TEXT,
    standard_ordered_qty REAL,
    standard_delivered_qty REAL,
    base_unit TEXT,
    etl_warnings TEXT,
    batch_id INTEGER,
    is_simulated INTEGER DEFAULT 0,
    created_at TEXT,
    updated_at TEXT,
    UNIQUE(order_no, line_no, is_simulated)
);

CREATE TABLE IF NOT EXISTS production_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_no TEXT NOT NULL,
    factory_code TEXT NOT NULL,
    product_code TEXT NOT NULL,
    plan_date TEXT NOT NULL,
    planned_qty REAL NOT NULL,
    actual_qty REAL,
    status TEXT NOT NULL DEFAULT 'confirmed',
    unit TEXT,
    standard_planned_qty REAL,
    standard_actual_qty REAL,
    base_unit TEXT,
    etl_warnings TEXT,
    batch_id INTEGER,
    is_simulated INTEGER DEFAULT 0,
    created_at TEXT,
    updated_at TEXT,
    UNIQUE(plan_no, factory_code, product_code, plan_date, is_simulated)
);

CREATE TABLE IF NOT EXISTS bom_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_code TEXT NOT NULL,
    material_code TEXT NOT NULL,
    qty_per REAL NOT NULL,
    scrap_rate REAL NOT NULL DEFAULT 0,
    effective_from TEXT NOT NULL,
    effective_to TEXT,
    unit TEXT,
    standard_qty_per REAL,
    base_unit TEXT,
    etl_warnings TEXT,
    batch_id INTEGER,
    is_simulated INTEGER DEFAULT 0,
    created_at TEXT,
    updated_at TEXT,
    UNIQUE(product_code, material_code, effective_from, is_simulated)
);

CREATE TABLE IF NOT EXISTS inventory_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_date TEXT NOT NULL,
    factory_code TEXT NOT NULL,
    warehouse_code TEXT NOT NULL,
    item_type TEXT NOT NULL DEFAULT 'material',
    item_code TEXT NOT NULL,
    unit TEXT,
    on_hand_qty REAL NOT NULL,
    reserved_qty REAL NOT NULL DEFAULT 0,
    frozen_qty REAL NOT NULL DEFAULT 0,
    standard_on_hand_qty REAL,
    standard_reserved_qty REAL,
    standard_frozen_qty REAL,
    base_unit TEXT,
    etl_warnings TEXT,
    batch_id INTEGER,
    is_simulated INTEGER DEFAULT 0,
    created_at TEXT,
    updated_at TEXT,
    UNIQUE(snapshot_date, warehouse_code, item_code, is_simulated)
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    po_no TEXT NOT NULL,
    line_no TEXT NOT NULL DEFAULT '1',
    supplier_code TEXT NOT NULL,
    factory_code TEXT NOT NULL,
    material_code TEXT NOT NULL,
    order_date TEXT NOT NULL,
    promised_date TEXT NOT NULL,
    ordered_qty REAL NOT NULL,
    qualified_received_qty REAL NOT NULL DEFAULT 0,
    rejected_qty REAL NOT NULL DEFAULT 0,
    receipt_date TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    unit TEXT,
    standard_ordered_qty REAL,
    standard_received_qty REAL,
    standard_rejected_qty REAL,
    base_unit TEXT,
    etl_warnings TEXT,
    batch_id INTEGER,
    is_simulated INTEGER DEFAULT 0,
    created_at TEXT,
    updated_at TEXT,
    UNIQUE(po_no, line_no, is_simulated)
);

CREATE TABLE IF NOT EXISTS external_points (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_code TEXT NOT NULL,
    indicator_code TEXT NOT NULL,
    indicator_name TEXT,
    observation_date TEXT NOT NULL,
    value REAL,
    unit TEXT,
    source_name TEXT,
    source_url TEXT,
    fetched_at TEXT,
    UNIQUE(source_code, indicator_code, observation_date)
);

CREATE TABLE IF NOT EXISTS import_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_type TEXT NOT NULL,
    filename TEXT,
    sheet_name TEXT,
    mapping_json TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    total_rows INTEGER DEFAULT 0,
    inserted_rows INTEGER DEFAULT 0,
    updated_rows INTEGER DEFAULT 0,
    skipped_rows INTEGER DEFAULT 0,
    duplicate_rows INTEGER DEFAULT 0,
    warning_count INTEGER DEFAULT 0,
    error_count INTEGER DEFAULT 0,
    warnings_json TEXT,
    errors_json TEXT,
    task_id INTEGER,
    is_simulated INTEGER DEFAULT 0,
    created_at TEXT,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS mrp_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    as_of TEXT NOT NULL,
    horizon_weeks INTEGER NOT NULL,
    filters_json TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    summary_json TEXT,
    result_json TEXT,
    error TEXT,
    data_updated_at TEXT,
    data_env TEXT DEFAULT 'simulated',
    task_id INTEGER,
    created_at TEXT,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_key TEXT NOT NULL UNIQUE,
    data_env TEXT DEFAULT 'simulated',
    alert_type TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'warning',
    status TEXT NOT NULL DEFAULT 'open',
    title TEXT,
    description TEXT,
    entity_json TEXT,
    details_json TEXT,
    first_detected_at TEXT,
    last_detected_at TEXT,
    handled_at TEXT,
    resolved_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_type TEXT NOT NULL,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    period_label TEXT,
    title TEXT,
    filters_json TEXT,
    file_path TEXT,
    file_name TEXT,
    file_size INTEGER,
    status TEXT NOT NULL DEFAULT 'generating',
    error TEXT,
    summary_json TEXT,
    data_updated_at TEXT,
    has_simulated INTEGER DEFAULT 0,
    data_env TEXT DEFAULT 'simulated',
    created_by TEXT,
    task_id INTEGER,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS email_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    dry_run INTEGER NOT NULL DEFAULT 1,
    real_send_enabled INTEGER NOT NULL DEFAULT 0,
    sender_email TEXT,
    sender_name TEXT,
    provider TEXT NOT NULL DEFAULT 'graph',
    tenant_id TEXT,
    client_id TEXT,
    client_secret_enc TEXT,
    redirect_uri TEXT,
    smtp_host TEXT,
    smtp_port INTEGER DEFAULT 465,
    smtp_security TEXT DEFAULT 'ssl',
    smtp_username TEXT,
    smtp_password_enc TEXT,
    allowed_recipients_json TEXT,
    default_recipients_json TEXT,
    default_cc_json TEXT,
    subject_template TEXT,
    body_template TEXT,
    test_recipient TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS email_tokens (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    access_token_enc TEXT,
    refresh_token_enc TEXT,
    expires_at TEXT,
    account_email TEXT,
    scope TEXT,
    connected_at TEXT,
    status TEXT DEFAULT 'not_configured',
    error TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS email_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id INTEGER,
    mode TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    recipients_json TEXT,
    cc_json TEXT,
    subject TEXT,
    body TEXT,
    attachment_name TEXT,
    error TEXT,
    graph_request_id TEXT,
    is_test INTEGER DEFAULT 0,
    confirmed INTEGER DEFAULT 0,
    idempotency_key TEXT UNIQUE,
    task_id INTEGER,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_type TEXT NOT NULL,
    title TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    params_json TEXT,
    result_json TEXT,
    result_ref TEXT,
    error TEXT,
    retryable INTEGER NOT NULL DEFAULT 1,
    idempotency_key TEXT,
    retry_of INTEGER,
    attempt INTEGER DEFAULT 1,
    started_at TEXT,
    ended_at TEXT,
    created_at TEXT,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_idem ON tasks(idempotency_key);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);

CREATE TABLE IF NOT EXISTS task_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    ts TEXT,
    level TEXT DEFAULT 'info',
    message TEXT
);
CREATE INDEX IF NOT EXISTS idx_task_logs_task ON task_logs(task_id);

CREATE TABLE IF NOT EXISTS scheduled_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    job_type TEXT NOT NULL,
    report_type TEXT,
    schedule_type TEXT NOT NULL DEFAULT 'daily',
    time_of_day TEXT NOT NULL DEFAULT '08:00',
    day_of_week INTEGER DEFAULT 0,
    day_of_month INTEGER DEFAULT 1,
    filters_json TEXT,
    recipients_json TEXT,
    cc_json TEXT,
    subject_template TEXT,
    body_template TEXT,
    allow_real_send INTEGER NOT NULL DEFAULT 0,
    confirm_real_send INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT,
    next_run_at TEXT,
    last_status TEXT,
    last_error TEXT,
    last_task_id INTEGER,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS data_sources (
    code TEXT PRIMARY KEY,
    name TEXT,
    source_type TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    config_json TEXT,
    status TEXT DEFAULT 'ready',
    last_run_at TEXT,
    last_result TEXT,
    last_error TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS oauth_states (
    state TEXT PRIMARY KEY,
    created_at TEXT,
    expires_at TEXT
);

CREATE TABLE IF NOT EXISTS demo_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(config.db_path()), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


@contextmanager
def connect():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def execute(sql: str, params: Iterable[Any] = ()) -> int:
    with connect() as conn:
        cur = conn.execute(sql, tuple(params))
        return cur.lastrowid


def query_all(sql: str, params: Iterable[Any] = ()) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]


def query_one(sql: str, params: Iterable[Any] = ()) -> dict | None:
    with connect() as conn:
        row = conn.execute(sql, tuple(params)).fetchone()
        return dict(row) if row else None


def init_db() -> None:
    global _INITIALIZED
    with _SCHEMA_LOCK:
        config.data_dir()
        config.uploads_dir()
        config.reports_dir()
        conn = get_connection()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA_SQL)
            _run_migrations(conn)
            _seed_defaults(conn)
            conn.commit()
        finally:
            conn.close()
        _INITIALIZED = True


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    try:
        return any(r["name"] == column for r in conn.execute(f"PRAGMA table_info({table})").fetchall())
    except Exception:
        return False


ENV_SCOPED_UNIQUE: dict[str, list[str]] = {
    "sales_orders": ["order_no", "line_no"],
    "production_plans": ["plan_no", "factory_code", "product_code", "plan_date"],
    "bom_lines": ["product_code", "material_code", "effective_from"],
    "inventory_snapshots": ["snapshot_date", "warehouse_code", "item_code"],
    "purchase_orders": ["po_no", "line_no"],
}


def _unique_has_env(conn: sqlite3.Connection, table: str, cols: list[str]) -> bool:
    for idx in conn.execute(f"PRAGMA index_list({table})").fetchall():
        if not idx["unique"]:
            continue
        idx_cols = [r["name"] for r in conn.execute(f"PRAGMA index_info({idx['name']})").fetchall()]
        if idx_cols == cols + ["is_simulated"]:
            return True
    return False


def _migrate_env_scoped_unique(conn: sqlite3.Connection) -> None:
    """Allow identical business keys in simulated and manual environments.

    Rebuilds legacy tables whose UNIQUE constraint did not include ``is_simulated``
    so manual uploads can never overwrite simulated demo rows (and vice versa).
    """
    for table, cols in ENV_SCOPED_UNIQUE.items():
        if not _has_column(conn, table, "is_simulated"):
            continue
        if _unique_has_env(conn, table, cols):
            continue
        row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if not row or not row["sql"]:
            continue
        old_unique = f"UNIQUE({', '.join(cols)})"
        new_unique = f"UNIQUE({', '.join(cols + ['is_simulated'])})"
        ddl = row["sql"]
        if old_unique not in ddl:
            continue
        new_table = f"{table}__env_mig"
        new_ddl = ddl.replace(old_unique, new_unique, 1).replace(f"CREATE TABLE {table}", f"CREATE TABLE {new_table}", 1)
        if new_ddl == ddl:
            new_ddl = ddl.replace(old_unique, new_unique, 1).replace(f"CREATE TABLE IF NOT EXISTS {table}", f"CREATE TABLE {new_table}", 1)
        all_cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        col_sql = ", ".join(all_cols)
        conn.execute(f"DROP TABLE IF EXISTS {new_table}")
        conn.execute(new_ddl)
        conn.execute(f"INSERT INTO {new_table} ({col_sql}) SELECT {col_sql} FROM {table}")
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {new_table} RENAME TO {table}")


def _migrate_world_bank_indicators(conn: sqlite3.Connection) -> None:
    """Upgrade the legacy 2-indicator World Bank config to the richer default catalog.

    Customised indicator lists are left untouched; only the old default pair/empty
    config is replaced so existing data directories pick up the new indicators.
    """
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='data_sources'"
    ).fetchone()
    if not exists:
        return
    row = conn.execute("SELECT config_json FROM data_sources WHERE code='world_bank'").fetchone()
    if not row:
        return
    try:
        cfg = json.loads(row["config_json"] or "{}")
    except Exception:
        cfg = {}
    indicators = cfg.get("indicators") or []
    codes = {str(i.get("code") or "").strip() for i in indicators if isinstance(i, dict)}
    if codes and not codes.issubset(LEGACY_WORLD_BANK_CODES):
        return
    cfg["api_url"] = cfg.get("api_url") or WORLD_BANK_DEFAULT_API_URL
    cfg["indicators"] = [dict(i) for i in WORLD_BANK_DEFAULT_INDICATORS]
    conn.execute(
        "UPDATE data_sources SET config_json=?, updated_at=? WHERE code='world_bank'",
        (json.dumps(cfg, ensure_ascii=False), now_iso()),
    )


def _migrate_email_provider_columns(conn: sqlite3.Connection) -> None:
    """Add SMTP/provider columns to legacy email_config tables."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='email_config'"
    ).fetchone():
        return
    columns = {
        "provider": "TEXT NOT NULL DEFAULT 'graph'",
        "smtp_host": "TEXT",
        "smtp_port": "INTEGER DEFAULT 465",
        "smtp_security": "TEXT DEFAULT 'ssl'",
        "smtp_username": "TEXT",
        "smtp_password_enc": "TEXT",
    }
    for name, ddl in columns.items():
        if not _has_column(conn, "email_config", name):
            conn.execute(f"ALTER TABLE email_config ADD COLUMN {name} {ddl}")
    conn.execute("UPDATE email_config SET provider='graph' WHERE provider IS NULL OR provider=''")
    conn.execute("UPDATE email_config SET smtp_port=465 WHERE smtp_port IS NULL")
    conn.execute("UPDATE email_config SET smtp_security='ssl' WHERE smtp_security IS NULL OR smtp_security=''")


def _run_migrations(conn: sqlite3.Connection) -> None:
    """Lightweight forward-only migrations for existing SQLite data directories."""
    _migrate_env_scoped_unique(conn)
    _migrate_world_bank_indicators(conn)
    _migrate_email_provider_columns(conn)
    for table in ("mrp_runs", "alerts", "reports"):
        if not _has_column(conn, table, "data_env"):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN data_env TEXT")
    for table in ("mrp_runs", "alerts"):
        conn.execute(f"UPDATE {table} SET data_env='simulated' WHERE data_env IS NULL OR data_env=''")
    # Infer pre-existing report environment when possible
    if _has_column(conn, "reports", "has_simulated"):
        conn.execute(
            "UPDATE reports SET data_env = CASE WHEN has_simulated=1 THEN 'simulated' ELSE 'manual' END "
            "WHERE data_env IS NULL OR data_env=''"
        )
    else:
        conn.execute("UPDATE reports SET data_env='simulated' WHERE data_env IS NULL OR data_env=''")
    # Prefix legacy alert keys so simulated/manual environments never collide
    conn.execute(
        "UPDATE alerts SET alert_key = 'simulated:' || alert_key "
        "WHERE data_env='simulated' AND alert_key NOT LIKE 'simulated:%'"
    )


def _seed_defaults(conn: sqlite3.Connection) -> None:
    units = [
        ("件", "件"),
        ("kg", "千克"),
        ("g", "克"),
        ("吨", "吨"),
        ("盒", "盒"),
        ("箱", "箱"),
    ]
    conn.executemany("INSERT OR IGNORE INTO units(code, name) VALUES(?, ?)", units)
    conversions = [
        ("g", "kg", 0.001),
        ("kg", "g", 1000.0),
        ("吨", "kg", 1000.0),
        ("kg", "吨", 0.001),
        ("盒", "件", 100.0),
        ("件", "盒", 0.01),
        ("箱", "件", 12.0),
        ("件", "箱", 1 / 12.0),
    ]
    conn.executemany(
        "INSERT OR IGNORE INTO unit_conversions(from_unit, to_unit, factor) VALUES(?, ?, ?)",
        conversions,
    )
    conn.execute(
        """INSERT OR IGNORE INTO email_config
        (id, dry_run, real_send_enabled, sender_email, sender_name, tenant_id, client_id,
         redirect_uri, allowed_recipients_json, default_recipients_json, default_cc_json,
         subject_template, body_template, updated_at)
        VALUES(1, 1, 0, '', '', '', '', ?, '[]', '[]', '[]', ?, ?, ?)""",
        (
            config.public_base_url() + "/api/email/auth/callback",
            "供应链运营{report_type}报告 - {period_label}",
            "各位好：\n\n附件为 {report_title}（统计周期：{period_label}），生成时间：{generated_at}。\n\n核心摘要：\n{summary}\n\n本邮件由供应链运营数据分析平台自动生成，请查收。\n\n{company}",
            now_iso(),
        ),
    )
    conn.execute(
        """INSERT OR IGNORE INTO email_tokens(id, status, updated_at) VALUES(1, 'not_configured', ?)""",
        (now_iso(),),
    )
    conn.execute(
        """INSERT OR IGNORE INTO data_sources(code, name, source_type, enabled, config_json, status, updated_at)
        VALUES('file_upload', '文件导入（CSV / XLSX）', 'file', 1, ?, 'ready', ?)""",
        ('{"max_upload_mb": 20, "allowed_extensions": [".csv", ".xlsx"]}', now_iso()),
    )
    conn.execute(
        """INSERT OR IGNORE INTO data_sources(code, name, source_type, enabled, config_json, status, updated_at)
        VALUES('world_bank', '世界银行公开行业统计', 'external_api', 1, ?, 'idle', ?)""",
        (
            json.dumps(
                {
                    "api_url": WORLD_BANK_DEFAULT_API_URL,
                    "indicators": [dict(i) for i in WORLD_BANK_DEFAULT_INDICATORS],
                },
                ensure_ascii=False,
            ),
            now_iso(),
        ),
    )


def is_initialized() -> bool:
    return _INITIALIZED


def reset_initialized_flag() -> None:
    global _INITIALIZED
    _INITIALIZED = False
