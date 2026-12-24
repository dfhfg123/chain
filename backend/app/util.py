"""Shared date/number/text helpers used by ETL, analytics and MRP."""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def today() -> date:
    return date.today()


def today_iso() -> str:
    return today().isoformat()


def parse_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # Excel serial date
        try:
            n = float(value)
            if 1 <= n <= 2958465:
                return (datetime(1899, 12, 30) + timedelta(days=n)).date()
        except Exception:
            return None
    s = str(value).strip()
    if not s:
        return None
    s = s.replace("年", "-").replace("月", "-").replace("日", "").replace("/", "-").replace(".", "-")
    s = re.sub(r"\s+", " ", s)
    # strip time part
    if len(s) >= 10 and re.match(r"^\d{4}-\d{1,2}-\d{1,2}", s):
        s = s[:10]
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d-%m-%Y", "%m/%d/%Y", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    if re.match(r"^\d{4}-\d{1,2}-\d{1,2}", s):
        try:
            y, m, d = [int(x) for x in s.split("-")[:3]]
            return date(y, m, d)
        except Exception:
            return None
    return None


def parse_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        f = float(value)
        return None if math.isnan(f) or math.isinf(f) else f
    s = str(value).strip()
    if not s or s.lower() in ("na", "n/a", "null", "none", "-", "—", "--"):
        return None
    s = s.replace(",", "").replace("，", "").replace(" ", "")
    s = s.replace("¥", "").replace("￥", "").replace("$", "").replace("€", "")
    if s.endswith("%"):
        s = s[:-1]
    try:
        f = float(s)
        return None if math.isnan(f) or math.isinf(f) else f
    except Exception:
        return None


def parse_bool(value: Any, default: bool = True) -> bool:
    if value is None or str(value).strip() == "":
        return default
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in ("1", "true", "yes", "y", "是", "启用", "共享", "可共享"):
        return True
    if s in ("0", "false", "no", "n", "否", "停用", "不共享", "不可共享"):
        return False
    return default


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    return str(value).strip()


def clean_code(value: Any) -> str:
    """Codes are always text; integer-like floats get their decimal part removed."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def to_float(value: Any, default: float | None = None) -> float | None:
    n = parse_number(value)
    return default if n is None else n


def round_qty(value: float | None, digits: int = 4) -> float | None:
    if value is None:
        return None
    if abs(value - round(value)) < 1e-9:
        return float(round(value))
    return round(float(value), digits)


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def loads(value: Any, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return default


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def date_range(from_s: str | None, to_s: str | None, default_days: int = 30) -> tuple[date, date]:
    end = parse_date(to_s) or today()
    start = parse_date(from_s) or (end - timedelta(days=default_days - 1))
    if start > end:
        start, end = end, start
    return start, end


def month_period(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    if month == 12:
        end = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        end = date(year, month + 1, 1) - timedelta(days=1)
    return start, end


def prev_month(year: int, month: int) -> tuple[int, int]:
    return (year - 1, 12) if month == 1 else (year, month - 1)


def fmt_pct(num: float | None, den: float | None, digits: int = 4) -> float | None:
    if num is None or den is None or den == 0:
        return None
    return round(num / den, digits)


def stable_id(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
