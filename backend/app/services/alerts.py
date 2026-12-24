"""Lightweight anomaly alerts: low stock, MRP shortage, purchase delay, order overdue."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from .. import db
from ..util import dumps, loads, now_iso, parse_date, round_qty, today
from .analytics import inventory_analysis, is_simulated_data, parse_filters
from .mrp import compute_mrp
from . import data_env

ALERT_TYPES = ["low_stock", "mrp_shortage", "purchase_delay", "order_overdue"]
TYPE_LABELS = {
    "low_stock": "库存低位",
    "mrp_shortage": "MRP 短缺",
    "purchase_delay": "采购延迟",
    "order_overdue": "订单逾期",
}


def _build_current_alerts(conn, as_of_date, mrp_result=None) -> list[dict]:
    ts = now_iso()
    as_of_s = as_of_date.isoformat()
    alerts: list[dict] = []
    mode = data_env.get_mode(conn)
    env_prefix = f"{mode}:"

    # 1) low stock — warehouse level (latest snapshot <= as_of)
    inv = inventory_analysis(
        parse_filters({"date_from": (as_of_date - timedelta(days=29)).isoformat(), "date_to": as_of_s, "as_of": as_of_s}),
        conn=conn,
    )
    for ls in inv["low_stock"]:
        key = f"{env_prefix}low_stock:{ls['factory_code']}:{ls['warehouse_code']}:{ls['item_code']}"
        alerts.append({
            "alert_key": key, "alert_type": "low_stock", "severity": "warning",
            "title": f"库存低位：{ls['item_name']}（{ls['factory_code']} / {ls['warehouse_code']}）",
            "description": f"可用库存 {ls['available_qty']} {ls['unit']} 低于安全库存 {ls['safety_stock']}，缺口 {ls['gap']} {ls['unit']}",
            "entity": {
                "factory_code": ls["factory_code"], "warehouse_code": ls["warehouse_code"],
                "item_code": ls["item_code"], "item_name": ls["item_name"], "unit": ls["unit"],
            },
            "details": ls,
        })

    # 2) MRP shortage (net demand > 0 in future buckets)
    mrp = mrp_result or compute_mrp(conn, as_of=as_of_s, horizon_weeks=8)
    for r in mrp["rows"]:
        if not r["net_demand"] or r["net_demand"] <= 1e-9:
            continue
        key = f"{env_prefix}mrp_shortage:{r['factory_code']}:{r['material_code']}:{r['week_start']}"
        supply = None
        if r["opening_inventory"] is not None and r["arrivals"] is not None:
            supply = round_qty(r["opening_inventory"] + r["arrivals"])
        has_expedite = "EXPEDITE" in (r.get("flags") or [])
        alerts.append({
            "alert_key": key, "alert_type": "mrp_shortage",
            "severity": "critical" if has_expedite else "warning",
            "title": f"MRP 短缺：{r['material_name']}（{r['factory_code']}，{r['week_start']} 周）",
            "description": (
                f"需求日期 {r['demand_date']}，缺口 {r['net_demand']} {r['unit']}，"
                f"预计供给（期初+当期到货）{supply}，建议补货 {r['planned_receipt']} {r['unit']}"
                + (f"，建议下单日期 {r['suggested_order_date']}（需加急）" if has_expedite else "")
            ),
            "entity": {
                "factory_code": r["factory_code"], "material_code": r["material_code"],
                "material_name": r["material_name"], "week_start": r["week_start"], "unit": r["unit"],
            },
            "details": r,
        })

    # 3) purchase delay — open overdue and completed late
    if mode == data_env.MODE_EXTERNAL:
        po_rows = []
    else:
        po_flag = 1 if mode == data_env.MODE_SIMULATED else 0
        po_sql = """SELECT po.*, s.name AS supplier_name, m.name AS material_name
                    FROM purchase_orders po
                    LEFT JOIN suppliers s ON s.code=po.supplier_code
                    LEFT JOIN materials m ON m.code=po.material_code
                    WHERE po.status != 'cancelled' AND po.is_simulated=?"""
        po_rows = conn.execute(po_sql, (po_flag,)).fetchall()
    for po in po_rows:
        po = dict(po)
        ordered = po.get("standard_ordered_qty")
        received = po.get("standard_received_qty")
        if ordered is None or received is None:
            continue
        outstanding = max(float(ordered) - float(received), 0.0)
        completed = float(received) >= float(ordered) - 1e-9
        promised = parse_date(po["promised_date"])
        receipt = parse_date(po["receipt_date"])
        active = po["status"] not in ("closed", "cancelled")
        open_overdue = active and outstanding > 0 and promised is not None and promised < as_of_date
        completed_late = completed and receipt is not None and promised is not None and receipt > promised
        if not (open_overdue or completed_late):
            continue
        key = f"{env_prefix}purchase_delay:{po['po_no']}:{po['line_no']}"
        if completed_late:
            delay_days = (receipt - promised).days
            desc = f"供应商 {po.get('supplier_name') or po['supplier_code']} 于 {receipt.isoformat()} 完成合格收货，晚于承诺日期 {po['promised_date']} 共 {delay_days} 天"
            severity = "warning"
            state = "completed_late"
        else:
            delay_days = (as_of_date - promised).days
            desc = f"未完成且已超过承诺日期 {po['promised_date']} 共 {delay_days} 天，未交合格量 {round_qty(outstanding)} {po.get('base_unit') or ''}"
            severity = "critical" if delay_days > 7 else "warning"
            state = "open_overdue"
        alerts.append({
            "alert_key": key, "alert_type": "purchase_delay", "severity": severity,
            "title": f"采购延迟：{po['po_no']}/{po['line_no']}（{po.get('supplier_name') or po['supplier_code']}）",
            "description": desc,
            "entity": {
                "supplier_code": po["supplier_code"], "supplier_name": po.get("supplier_name"),
                "po_no": po["po_no"], "line_no": po["line_no"], "material_code": po["material_code"],
                "factory_code": po["factory_code"], "promised_date": po["promised_date"],
            },
            "details": {
                **po, "outstanding_qty": round_qty(outstanding), "delay_days": delay_days,
                "state": state, "as_of": as_of_s,
            },
        })

    # 4) order overdue — past required date and still not fully delivered
    if mode == data_env.MODE_EXTERNAL:
        order_rows = []
    else:
        order_flag = 1 if mode == data_env.MODE_SIMULATED else 0
        order_sql = """SELECT o.*, c.name AS customer_name, p.name AS product_name
                       FROM sales_orders o
                       LEFT JOIN customers c ON c.code=o.customer_code
                       LEFT JOIN products p ON p.code=o.product_code
                       WHERE o.is_simulated=?"""
        order_rows = conn.execute(order_sql, (order_flag,)).fetchall()
    for o in order_rows:
        o = dict(o)
        ordered = o.get("standard_ordered_qty")
        delivered = o.get("standard_delivered_qty")
        if ordered is None or delivered is None:
            continue
        remaining = max(float(ordered) - float(delivered), 0.0)
        required = parse_date(o["required_date"])
        if remaining <= 1e-9 or required is None or required >= as_of_date:
            continue
        overdue_days = (as_of_date - required).days
        key = f"{env_prefix}order_overdue:{o['order_no']}:{o['line_no']}"
        alerts.append({
            "alert_key": key, "alert_type": "order_overdue",
            "severity": "critical" if overdue_days > 7 else "warning",
            "title": f"订单逾期：{o['order_no']}/{o['line_no']}（{o.get('customer_name') or o['customer_code']}）",
            "description": f"要求交付日 {o['required_date']}，仍剩余 {round_qty(remaining)} {o.get('base_unit') or ''} 未交付，已逾期 {overdue_days} 天",
            "entity": {
                "customer_code": o["customer_code"], "customer_name": o.get("customer_name"),
                "order_no": o["order_no"], "line_no": o["line_no"],
                "product_code": o["product_code"], "product_name": o.get("product_name"),
                "required_date": o["required_date"],
            },
            "details": {**o, "remaining_qty": round_qty(remaining), "overdue_days": overdue_days, "as_of": as_of_s},
        })
    return alerts


def compute_alerts(conn, as_of: str | None = None, mrp_result: dict | None = None, persist: bool = False) -> dict:
    as_of_date = parse_date(as_of) if as_of else today()
    ts = now_iso()
    mode = data_env.get_mode(conn)
    current = _build_current_alerts(conn, as_of_date, mrp_result=mrp_result)
    current_keys = {a["alert_key"] for a in current}

    if persist:
        conn.commit()
        existing_rows = [dict(r) for r in conn.execute("SELECT * FROM alerts WHERE data_env=?", (mode,)).fetchall()]
        existing = {r["alert_key"]: r for r in existing_rows}
        for a in current:
            old = existing.get(a["alert_key"])
            if old:
                status = old["status"]
                if status == "resolved":
                    status = "open"
                conn.execute(
                    """UPDATE alerts SET alert_type=?, severity=?, status=?, title=?, description=?,
                       entity_json=?, details_json=?, last_detected_at=?, updated_at=?,
                       resolved_at=CASE WHEN ?='resolved' THEN resolved_at ELSE NULL END
                       WHERE alert_key=?""",
                    (
                        a["alert_type"], a["severity"], status, a["title"], a["description"],
                        dumps(a["entity"]), dumps(a["details"]), ts, ts, status, a["alert_key"],
                    ),
                )
            else:
                conn.execute(
                    """INSERT INTO alerts(alert_key, data_env, alert_type, severity, status, title, description,
                       entity_json, details_json, first_detected_at, last_detected_at, updated_at)
                       VALUES(?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        a["alert_key"], mode, a["alert_type"], a["severity"], a["title"], a["description"],
                        dumps(a["entity"]), dumps(a["details"]), ts, ts, ts,
                    ),
                )
        # resolve alerts whose condition no longer exists (same environment only)
        for key, old in existing.items():
            if key not in current_keys and old["status"] != "resolved":
                conn.execute(
                    "UPDATE alerts SET status='resolved', resolved_at=?, updated_at=? WHERE alert_key=?",
                    (ts, ts, key),
                )
        conn.commit()
        stored = [dict(r) for r in conn.execute(
            "SELECT * FROM alerts WHERE data_env=? ORDER BY CASE severity WHEN 'critical' THEN 0 ELSE 1 END, alert_type, id DESC",
            (mode,),
        ).fetchall()]
        out = []
        for r in stored:
            out.append({
                "id": r["id"], "alert_key": r["alert_key"], "data_env": r.get("data_env"), "alert_type": r["alert_type"],
                "severity": r["severity"], "status": r["status"], "title": r["title"],
                "description": r["description"], "entity": loads(r["entity_json"], {}),
                "details": loads(r["details_json"], {}), "first_detected_at": r["first_detected_at"],
                "last_detected_at": r["last_detected_at"], "handled_at": r.get("handled_at"),
                "resolved_at": r.get("resolved_at"), "updated_at": r["updated_at"],
            })
    else:
        out = []
        existing = {
            r["alert_key"]: dict(r)
            for r in conn.execute("SELECT alert_key, id, status FROM alerts WHERE data_env=?", (mode,)).fetchall()
        }
        for a in current:
            ex = existing.get(a["alert_key"])
            out.append({
                "id": ex["id"] if ex else None, **a,
                "status": ex["status"] if ex else "open",
                "first_detected_at": ts, "last_detected_at": ts,
            })
    counts = defaultdict(int)
    status_counts = defaultdict(int)
    for a in out:
        counts[a["alert_type"]] += 1
        status_counts[a["status"]] += 1
    return {
        "as_of": as_of_date.isoformat(),
        "generated_at": ts,
        "alerts": out,
        "total": len(out),
        "counts_by_type": {t: counts.get(t, 0) for t in ALERT_TYPES},
        "status_counts": dict(status_counts),
        "is_simulated": is_simulated_data(conn),
        "data_mode": mode,
        "data_mode_label": data_env.MODE_META[mode]["label"],
    }


def update_alert_status(alert_id: int, status: str) -> dict:
    if status not in ("open", "handled", "resolved"):
        raise ValueError("状态仅支持 open / handled / resolved")
    ts = now_iso()
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM alerts WHERE id=?", (alert_id,)).fetchone()
        if not row:
            raise ValueError("预警不存在")
        handled_at = ts if status == "handled" else row["handled_at"]
        resolved_at = ts if status == "resolved" else (None if status == "open" else row["resolved_at"])
        conn.execute(
            "UPDATE alerts SET status=?, handled_at=?, resolved_at=?, updated_at=? WHERE id=?",
            (status, handled_at, resolved_at, ts, alert_id),
        )
    return db.query_one("SELECT * FROM alerts WHERE id=?", (alert_id,)) or {}


def list_alerts(alert_type: str | None = None, status: str | None = None) -> list[dict]:
    mode = data_env.get_mode()
    if mode == data_env.MODE_EXTERNAL:
        return []
    sql = "SELECT * FROM alerts WHERE data_env=?"
    params: list = [mode]
    if alert_type:
        sql += " AND alert_type=?"
        params.append(alert_type)
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY CASE severity WHEN 'critical' THEN 0 ELSE 1 END, id DESC"
    rows = db.query_all(sql, params)
    for r in rows:
        r["entity"] = loads(r.pop("entity_json"), {})
        r["details"] = loads(r.pop("details_json"), {})
    return rows
