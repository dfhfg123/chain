"""Public external industry data integration (World Bank WDI by default)."""
from __future__ import annotations

from typing import Any

import httpx

from .. import db
from ..util import dumps, now_iso


def _source_row(conn, code: str = "world_bank") -> dict:
    row = conn.execute("SELECT * FROM data_sources WHERE code=?", (code,)).fetchone()
    if not row:
        raise ValueError("外部数据源配置不存在")
    return dict(row)


def refresh_external(conn=None) -> dict:
    own = conn is None
    conn = conn or db.get_connection()
    ts = now_iso()
    try:
        import concurrent.futures
        import json

        src = _source_row(conn, "world_bank")
        if not src["enabled"]:
            raise ValueError("外部数据源已禁用")
        cfg = json.loads(src.get("config_json") or "{}")
        api_url = cfg.get("api_url") or db.WORLD_BANK_DEFAULT_API_URL
        indicators = cfg.get("indicators") or [dict(i) for i in db.WORLD_BANK_DEFAULT_INDICATORS]

        def fetch_indicator(ind: dict) -> dict:
            code = ind.get("code")
            if not code:
                raise RuntimeError("World Bank 指标编码为空")
            url = api_url.replace("{indicator}", code)
            r = httpx.get(url, timeout=25, headers={"User-Agent": "SupplyChainAnalytics/1.0"})
            if r.status_code >= 400:
                raise RuntimeError(f"World Bank API HTTP {r.status_code}（{code}）")
            data = r.json()
            if not isinstance(data, list) or len(data) < 2 or data[1] is None:
                raise RuntimeError(f"World Bank 返回格式异常或无数据（{code}）")
            points = []
            for p in data[1]:
                if not isinstance(p, dict):
                    continue
                year = p.get("date")
                if year is None:
                    continue
                ind_name = ind.get("name")
                if not ind_name and isinstance(p.get("indicator"), dict):
                    ind_name = p["indicator"].get("value")
                points.append({
                    "indicator_code": code,
                    "indicator_name": ind_name or code,
                    "observation_date": f"{year}-12-31",
                    "value": p.get("value"),
                    "unit": ind.get("unit"),
                    "url": url,
                })
            return {
                "code": code,
                "name": ind.get("name") or code,
                "points": points,
                "url": url,
            }

        # Fetch indicators concurrently, then write in one deterministic pass so a
        # failed indicator does not leave a half-updated snapshot.
        workers = max(1, min(6, len(indicators)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            fetched = list(ex.map(fetch_indicator, indicators))

        results = []
        fetched_points = 0
        for item in fetched:
            count = 0
            for p in item["points"]:
                conn.execute(
                    """INSERT INTO external_points(source_code, indicator_code, indicator_name, observation_date,
                       value, unit, source_name, source_url, fetched_at)
                       VALUES('world_bank', ?, ?, ?, ?, ?, 'World Bank World Development Indicators', ?, ?)
                       ON CONFLICT(source_code, indicator_code, observation_date)
                       DO UPDATE SET indicator_name=excluded.indicator_name, value=excluded.value,
                         unit=excluded.unit, source_name=excluded.source_name, source_url=excluded.source_url, fetched_at=excluded.fetched_at""",
                    (
                        p["indicator_code"], p["indicator_name"], p["observation_date"],
                        p["value"], p["unit"], p["url"], ts,
                    ),
                )
                count += 1
            fetched_points += count
            results.append({"indicator_code": item["code"], "indicator_name": item["name"], "points": count})
        conn.execute(
            """UPDATE data_sources SET status='ready', last_run_at=?, last_result=?, last_error=NULL, updated_at=?
               WHERE code='world_bank'""",
            (ts, dumps({"indicators": results, "points": fetched_points, "fetched_at": ts}), ts),
        )
        conn.commit()
        return {"ok": True, "source": "world_bank", "fetched_points": fetched_points, "indicators": results, "fetched_at": ts}
    except Exception as e:
        msg = str(e)[:500]
        try:
            conn.execute(
                """UPDATE data_sources SET status='error', last_run_at=?, last_error=?, updated_at=?
                   WHERE code='world_bank'""",
                (ts, msg, ts),
            )
            conn.commit()
        except Exception:
            pass
        raise RuntimeError(f"外部行业数据抓取失败：{msg}")
    finally:
        if own:
            conn.close()


def external_fetch_task(task_id: int, params: dict) -> dict:
    from . import tasks as task_service
    try:
        res = refresh_external()
        task_service.log(task_id, f"外部数据抓取成功：{res['fetched_points']} 条数据点")
        return res
    except Exception as e:
        task_service.log(task_id, str(e), "error")
        raise


def get_external_data(conn=None) -> dict:
    own = conn is None
    conn = conn or db.get_connection()
    try:
        src = dict(conn.execute("SELECT * FROM data_sources WHERE code='world_bank'").fetchone())
        import json
        cfg = json.loads(src.get("config_json") or "{}")
        points = [dict(r) for r in conn.execute("SELECT * FROM external_points WHERE source_code='world_bank' ORDER BY indicator_code, observation_date DESC").fetchall()]
        by_ind: dict[str, list] = {}
        for p in points:
            by_ind.setdefault(p["indicator_code"], []).append(p)
        indicators = []
        for ind in cfg.get("indicators", []):
            pts = sorted(by_ind.get(ind["code"], []), key=lambda x: x["observation_date"])
            valued = [p for p in pts if p.get("value") is not None]
            latest = valued[-1] if valued else (pts[-1] if pts else None)
            indicators.append({
                "code": ind["code"], "name": ind.get("name"), "unit": ind.get("unit"),
                "category": ind.get("category") or "其他",
                "configured": True, "points": pts, "count": len(pts),
                "latest": latest,
                "fetched_at": latest["fetched_at"] if latest else None,
                "source_name": latest["source_name"] if latest else "World Bank WDI",
                "source_url": latest["source_url"] if latest else None,
            })
        # include any extra stored indicators not in config
        configured_codes = {i["code"] for i in indicators}
        for code, pts in by_ind.items():
            if code in configured_codes:
                continue
            pts = sorted(pts, key=lambda x: x["observation_date"])
            valued = [p for p in pts if p.get("value") is not None]
            latest = valued[-1] if valued else pts[-1]
            indicators.append({
                "code": code, "name": latest.get("indicator_name"), "unit": latest.get("unit"),
                "category": "其他",
                "configured": False, "points": pts, "count": len(pts), "latest": latest,
                "fetched_at": latest["fetched_at"], "source_name": latest.get("source_name"),
                "source_url": latest.get("source_url"),
            })
        return {
            "source": {
                "code": "world_bank", "name": src.get("name"), "enabled": bool(src["enabled"]),
                "status": src.get("status"), "last_run_at": src.get("last_run_at"),
                "last_error": src.get("last_error"), "last_result": json.loads(src.get("last_result") or "{}"),
                "config": cfg,
            },
            "indicators": indicators,
            "total_points": len(points),
            "note": "外部公开年度指标仅作行业背景参考，不与企业内部运营数据混合计算；数据来源为 World Bank WDI，最新年度可能因发布滞后为空。",
        }
    finally:
        if own:
            conn.close()


def list_data_sources() -> list[dict]:
    rows = db.query_all("SELECT * FROM data_sources ORDER BY code")
    import json
    for r in rows:
        try:
            r["config"] = json.loads(r.get("config_json") or "{}")
        except Exception:
            r["config"] = {}
        try:
            r["last_result"] = json.loads(r.get("last_result") or "{}")
        except Exception:
            r["last_result"] = {}
        r.pop("config_json", None)
    return rows


def update_data_source(code: str, payload: dict) -> dict:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM data_sources WHERE code=?", (code,)).fetchone()
        if not row:
            raise ValueError("数据源不存在")
        sets = []
        vals: list[Any] = []
        if "enabled" in payload:
            sets.append("enabled=?")
            vals.append(1 if payload["enabled"] else 0)
        if "config" in payload and code == "world_bank":
            import json
            cfg = payload["config"] or {}
            url = str(cfg.get("api_url") or "").strip()
            if not url.startswith("https://api.worldbank.org/"):
                raise ValueError("API 地址必须为 https://api.worldbank.org/ 开头的世界银行 API")
            indicators = cfg.get("indicators") or []
            cleaned = []
            for ind in indicators:
                c = str(ind.get("code") or "").strip()
                if not c:
                    raise ValueError("指标编码不能为空")
                cleaned.append({
                    "code": c,
                    "name": str(ind.get("name") or c),
                    "unit": str(ind.get("unit") or ""),
                    "category": str(ind.get("category") or "其他").strip() or "其他",
                })
            if not cleaned:
                raise ValueError("至少配置一个指标")
            sets.append("config_json=?")
            vals.append(json.dumps({"api_url": url, "indicators": cleaned}, ensure_ascii=False))
        if not sets:
            return list_data_sources()[0]
        sets.append("updated_at=?")
        vals.append(now_iso())
        vals.append(code)
        conn.execute(f"UPDATE data_sources SET {', '.join(sets)} WHERE code=?", vals)
        conn.commit()
    return [x for x in list_data_sources() if x["code"] == code][0]
