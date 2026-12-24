"""Unified supply-chain KPI calculations shared by dashboard, reports and alerts."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from .. import db
from ..util import (
    parse_date,
    round_qty,
    today,
    week_start,
)
from . import data_env

BUSINESS_TABLES = [
    "factories", "warehouses", "products", "materials", "suppliers", "customers",
    "sales_orders", "production_plans", "bom_lines", "inventory_snapshots", "purchase_orders",
]


def parse_filters(raw: dict | None, default_days: int = 30) -> dict:
    raw = raw or {}
    end = parse_date(raw.get("date_to")) or today()
    start = parse_date(raw.get("date_from")) or (end - timedelta(days=default_days - 1))
    if start > end:
        start, end = end, start
    as_of = parse_date(raw.get("as_of")) or end
    return {
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "as_of": as_of.isoformat(),
        "factory": (raw.get("factory") or "").strip() or None,
        "warehouse": (raw.get("warehouse") or "").strip() or None,
        "product": (raw.get("product") or "").strip() or None,
        "material": (raw.get("material") or "").strip() or None,
        "customer": (raw.get("customer") or "").strip() or None,
        "supplier": (raw.get("supplier") or "").strip() or None,
    }


def data_updated_at(conn) -> str | None:
    mode = data_env.get_mode(conn)
    if mode == data_env.MODE_EXTERNAL:
        row = conn.execute("SELECT MAX(fetched_at) AS m FROM external_points").fetchone()
        return row["m"] if row and row["m"] else None
    flag = 1 if mode == data_env.MODE_SIMULATED else 0
    vals = []
    for t in BUSINESS_TABLES:
        try:
            row = conn.execute(f"SELECT MAX(updated_at) AS m FROM {t} WHERE is_simulated=?", (flag,)).fetchone()
            if row and row["m"]:
                vals.append(row["m"])
        except Exception:
            continue
    if mode == data_env.MODE_SIMULATED:
        row = conn.execute("SELECT value FROM demo_meta WHERE key='demo_loaded_at'").fetchone()
        if row and row["value"]:
            vals.append(row["value"])
    return max(vals) if vals else None


def is_simulated_data(conn) -> bool:
    """Whether the active environment currently exposes simulated data."""
    if data_env.get_mode(conn) != data_env.MODE_SIMULATED:
        return False
    row = conn.execute("SELECT value FROM demo_meta WHERE key='simulated_data'").fetchone()
    if row and row["value"] == "1":
        return True
    for t in ("sales_orders", "production_plans", "inventory_snapshots", "purchase_orders"):
        r = conn.execute(f"SELECT 1 FROM {t} WHERE is_simulated=1 LIMIT 1").fetchone()
        if r:
            return True
    return False


def scope_meta(conn, f: dict) -> dict:
    mode = data_env.get_mode(conn)
    return {
        "period": {"from": f["date_from"], "to": f["date_to"]},
        "as_of": f["as_of"],
        "data_updated_at": data_updated_at(conn),
        "is_simulated": is_simulated_data(conn),
        "data_mode": mode,
        "data_mode_label": data_env.MODE_META[mode]["label"],
        "unit_policy": "不同计量单位无明确换算关系时按单位分组展示，不直接汇总；缺失值显示 N/A。",
    }


def filter_options() -> dict:
    with db.connect() as conn:
        def rows(sql):
            return [dict(r) for r in conn.execute(sql).fetchall()]
        return {
            "factories": rows("SELECT code, name FROM factories ORDER BY code"),
            "warehouses": rows("SELECT code, name, factory_code, shareable FROM warehouses ORDER BY code"),
            "products": rows("SELECT code, name, category, unit FROM products ORDER BY code"),
            "materials": rows("SELECT code, name, category, unit, safety_stock, lead_time_days FROM materials ORDER BY code"),
            "suppliers": rows("SELECT code, name FROM suppliers ORDER BY code"),
            "customers": rows("SELECT code, name FROM customers ORDER BY code"),
            "units": rows("SELECT code, name FROM units ORDER BY code"),
            "unit_conversions": rows("SELECT from_unit, to_unit, factor FROM unit_conversions ORDER BY from_unit, to_unit"),
        }


def agg_quantities(pairs: list[tuple[float | None, str | None]]) -> dict:
    groups: dict[str, float] = defaultdict(float)
    missing = 0
    for qty, unit in pairs:
        if qty is None or not unit:
            missing += 1
            continue
        groups[unit] += float(qty)
    out_groups = [{"unit": u, "value": round_qty(v)} for u, v in sorted(groups.items())]
    if not out_groups:
        return {
            "value": None, "unit": None, "groups": [], "missing_count": missing,
            "unavailable_reason": "无有效数量数据" if missing == 0 else f"{missing} 条记录缺少可换算数量",
        }
    if len(out_groups) == 1:
        return {
            "value": out_groups[0]["value"], "unit": out_groups[0]["unit"], "groups": out_groups,
            "missing_count": missing, "unavailable_reason": None,
        }
    return {
        "value": None, "unit": None, "groups": out_groups, "missing_count": missing,
        "unavailable_reason": "不同计量单位无换算关系，无法直接汇总",
    }


def ratio_agg(rows: list[tuple[float | None, float | None, str | None]]) -> dict:
    groups: dict[str, dict[str, float]] = defaultdict(lambda: {"num": 0.0, "den": 0.0})
    missing = 0
    zero_den = 0
    for num, den, unit in rows:
        if num is None or den is None or not unit:
            missing += 1
            continue
        if den <= 0:
            zero_den += 1
            continue
        groups[unit]["num"] += float(num)
        groups[unit]["den"] += float(den)
    out_groups = []
    for u, g in sorted(groups.items()):
        out_groups.append({
            "unit": u, "numerator": round_qty(g["num"]), "denominator": round_qty(g["den"]),
            "value": round_qty(g["num"] / g["den"]),
        })
    if not out_groups:
        return {
            "value": None, "unit": None, "groups": [], "missing_count": missing,
            "unavailable_reason": "无可计算数量或分母为 0" if missing or zero_den else "无有效数据",
        }
    if len(out_groups) == 1:
        return {
            "value": out_groups[0]["value"], "unit": out_groups[0]["unit"], "groups": out_groups,
            "missing_count": missing, "unavailable_reason": None,
        }
    return {
        "value": None, "unit": None, "groups": out_groups, "missing_count": missing,
        "unavailable_reason": "不同计量单位无换算关系，无法直接汇总比率",
    }


def _pct(count_num: int, count_den: int, reason: str = "分母为 0，不可计算") -> dict:
    if count_den <= 0:
        return {"value": None, "unavailable_reason": reason, "numerator": count_num, "denominator": count_den}
    return {"value": round(count_num / count_den, 4), "unavailable_reason": None, "numerator": count_num, "denominator": count_den}


def _bucket_key(d: date, start: date, end: date) -> str:
    span = (end - start).days
    if span <= 45:
        return d.isoformat()
    if span <= 180:
        return week_start(d).isoformat()
    return d.strftime("%Y-%m")


def _bucket_labels(start: date, end: date) -> list[str]:
    span = (end - start).days
    labels: list[str] = []
    if span <= 45:
        cur = start
        while cur <= end:
            labels.append(cur.isoformat())
            cur += timedelta(days=1)
    elif span <= 180:
        cur = week_start(start)
        while cur <= end:
            labels.append(cur.isoformat())
            cur += timedelta(days=7)
    else:
        cur = date(start.year, start.month, 1)
        while cur <= end:
            labels.append(cur.strftime("%Y-%m"))
            if cur.month == 12:
                cur = date(cur.year + 1, 1, 1)
            else:
                cur = date(cur.year, cur.month + 1, 1)
    return labels


# ---------------------------------------------------------------------------
# Orders
# ---------------------------------------------------------------------------
def _order_rows(conn, f: dict) -> list[dict]:
    sql = """SELECT o.*, c.name AS customer_name, p.name AS product_name
             FROM sales_orders o
             LEFT JOIN customers c ON c.code=o.customer_code
             LEFT JOIN products p ON p.code=o.product_code
             WHERE o.order_date >= ? AND o.order_date <= ?"""
    params: list[Any] = [f["date_from"], f["date_to"]]
    frag, env_params = data_env.env_filter("o", conn)
    sql += frag
    params += env_params
    if f.get("customer"):
        sql += " AND o.customer_code=?"
        params.append(f["customer"])
    if f.get("product"):
        sql += " AND o.product_code=?"
        params.append(f["product"])
    sql += " ORDER BY o.order_date DESC, o.order_no DESC, o.line_no ASC"
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    as_of = parse_date(f["as_of"])
    out = []
    for r in rows:
        ordered = r.get("standard_ordered_qty")
        delivered = r.get("standard_delivered_qty")
        unit = r.get("base_unit")
        valid = ordered is not None and delivered is not None and bool(unit)
        open_qty = max(float(ordered) - float(delivered), 0.0) if valid else None
        req = parse_date(r["required_date"])
        deliv = parse_date(r["delivery_date"])
        if not valid:
            status = "invalid_unit"
            overdue = completed = on_time_judgeable = on_time = False
            delay_days = None
        else:
            completed = open_qty <= 1e-9
            overdue = (not completed) and req is not None and req < as_of
            status = "completed" if completed else ("overdue" if overdue else ("partial" if delivered > 0 else "open"))
            if completed and deliv is not None:
                on_time_judgeable = True
                on_time = deliv <= req
                delay_days = (deliv - req).days if deliv > req else 0
            elif overdue:
                on_time_judgeable = True
                on_time = False
                delay_days = (as_of - req).days if req else None
            else:
                on_time_judgeable = on_time = False
                delay_days = None
        out.append({
            **r, "unit": unit, "open_qty": round_qty(open_qty), "status": status,
            "is_overdue": overdue, "is_completed": completed,
            "is_on_time_judgeable": on_time_judgeable, "is_on_time": on_time,
            "late_days": delay_days,
        })
    return out


def orders_analysis(filters: dict | None = None, conn=None) -> dict:
    f = parse_filters(filters)
    own = conn is None
    if own:
        conn = db.get_connection()
    try:
        rows = _order_rows(conn, f)
        start, end = parse_date(f["date_from"]), parse_date(f["date_to"])
        ordered_agg = agg_quantities([(r["standard_ordered_qty"], r["base_unit"]) for r in rows])
        delivered_agg = agg_quantities([(r["standard_delivered_qty"], r["base_unit"]) for r in rows])
        open_agg = agg_quantities([(r["open_qty"], r["base_unit"]) for r in rows])
        overdue_rows = [r for r in rows if r["is_overdue"]]
        overdue_agg = agg_quantities([(r["open_qty"], r["base_unit"]) for r in overdue_rows])
        fulfilled = ratio_agg([(r["standard_delivered_qty"], r["standard_ordered_qty"], r["base_unit"]) for r in rows])
        judgeable = [r for r in rows if r["is_on_time_judgeable"]]
        on_time = [r for r in judgeable if r["is_on_time"]]
        judgeable_count = len(judgeable)
        on_time_rate = _pct(len(on_time), judgeable_count, "无可判断交付行（未到期订单不计入分母）")
        not_judgeable = len([r for r in rows if r["standard_ordered_qty"] is not None and not r["is_on_time_judgeable"]])
        invalid_rows = len([r for r in rows if r["status"] == "invalid_unit"])
        missing_delivery_date = len([r for r in rows if r["is_completed"] and not r.get("delivery_date")])

        buckets: dict[str, dict] = {
            lab: {"bucket": lab, "ordered": [], "delivered": [], "fulfilled": [], "order_count": 0, "overdue_count": 0, "judgeable": 0, "on_time": 0}
            for lab in _bucket_labels(start, end)
        }
        for r in rows:
            d = parse_date(r["order_date"])
            if not d:
                continue
            lab = _bucket_key(d, start, end)
            b = buckets.setdefault(lab, {"bucket": lab, "ordered": [], "delivered": [], "fulfilled": [], "order_count": 0, "overdue_count": 0, "judgeable": 0, "on_time": 0})
            b["ordered"].append((r["standard_ordered_qty"], r["base_unit"]))
            b["delivered"].append((r["standard_delivered_qty"], r["base_unit"]))
            b["fulfilled"].append((r["standard_delivered_qty"], r["standard_ordered_qty"], r["base_unit"]))
            b["order_count"] += 1
            b["overdue_count"] += 1 if r["is_overdue"] else 0
            if r["is_on_time_judgeable"]:
                b["judgeable"] += 1
                b["on_time"] += 1 if r["is_on_time"] else 0
        trend = []
        for lab in sorted(buckets):
            b = buckets[lab]
            oa = agg_quantities(b["ordered"])
            da = agg_quantities(b["delivered"])
            fa = ratio_agg(b["fulfilled"])
            trend.append({
                "bucket": lab, "order_qty": oa["value"], "order_qty_groups": oa["groups"],
                "delivered_qty": da["value"], "delivered_qty_groups": da["groups"],
                "fulfillment_rate": fa["value"], "fulfillment_groups": fa["groups"],
                "order_lines": b["order_count"], "overdue_lines": b["overdue_count"],
                "on_time_rate": round(b["on_time"] / b["judgeable"], 4) if b["judgeable"] else None,
            })
        by_customer_map: dict[str, list] = defaultdict(list)
        for r in rows:
            by_customer_map[r["customer_code"]].append(r)
        by_customer = []
        for code, crs in by_customer_map.items():
            oa = agg_quantities([(r["standard_ordered_qty"], r["base_unit"]) for r in crs])
            da = agg_quantities([(r["standard_delivered_qty"], r["base_unit"]) for r in crs])
            fa = ratio_agg([(r["standard_delivered_qty"], r["standard_ordered_qty"], r["base_unit"]) for r in crs])
            by_customer.append({
                "customer_code": code, "customer_name": crs[0].get("customer_name"),
                "ordered": oa["value"], "ordered_groups": oa["groups"],
                "delivered": da["value"], "delivered_groups": da["groups"],
                "fulfillment_rate": fa["value"], "fulfillment_groups": fa["groups"],
                "order_lines": len(crs), "overdue_lines": len([r for r in crs if r["is_overdue"]]),
            })
        by_customer.sort(key=lambda x: x["order_lines"], reverse=True)
        status_counts = defaultdict(int)
        for r in rows:
            status_counts[r["status"]] += 1
        warnings = []
        if invalid_rows:
            warnings.append(f"{invalid_rows} 条订单行存在单位无法换算问题，未计入数量指标")
        if missing_delivery_date:
            warnings.append(f"{missing_delivery_date} 条已完成订单行缺少实际交付日期，无法判断准时性")
        return {
            "meta": scope_meta(conn, f),
            "filters": f,
            "kpis": {
                "ordered_qty": ordered_agg, "delivered_qty": delivered_agg, "open_qty": open_agg,
                "fulfillment_rate": fulfilled, "on_time_rate": on_time_rate,
                "overdue_orders": len({r["order_no"] for r in overdue_rows}),
                "overdue_lines": len(overdue_rows), "overdue_qty": overdue_agg,
                "order_lines": len(rows), "judgeable_lines": judgeable_count,
                "on_time_lines": len(on_time), "invalid_unit_lines": invalid_rows,
                "not_judgeable_lines": not_judgeable,
            },
            "trend": trend,
            "by_customer": by_customer[:15],
            "status_breakdown": dict(status_counts),
            "details": rows,
            "warnings": warnings,
        }
    finally:
        if own:
            conn.close()


def orders_details_page(filters: dict | None, page: int = 1, page_size: int = 20, sort: str = "order_date", order: str = "desc", search: str = "") -> dict:
    analysis = orders_analysis(filters)
    rows = analysis["details"]
    if search:
        q = search.lower()
        rows = [
            r for r in rows
            if q in str(r.get("order_no", "")).lower()
            or q in str(r.get("customer_name", "")).lower()
            or q in str(r.get("product_name", "")).lower()
            or q in str(r.get("product_code", "")).lower()
        ]
    allowed = {"order_no", "customer_name", "product_code", "order_date", "required_date", "delivery_date", "ordered_qty", "delivered_qty", "open_qty", "status", "late_days"}
    sort_key = sort if sort in allowed else "order_date"
    reverse = order.lower() != "asc"
    try:
        rows.sort(key=lambda r: (r.get(sort_key) is None, r.get(sort_key)), reverse=reverse)
    except TypeError:
        rows.sort(key=lambda r: str(r.get(sort_key) or ""), reverse=reverse)
    total = len(rows)
    page = max(1, page)
    page_size = min(max(1, page_size), 200)
    start = (page - 1) * page_size
    return {
        "meta": analysis["meta"], "total": total, "page": page, "page_size": page_size,
        "items": rows[start : start + page_size],
    }


# ---------------------------------------------------------------------------
# Production
# ---------------------------------------------------------------------------
def production_analysis(filters: dict | None = None, conn=None) -> dict:
    f = parse_filters(filters)
    own = conn is None
    if own:
        conn = db.get_connection()
    try:
        sql = """SELECT pp.*, fac.name AS factory_name, p.name AS product_name
                 FROM production_plans pp
                 LEFT JOIN factories fac ON fac.code=pp.factory_code
                 LEFT JOIN products p ON p.code=pp.product_code
                 WHERE pp.plan_date >= ? AND pp.plan_date <= ? AND pp.status IN ('confirmed','approved')"""
        params: list[Any] = [f["date_from"], f["date_to"]]
        frag, env_params = data_env.env_filter("pp", conn)
        sql += frag
        params += env_params
        if f.get("factory"):
            sql += " AND pp.factory_code=?"
            params.append(f["factory"])
        if f.get("product"):
            sql += " AND pp.product_code=?"
            params.append(f["product"])
        sql += " ORDER BY pp.plan_date ASC, pp.plan_no ASC"
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        mode = data_env.get_mode(conn)
        if mode == data_env.MODE_EXTERNAL:
            excluded = 0
        else:
            excluded = conn.execute(
                """SELECT COUNT(*) AS c FROM production_plans
                   WHERE plan_date >= ? AND plan_date <= ? AND status NOT IN ('confirmed','approved')
                     AND is_simulated=?""",
                (f["date_from"], f["date_to"], 1 if mode == data_env.MODE_SIMULATED else 0),
            ).fetchone()["c"]
        for r in rows:
            planned = r.get("standard_planned_qty")
            actual = r.get("standard_actual_qty")
            unit = r.get("base_unit")
            r["unit"] = unit
            r["has_actual"] = actual is not None and planned is not None and bool(unit)
            r["achievement_rate"] = round(actual / planned, 4) if r["has_actual"] and planned > 0 else None
            if actual is None:
                r["row_status"] = "missing_actual"
            elif planned is None or not unit:
                r["row_status"] = "invalid_unit"
            else:
                r["row_status"] = "ok"
        planned_agg = agg_quantities([(r["standard_planned_qty"], r["base_unit"]) for r in rows])
        actual_agg = agg_quantities([(r["standard_actual_qty"], r["base_unit"]) for r in rows if r["standard_actual_qty"] is not None])
        achievement = ratio_agg([
            (r["standard_actual_qty"], r["standard_planned_qty"], r["base_unit"])
            for r in rows if r["standard_actual_qty"] is not None and r["standard_planned_qty"] is not None
        ])
        if achievement["value"] is None and not achievement["groups"]:
            achievement["unavailable_reason"] = "缺少可配对的计划与实际数据，不可计算"
        missing_actual = len([r for r in rows if r["standard_actual_qty"] is None])
        invalid_unit = len([r for r in rows if r["standard_planned_qty"] is None or not r["base_unit"]])
        start, end = parse_date(f["date_from"]), parse_date(f["date_to"])
        buckets: dict[str, dict] = {}
        for r in rows:
            d = parse_date(r["plan_date"])
            if not d:
                continue
            lab = _bucket_key(d, start, end)
            b = buckets.setdefault(lab, {"planned": [], "actual": [], "ratio": [], "missing_actual": 0})
            b["planned"].append((r["standard_planned_qty"], r["base_unit"]))
            if r["standard_actual_qty"] is not None:
                b["actual"].append((r["standard_actual_qty"], r["base_unit"]))
            else:
                b["missing_actual"] += 1
            if r["standard_actual_qty"] is not None and r["standard_planned_qty"] is not None:
                b["ratio"].append((r["standard_actual_qty"], r["standard_planned_qty"], r["base_unit"]))
        trend = []
        for lab in sorted(buckets):
            b = buckets[lab]
            pa = agg_quantities(b["planned"])
            aa = agg_quantities(b["actual"])
            ra = ratio_agg(b["ratio"])
            trend.append({
                "bucket": lab, "planned_qty": pa["value"], "planned_groups": pa["groups"],
                "actual_qty": aa["value"], "actual_groups": aa["groups"],
                "achievement_rate": ra["value"], "achievement_groups": ra["groups"],
                "missing_actual": b["missing_actual"],
            })

        def breakdown(key_field: str, name_field: str) -> list[dict]:
            groups: dict[str, list] = defaultdict(list)
            for r in rows:
                groups[r[key_field]].append(r)
            out = []
            for code, rs in groups.items():
                pa = agg_quantities([(r["standard_planned_qty"], r["base_unit"]) for r in rs])
                aa = agg_quantities([(r["standard_actual_qty"], r["base_unit"]) for r in rs if r["standard_actual_qty"] is not None])
                ra = ratio_agg([(r["standard_actual_qty"], r["standard_planned_qty"], r["base_unit"]) for r in rs if r["standard_actual_qty"] is not None and r["standard_planned_qty"] is not None])
                out.append({
                    key_field: code, name_field: rs[0].get(name_field),
                    "planned_qty": pa["value"], "planned_groups": pa["groups"],
                    "actual_qty": aa["value"], "actual_groups": aa["groups"],
                    "achievement_rate": ra["value"], "achievement_groups": ra["groups"],
                    "missing_actual": len([r for r in rs if r["standard_actual_qty"] is None]),
                    "plan_rows": len(rs),
                })
            out.sort(key=lambda x: x["plan_rows"], reverse=True)
            return out

        warnings = []
        if missing_actual:
            warnings.append(f"{missing_actual} 条计划缺少实际合格产量，未计入达成率分母")
        if invalid_unit:
            warnings.append(f"{invalid_unit} 条计划单位无法换算，未计入数量指标")
        if excluded:
            warnings.append(f"已排除 {excluded} 条草稿/取消状态计划（仅统计 confirmed/approved）")
        return {
            "meta": scope_meta(conn, f),
            "filters": f,
            "kpis": {
                "planned_qty": planned_agg, "actual_qty": actual_agg, "achievement_rate": achievement,
                "plan_rows": len(rows), "missing_actual_rows": missing_actual,
                "invalid_unit_rows": invalid_unit, "excluded_rows": excluded,
            },
            "trend": trend, "by_factory": breakdown("factory_code", "factory_name"),
            "by_product": breakdown("product_code", "product_name"),
            "details": rows, "warnings": warnings,
        }
    finally:
        if own:
            conn.close()


def material_consumption(conn, f: dict) -> dict:
    """Gross material usage per (factory, material) from confirmed production plans in window."""
    sql = """SELECT pp.plan_no, pp.factory_code, pp.product_code, pp.plan_date,
                    pp.standard_planned_qty
             FROM production_plans pp
             WHERE pp.status IN ('confirmed','approved') AND pp.plan_date >= ? AND pp.plan_date <= ?"""
    params: list[Any] = [f["date_from"], f["date_to"]]
    frag, env_params = data_env.env_filter("pp", conn)
    sql += frag
    params += env_params
    if f.get("factory"):
        sql += " AND pp.factory_code=?"
        params.append(f["factory"])
    if f.get("product"):
        sql += " AND pp.product_code=?"
        params.append(f["product"])
    plans = conn.execute(sql, params).fetchall()
    out: dict[tuple[str, str], dict] = {}
    warnings: list[str] = []
    for p in plans:
        plan_date = p["plan_date"]
        bom_frag, bom_env = data_env.env_filter("b", conn)
        bom = conn.execute(
            """SELECT b.*, m.unit AS material_unit, m.name AS material_name
               FROM bom_lines b JOIN materials m ON m.code=b.material_code
               WHERE b.product_code=? AND b.effective_from <= ?
                 AND (b.effective_to IS NULL OR b.effective_to >= ?)"""
            + bom_frag,
            (p["product_code"], plan_date, plan_date, *bom_env),
        ).fetchall()
        if p["standard_planned_qty"] is None:
            warnings.append(f"计划 {p['plan_no']} 数量单位无法换算，未计入耗用")
            continue
        for b in bom:
            if f.get("material") and b["material_code"] != f["material"]:
                continue
            if b["standard_qty_per"] is None:
                warnings.append(f"BOM {p['product_code']}/{b['material_code']} 单位无法换算，未计入耗用")
                continue
            qty = float(p["standard_planned_qty"]) * float(b["standard_qty_per"]) * (1 + float(b["scrap_rate"] or 0))
            key = (p["factory_code"], b["material_code"])
            item = out.setdefault(key, {
                "factory_code": p["factory_code"], "material_code": b["material_code"],
                "material_name": b["material_name"], "unit": b["material_unit"],
                "consumption": 0.0, "plans": set(),
            })
            item["consumption"] += qty
            item["plans"].add(p["plan_no"])
    return {"items": out, "warnings": warnings}


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------
def _latest_snapshots(conn, as_of: date) -> list[dict]:
    mode = data_env.get_mode(conn)
    if mode == data_env.MODE_EXTERNAL:
        return []
    flag = 1 if mode == data_env.MODE_SIMULATED else 0
    rows = conn.execute(
        """SELECT s.* FROM inventory_snapshots s
           JOIN (
             SELECT warehouse_code, item_code, MAX(snapshot_date) AS max_date
             FROM inventory_snapshots WHERE snapshot_date <= ? AND is_simulated=?
             GROUP BY warehouse_code, item_code
           ) m ON s.warehouse_code=m.warehouse_code AND s.item_code=m.item_code AND s.snapshot_date=m.max_date
           WHERE s.is_simulated=?""",
        (as_of.isoformat(), flag, flag),
    ).fetchall()
    return [dict(r) for r in rows]


def inventory_analysis(filters: dict | None = None, conn=None) -> dict:
    f = parse_filters(filters)
    own = conn is None
    if own:
        conn = db.get_connection()
    try:
        as_of = parse_date(f["as_of"])
        start, end = parse_date(f["date_from"]), parse_date(f["date_to"])
        days = max((end - start).days + 1, 1)
        snaps = _latest_snapshots(conn, as_of)
        item_master: dict[str, dict] = {}
        for m in conn.execute("SELECT * FROM materials").fetchall():
            item_master[m["code"]] = {"type": "material", **dict(m)}
        for p in conn.execute("SELECT * FROM products").fetchall():
            item_master.setdefault(p["code"], {"type": "product", **dict(p)})
        wh_map = {w["code"]: dict(w) for w in conn.execute("SELECT * FROM warehouses").fetchall()}
        filtered = []
        for s in snaps:
            if f.get("factory") and s["factory_code"] != f["factory"]:
                continue
            if f.get("warehouse") and s["warehouse_code"] != f["warehouse"]:
                continue
            if f.get("material") and (s["item_type"] != "material" or s["item_code"] != f["material"]):
                continue
            if f.get("product") and (s["item_type"] != "product" or s["item_code"] != f["product"]):
                continue
            item = item_master.get(s["item_code"])
            if not item:
                continue
            s["item_name"] = item["name"]
            s["item_unit"] = item["unit"]
            s["safety_stock"] = item.get("safety_stock") if s["item_type"] == "material" else None
            s["lead_time_days"] = item.get("lead_time_days") if s["item_type"] == "material" else None
            if s["standard_on_hand_qty"] is not None and s["standard_reserved_qty"] is not None and s["standard_frozen_qty"] is not None:
                s["available_qty"] = float(s["standard_on_hand_qty"]) - float(s["standard_reserved_qty"]) - float(s["standard_frozen_qty"])
            else:
                s["available_qty"] = None
            filtered.append(s)

        low_stock = []
        low_stock_count = 0
        not_evaluated = 0
        for s in filtered:
            if s["available_qty"] is None:
                continue
            if s["item_type"] != "material" or s["safety_stock"] is None:
                if s["item_type"] == "material":
                    not_evaluated += 1
                continue
            if s["available_qty"] < float(s["safety_stock"]):
                low_stock_count += 1
                low_stock.append({
                    "factory_code": s["factory_code"], "warehouse_code": s["warehouse_code"],
                    "item_code": s["item_code"], "item_name": s["item_name"],
                    "unit": s["base_unit"] or s["item_unit"], "snapshot_date": s["snapshot_date"],
                    "on_hand_qty": round_qty(s["standard_on_hand_qty"]),
                    "available_qty": round_qty(s["available_qty"]),
                    "safety_stock": round_qty(s["safety_stock"]),
                    "gap": round_qty(float(s["safety_stock"]) - s["available_qty"]),
                    "shareable": bool((wh_map.get(s["warehouse_code"]) or {}).get("shareable", 1)),
                })
        low_stock.sort(key=lambda x: x["gap"], reverse=True)

        cons = material_consumption(conn, f)
        cons_items = cons["items"]
        warnings: list[str] = list(cons["warnings"])
        invalid_unit_rows = len([s for s in filtered if s["available_qty"] is None])
        if invalid_unit_rows:
            warnings.append(f"{invalid_unit_rows} 条库存快照单位无法换算，已排除出数量指标")

        pooled: dict[tuple[str, str], dict] = {}
        for s in filtered:
            key = (s["factory_code"], s["item_code"])
            p = pooled.setdefault(key, {
                "factory_code": s["factory_code"], "item_type": s["item_type"],
                "item_code": s["item_code"], "item_name": s["item_name"],
                "unit": s["base_unit"] or s["item_unit"], "on_hand_qty": 0.0,
                "reserved_qty": 0.0, "frozen_qty": 0.0, "available_qty": 0.0,
                "safety_stock": s["safety_stock"], "lead_time_days": s["lead_time_days"],
                "snapshot_date": s["snapshot_date"], "warehouses": [], "invalid": False,
            })
            p["warehouses"].append({
                "warehouse_code": s["warehouse_code"], "available_qty": round_qty(s["available_qty"]),
                "shareable": bool((wh_map.get(s["warehouse_code"]) or {}).get("shareable", 1)),
            })
            if s["available_qty"] is None:
                p["invalid"] = True
                continue
            p["on_hand_qty"] += float(s["standard_on_hand_qty"])
            p["reserved_qty"] += float(s["standard_reserved_qty"])
            p["frozen_qty"] += float(s["standard_frozen_qty"])
            p["available_qty"] += float(s["available_qty"])
            if s["snapshot_date"] > p["snapshot_date"]:
                p["snapshot_date"] = s["snapshot_date"]
            if s["safety_stock"] is not None:
                p["safety_stock"] = s["safety_stock"]

        avg_inv_map: dict[tuple[str, str], float] = {}
        inv_mode = data_env.get_mode(conn)
        if inv_mode == data_env.MODE_EXTERNAL:
            period_snaps = []
        else:
            inv_flag = 1 if inv_mode == data_env.MODE_SIMULATED else 0
            period_snaps = conn.execute(
                """SELECT snapshot_date, factory_code, warehouse_code, item_type, item_code,
                          standard_on_hand_qty, standard_reserved_qty, standard_frozen_qty
                   FROM inventory_snapshots WHERE snapshot_date >= ? AND snapshot_date <= ? AND is_simulated=?""",
                (start.isoformat(), end.isoformat(), inv_flag),
            ).fetchall()
        per_date: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
        for s in period_snaps:
            if f.get("factory") and s["factory_code"] != f["factory"]:
                continue
            if f.get("warehouse") and s["warehouse_code"] != f["warehouse"]:
                continue
            if f.get("material") and (s["item_type"] != "material" or s["item_code"] != f["material"]):
                continue
            if f.get("product") and (s["item_type"] != "product" or s["item_code"] != f["product"]):
                continue
            if s["standard_on_hand_qty"] is None or s["standard_reserved_qty"] is None or s["standard_frozen_qty"] is None:
                continue
            avail = float(s["standard_on_hand_qty"]) - float(s["standard_reserved_qty"]) - float(s["standard_frozen_qty"])
            k = (s["factory_code"], s["item_code"])
            per_date[k][s["snapshot_date"]] = per_date[k].get(s["snapshot_date"], 0.0) + avail
        for k, bydate in per_date.items():
            avg_inv_map[k] = sum(bydate.values()) / len(bydate)

        item_rows = []
        for (fcode, icode), p in sorted(pooled.items()):
            avg_daily = None
            coverage_days = None
            coverage_reason = None
            if p["item_type"] == "material":
                c = cons_items.get((fcode, icode))
                if c and c["consumption"] > 0:
                    avg_daily = c["consumption"] / days
                    if not p["invalid"] and p["available_qty"] is not None:
                        coverage_days = round(p["available_qty"] / avg_daily, 2)
                else:
                    coverage_reason = "选定窗口内无生产计划耗用数据"
            else:
                coverage_reason = "产品无 BOM 耗用口径"
            avg_inv = avg_inv_map.get((fcode, icode))
            turnover = None
            turnover_reason = None
            if p["item_type"] == "material":
                c = cons_items.get((fcode, icode))
                if not c or c["consumption"] <= 0:
                    turnover_reason = "统计期无耗用数据"
                elif avg_inv is None:
                    turnover_reason = "统计期无库存快照"
                elif avg_inv <= 0:
                    turnover_reason = "平均库存为 0，不可计算"
                else:
                    turnover = round(c["consumption"] / avg_inv, 4)
            else:
                turnover_reason = "产品无耗用口径"
            item_rows.append({
                "factory_code": fcode, "item_type": p["item_type"], "item_code": icode,
                "item_name": p["item_name"], "unit": p["unit"], "snapshot_date": p["snapshot_date"],
                "on_hand_qty": round_qty(p["on_hand_qty"]) if not p["invalid"] else None,
                "reserved_qty": round_qty(p["reserved_qty"]) if not p["invalid"] else None,
                "frozen_qty": round_qty(p["frozen_qty"]) if not p["invalid"] else None,
                "available_qty": round_qty(p["available_qty"]) if not p["invalid"] else None,
                "safety_stock": round_qty(p["safety_stock"]), "lead_time_days": p["lead_time_days"],
                "below_safety": (p["safety_stock"] is not None and not p["invalid"] and p["available_qty"] < float(p["safety_stock"])) if p["item_type"] == "material" else None,
                "consumption_in_window": round_qty(cons_items.get((fcode, icode), {}).get("consumption")) if p["item_type"] == "material" else None,
                "avg_daily_consumption": round_qty(avg_daily),
                "coverage_days": coverage_days, "coverage_reason": coverage_reason,
                "avg_inventory": round_qty(avg_inv),
                "turnover": turnover, "turnover_reason": turnover_reason,
                "warehouses": p["warehouses"], "invalid_unit": p["invalid"],
            })

        on_hand_agg = agg_quantities([(s["standard_on_hand_qty"], s["base_unit"]) for s in filtered])
        avail_agg = agg_quantities([(s["available_qty"], s["base_unit"]) for s in filtered])
        reserved_agg = agg_quantities([(s["standard_reserved_qty"], s["base_unit"]) for s in filtered])
        frozen_agg = agg_quantities([(s["standard_frozen_qty"], s["base_unit"]) for s in filtered])
        cov_values = [r["coverage_days"] for r in item_rows if r["coverage_days"] is not None]
        avg_coverage = round(sum(cov_values) / len(cov_values), 2) if cov_values else None
        turn_groups = defaultdict(lambda: {"cons": 0.0, "avg": 0.0, "items": 0})
        for r in item_rows:
            if r["item_type"] != "material":
                continue
            c = cons_items.get((r["factory_code"], r["item_code"]))
            avg = avg_inv_map.get((r["factory_code"], r["item_code"]))
            if c and c["consumption"] > 0 and avg is not None and avg > 0:
                g = turn_groups[r["unit"]]
                g["cons"] += c["consumption"]
                g["avg"] += avg
                g["items"] += 1
        turnover_groups = [
            {"unit": u, "value": round(g["cons"] / g["avg"], 4), "consumption": round_qty(g["cons"]), "avg_inventory": round_qty(g["avg"]), "items": g["items"]}
            for u, g in sorted(turn_groups.items())
        ]
        if not turnover_groups:
            turnover_top = {"value": None, "unit": None, "groups": [], "unavailable_reason": "统计期无可用耗用与库存数据"}
        elif len(turnover_groups) == 1:
            turnover_top = {"value": turnover_groups[0]["value"], "unit": turnover_groups[0]["unit"], "groups": turnover_groups, "unavailable_reason": None}
        else:
            turnover_top = {"value": None, "unit": None, "groups": turnover_groups, "unavailable_reason": "不同计量单位分组展示库存周转"}
        snapshot_dates = sorted({s["snapshot_date"] for s in filtered})
        return {
            "meta": scope_meta(conn, f), "filters": f,
            "kpis": {
                "on_hand_qty": on_hand_agg, "available_qty": avail_agg,
                "reserved_qty": reserved_agg, "frozen_qty": frozen_agg,
                "low_stock_count": low_stock_count, "not_evaluated_low_stock": not_evaluated,
                "item_count": len(item_rows), "avg_coverage_days": avg_coverage,
                "avg_coverage_days_reason": None if avg_coverage is not None else "无可用耗用数据或库存数据，无法计算覆盖天数",
                "turnover": turnover_top,
                "snapshot_date": snapshot_dates[-1] if snapshot_dates else None,
                "invalid_unit_rows": invalid_unit_rows, "days_in_window": days,
            },
            "low_stock": low_stock, "items": item_rows, "warnings": warnings,
        }
    finally:
        if own:
            conn.close()


# ---------------------------------------------------------------------------
# Purchase & supplier performance
# ---------------------------------------------------------------------------
def _purchase_rows(conn, f: dict) -> tuple[list[dict], int]:
    sql = """SELECT po.*, s.name AS supplier_name, m.name AS material_name, m.unit AS material_unit,
                    fac.name AS factory_name
             FROM purchase_orders po
             LEFT JOIN suppliers s ON s.code=po.supplier_code
             LEFT JOIN materials m ON m.code=po.material_code
             LEFT JOIN factories fac ON fac.code=po.factory_code
             WHERE po.order_date >= ? AND po.order_date <= ?"""
    params: list[Any] = [f["date_from"], f["date_to"]]
    frag, env_params = data_env.env_filter("po", conn)
    sql += frag
    params += env_params
    if f.get("factory"):
        sql += " AND po.factory_code=?"
        params.append(f["factory"])
    if f.get("material"):
        sql += " AND po.material_code=?"
        params.append(f["material"])
    if f.get("supplier"):
        sql += " AND po.supplier_code=?"
        params.append(f["supplier"])
    sql += " ORDER BY po.order_date DESC, po.po_no DESC, po.line_no ASC"
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    as_of = parse_date(f["as_of"])
    cancelled = 0
    out = []
    for r in rows:
        if r["status"] == "cancelled":
            cancelled += 1
            continue
        ordered = r.get("standard_ordered_qty")
        received = r.get("standard_received_qty")
        rejected = r.get("standard_rejected_qty")
        unit = r.get("base_unit")
        valid = ordered is not None and received is not None and bool(unit)
        if valid:
            outstanding = max(float(ordered) - float(received), 0.0)
            completed = float(received) >= float(ordered) - 1e-9
        else:
            outstanding = None
            completed = False
        promised = parse_date(r["promised_date"])
        receipt = parse_date(r["receipt_date"])
        closed = r["status"] in ("closed", "cancelled")
        active = not closed
        in_transit_qty = outstanding if (valid and active and outstanding > 0) else 0.0 if valid else None
        if valid:
            if completed:
                completion_state = "completed"
            elif active:
                completion_state = "open"
            else:
                completion_state = "closed_short"
        else:
            completion_state = "invalid_unit"
        open_overdue = bool(valid and active and outstanding > 0 and promised < as_of)
        overdue_days = (as_of - promised).days if open_overdue and promised else None
        delay_days = None
        late_completed = False
        if completed and receipt is not None:
            delay_days = (receipt - promised).days
            late_completed = delay_days > 0
        judgeable = bool(completed and receipt is not None and promised is not None and valid)
        on_time = bool(judgeable and receipt <= promised)
        rejected_ok = rejected if rejected is not None else None
        out.append({
            **r, "unit": unit, "outstanding_qty": round_qty(outstanding),
            "in_transit_qty": round_qty(in_transit_qty),
            "valid_qty": valid, "is_completed": completed, "is_active": active,
            "completion_state": completion_state, "is_open_overdue": open_overdue,
            "open_overdue_days": overdue_days, "delay_days": delay_days,
            "is_late_completed": late_completed, "is_judgeable": judgeable,
            "is_on_time": on_time, "rejected_qty_std": rejected_ok,
            "has_rejection": bool(rejected_ok and rejected_ok > 0),
        })
    return out, cancelled


def purchase_analysis(filters: dict | None = None, conn=None) -> dict:
    f = parse_filters(filters)
    own = conn is None
    if own:
        conn = db.get_connection()
    try:
        rows, cancelled = _purchase_rows(conn, f)
        ordered = agg_quantities([(r["standard_ordered_qty"], r["base_unit"]) for r in rows])
        received = agg_quantities([(r["standard_received_qty"], r["base_unit"]) for r in rows])
        outstanding = agg_quantities([(r["outstanding_qty"], r["base_unit"]) for r in rows])
        rejected = agg_quantities([(r["standard_rejected_qty"], r["base_unit"]) for r in rows])
        received_rate = ratio_agg([(r["standard_received_qty"], r["standard_ordered_qty"], r["base_unit"]) for r in rows])
        completed = [r for r in rows if r["is_completed"]]
        judgeable = [r for r in completed if r["is_judgeable"]]
        on_time = [r for r in judgeable if r["is_on_time"]]
        late_completed = [r for r in judgeable if r["is_late_completed"]]
        open_overdue = [r for r in rows if r["is_open_overdue"]]
        delayed = [r for r in judgeable if r["delay_days"] is not None]
        avg_delay = round(sum(r["delay_days"] for r in delayed) / len(delayed), 2) if delayed else None
        missing_receipt = len([r for r in completed if r.get("receipt_date") is None])
        invalid = len([r for r in rows if r["completion_state"] == "invalid_unit"])
        on_time_rate = _pct(len(on_time), len(judgeable), "无可判断完成收货的采购行")
        start, end = parse_date(f["date_from"]), parse_date(f["date_to"])
        # trend by order_date bucket: line counts + amounts (unit-safe)
        buckets: dict[str, dict] = {}
        for r in rows:
            d = parse_date(r["order_date"])
            if not d:
                continue
            lab = _bucket_key(d, start, end)
            b = buckets.setdefault(lab, {"ordered": [], "received": [], "lines": 0, "open_overdue": 0, "late": 0})
            b["ordered"].append((r["standard_ordered_qty"], r["base_unit"]))
            b["received"].append((r["standard_received_qty"], r["base_unit"]))
            b["lines"] += 1
            b["open_overdue"] += 1 if r["is_open_overdue"] else 0
            b["late"] += 1 if r["is_late_completed"] else 0
        trend = []
        for lab in sorted(buckets):
            b = buckets[lab]
            oa = agg_quantities(b["ordered"])
            ra = agg_quantities(b["received"])
            trend.append({
                "bucket": lab, "ordered_qty": oa["value"], "ordered_groups": oa["groups"],
                "received_qty": ra["value"], "received_groups": ra["groups"],
                "line_count": b["lines"], "open_overdue_lines": b["open_overdue"],
                "late_completed_lines": b["late"],
            })

        # supplier performance
        sup_groups: dict[str, list] = defaultdict(list)
        for r in rows:
            sup_groups[r["supplier_code"]].append(r)
        suppliers = []
        for code, rs in sup_groups.items():
            comp = [r for r in rs if r["is_completed"]]
            judge = [r for r in comp if r["is_judgeable"]]
            ont = [r for r in judge if r["is_on_time"]]
            delays = [r["delay_days"] for r in judge if r["delay_days"] is not None]
            q = ratio_agg([(r["standard_received_qty"], (float(r["standard_received_qty"] or 0) + float(r["standard_rejected_qty"] or 0)) if r["valid_qty"] else None, r["base_unit"]) for r in rs])
            total_lines = len(rs)
            no_rejection_lines = len([r for r in rs if not r["has_rejection"]])
            suppliers.append({
                "supplier_code": code, "supplier_name": rs[0].get("supplier_name"),
                "po_lines": total_lines, "completed_lines": len(comp),
                "judgeable_lines": len(judge),
                "on_time_lines": len(ont),
                "on_time_rate": round(len(ont) / len(judge), 4) if judge else None,
                "on_time_rate_reason": None if judge else "无已完成且可判断的采购行",
                "avg_delay_days": round(sum(delays) / len(delays), 2) if delays else None,
                "late_lines": len([r for r in judge if r["is_late_completed"]]),
                "open_overdue_lines": len([r for r in rs if r["is_open_overdue"]]),
                "ordered_qty": agg_quantities([(r["standard_ordered_qty"], r["base_unit"]) for r in rs]),
                "received_qty": agg_quantities([(r["standard_received_qty"], r["base_unit"]) for r in rs]),
                "rejected_qty": agg_quantities([(r["standard_rejected_qty"], r["base_unit"]) for r in rs]),
                "qualified_rate": q,
                "qualified_line_rate": round(no_rejection_lines / total_lines, 4) if total_lines else None,
            })
        suppliers.sort(key=lambda x: (-(x["po_lines"]), x["supplier_code"]))

        # material outstanding breakdown
        mat_groups: dict[str, list] = defaultdict(list)
        for r in rows:
            mat_groups[r["material_code"]].append(r)
        by_material = []
        for code, rs in mat_groups.items():
            outq = agg_quantities([(r["outstanding_qty"], r["base_unit"]) for r in rs])
            by_material.append({
                "material_code": code, "material_name": rs[0].get("material_name"),
                "unit": rs[0].get("base_unit") or rs[0].get("material_unit"),
                "outstanding_qty": outq["value"], "outstanding_groups": outq["groups"],
                "po_lines": len(rs), "open_overdue_lines": len([r for r in rs if r["is_open_overdue"]]),
            })
        by_material.sort(key=lambda x: x["po_lines"], reverse=True)

        warnings = []
        if invalid:
            warnings.append(f"{invalid} 条采购行单位无法换算，未计入数量指标")
        if missing_receipt:
            warnings.append(f"{missing_receipt} 条已完成采购行缺少收货日期，无法判断准时性")
        if cancelled:
            warnings.append(f"已排除 {cancelled} 条已取消采购行")
        return {
            "meta": scope_meta(conn, f), "filters": f,
            "kpis": {
                "ordered_qty": ordered, "received_qty": received, "outstanding_qty": outstanding,
                "rejected_qty": rejected, "received_rate": received_rate,
                "on_time_rate": on_time_rate,
                "avg_delay_days": avg_delay,
                "avg_delay_days_reason": None if avg_delay is not None else "无已完成且可判断的采购行",
                "po_lines": len(rows), "completed_lines": len(completed),
                "judgeable_lines": len(judgeable), "on_time_lines": len(on_time),
                "late_completed_lines": len(late_completed), "open_overdue_lines": len(open_overdue),
                "open_and_not_due_lines": len([r for r in rows if r["completion_state"] == "open" and not r["is_open_overdue"]]),
                "invalid_unit_lines": invalid, "cancelled_lines": cancelled,
                "total_received_qty": received,
            },
            "trend": trend, "suppliers": suppliers, "by_material": by_material,
            "details": rows, "warnings": warnings,
        }
    finally:
        if own:
            conn.close()


def supplier_analysis(filters: dict | None = None, conn=None) -> dict:
    f = parse_filters(filters)
    p = purchase_analysis(f, conn=conn)
    return {
        "meta": p["meta"], "filters": p["filters"],
        "kpis": {
            "supplier_count": len(p["suppliers"]),
            "on_time_rate": p["kpis"]["on_time_rate"],
            "avg_delay_days": p["kpis"]["avg_delay_days"],
            "open_overdue_lines": p["kpis"]["open_overdue_lines"],
            "late_completed_lines": p["kpis"]["late_completed_lines"],
        },
        "suppliers": p["suppliers"], "warnings": p["warnings"],
    }


# ---------------------------------------------------------------------------
# Overview (dashboard)
# ---------------------------------------------------------------------------
def overview(filters: dict | None = None) -> dict:
    from .mrp import compute_mrp
    from .alerts import compute_alerts

    f = parse_filters(filters)
    with db.connect() as conn:
        orders = orders_analysis(f, conn=conn)
        production = production_analysis(f, conn=conn)
        inventory = inventory_analysis(f, conn=conn)
        purchase = purchase_analysis(f, conn=conn)
        mrp = compute_mrp(conn, as_of=f["as_of"], horizon_weeks=int((filters or {}).get("horizon_weeks") or 8), factory=f.get("factory"), material=f.get("material"))
        alerts = compute_alerts(conn, as_of=f["as_of"], mrp_result=mrp, persist=False)
        alert_type_counts = defaultdict(int)
        for a in alerts["alerts"]:
            alert_type_counts[a["alert_type"]] += 1
        return {
            "meta": scope_meta(conn, f),
            "filters": f,
            "orders": {
                "kpis": orders["kpis"], "trend": orders["trend"],
                "status_breakdown": orders["status_breakdown"], "warnings": orders["warnings"],
            },
            "production": {
                "kpis": production["kpis"], "trend": production["trend"],
                "by_factory": production["by_factory"], "warnings": production["warnings"],
            },
            "inventory": {
                "kpis": inventory["kpis"], "low_stock": inventory["low_stock"][:10],
                "warnings": inventory["warnings"],
            },
            "purchase": {
                "kpis": purchase["kpis"], "suppliers": purchase["suppliers"][:8],
                "trend": purchase["trend"], "warnings": purchase["warnings"],
            },
            "mrp": {
                "summary": mrp["summary"], "issues": mrp["issues"][:10],
                "shortages": [r for r in mrp["rows"] if r["net_demand"] and r["net_demand"] > 0][:10],
                "as_of": mrp["as_of"], "horizon_weeks": mrp["horizon_weeks"],
            },
            "alerts": {
                "total": len(alerts["alerts"]),
                "by_type": dict(alert_type_counts),
                "items": alerts["alerts"][:12],
            },
        }
