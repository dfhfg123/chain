"""Application configuration and runtime paths."""
from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
_data_dir = Path(os.environ.get("APP_DATA_DIR", str(ROOT_DIR / "data")))
_timezone = os.environ.get("APP_TIMEZONE", "Asia/Shanghai")


def configure(data_dir: str | Path | None = None) -> None:
    global _data_dir
    if data_dir is not None:
        _data_dir = Path(data_dir)


def data_dir() -> Path:
    _data_dir.mkdir(parents=True, exist_ok=True)
    return _data_dir


def uploads_dir() -> Path:
    p = data_dir() / "uploads"
    p.mkdir(parents=True, exist_ok=True)
    return p


def reports_dir() -> Path:
    p = data_dir() / "reports"
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    return data_dir() / "app.db"


def secret_key_path() -> Path:
    return data_dir() / ".secret_key"


def admin_password() -> str:
    return os.environ.get("APP_ADMIN_PASSWORD", "")


def max_upload_mb() -> int:
    return int(os.environ.get("APP_MAX_UPLOAD_MB", "20"))


def timezone_name() -> str:
    return os.environ.get("APP_TIMEZONE", _timezone)


def public_base_url() -> str:
    return os.environ.get("APP_PUBLIC_URL", "http://localhost:8000").rstrip("/")
