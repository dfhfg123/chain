"""Single-level, weekly rolling MRP calculation (V1) with full traceability."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from ..util import (
    dumps,
    loads,
    now_iso,
    parse_date,
    round_qty,
    today,
    week_start,
)
from .analytics import agg_quantities, data_updated_at, is_simulated_data
from . import data_env


def compute_mrp(conn, as_of: str | date | None = None, horizon_weeks: int = 8, factory: str | None = None, material: str | None = None) -> dict:
    as_of_date = parse_date(as_of) if as_of else today()
    if as_of_date is None:
        as_of_date = today()
    horizon_weeks = max(1, min(int(horizon_weeks or 8), 52))
    start = week_start(as_of_date)
    buckets = [start + timedelta(days=7 * i) for i in range(horizon_weeks)]
    end = buckets[-1] + timedelta(days=6)
    as_of_s = as_of_date.isoformat()

    mode = data_env.get_mode(conn)
    if mode == data_env.MODE_EXTERNAL:
        factories = {}
        materials = {}
        products = {}
    else:
        factories = {r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM factories").fetchall()}
        materials = {r["code"]: dict(r) for r in conn.execute("SELECT * FROM materials").fetchall()}
        products = {r["code"]: dict(r) for r in conn.execute("SELECT * FROM products").fetchall()}

    issues: list[dict] = []

    def add_issue(itype: str, message: str, **kw):
        issues.append({"type": itype, "severity": kw.pop("severity", "warning"), "message": message, **kw})

    # --- Production plans -> gross demand via effective BOM ---
    demand: dict[tuple[str, str], dict[int, float]] = defaultdict(lambda: defaultdict(float))
    demand_sources: dict[tuple[str, str, int], list[dict]] = defaultdict(list)
    involved_keys: set[tuple[str, str]] = set()
    incompatible_keys: set[tuple[str, str]] = set()
    plan_sql = """SELECT pp.*, p.name AS product_name FROM production_plans pp
                  LEFT JOIN products p ON p.code=pp.product_code
                  WHERE pp.status IN ('confirmed','approved') AND pp.plan_date >= ? AND pp.plan_date <= ?"""
    plan_params: list[Any] = [start.isoformat(), end.isoformat()]
    plan_frag, plan_env = data_env.env_filter("pp", conn)
    plan_sql += plan_frag
    plan_params += plan_env
    if factory:
        plan_sql += " AND pp.factory_code=?"
        plan_params.append(factory)
    plans = conn.execute(plan_sql, plan_params).fetchall()
    for p in plans:
        p = dict(p)
        plan_date = parse_date(p["plan_date"])
        if not plan_date:
            continue
        bucket_idx = (plan_date - start).days // 7
        if bucket_idx < 0 or bucket_idx >= horizon_weeks:
            continue
        if p["standard_planned_qty"] is None or not p["base_unit"]:
            add_issue(
                "UNIT_INCOMPATIBLE", f"生产计划 {p['plan_no']}（{p['product_code']}）数量单位无法换算，未纳入 MRP",
                factory_code=p["factory_code"], product_code=p["product_code"], plan_no=p["plan_no"], plan_date=p["plan_date"],
            )
            continue
        bom_frag, bom_env = data_env.env_filter("b", conn)
        bom = conn.execute(
            """SELECT b.*, m.name AS material_name
               FROM bom_lines b JOIN materials m ON m.code=b.material_code
               WHERE b.product_code=? AND b.effective_from <= ?
                 AND (b.effective_to IS NULL OR b.effective_to >= ?)"""
            + bom_frag
            + " ORDER BY b.material_code",
            (p["product_code"], p["plan_date"], p["plan_date"], *bom_env),
        ).fetchall()
        bom = [dict(b) for b in bom]
        if not bom:
            add_issue(
                "BOM_MISSING", f"产品 {p['product_code']}（{p.get('product_name') or ''}）在计划日期 {p['plan_date']} 无有效 BOM，无法计算物料需求",
                factory_code=p["factory_code"], product_code=p["product_code"], plan_no=p["plan_no"], plan_date=p["plan_date"],
            )
            continue
        for b in bom:
            if material and b["material_code"] != material:
                continue
            key = (p["factory_code"], b["material_code"])
            involved_keys.add(key)
            if b["standard_qty_per"] is None:
                incompatible_keys.add(key)
                add_issue(
                    "UNIT_INCOMPATIBLE", f"BOM {p['product_code']}/{b['material_code']} 用量单位 {b.get('unit')} 无法换算为物料单位 {b.get('base_unit')}",
                    factory_code=p["factory_code"], product_code=p["product_code"], material_code=b["material_code"], plan_no=p["plan_no"],
                )
                continue
            gross = float(p["standard_planned_qty"]) * float(b["standard_qty_per"]) * (1 + float(b["scrap_rate"] or 0))
            demand[key][bucket_idx] += gross
            demand_sources[(key[0], key[1], bucket_idx)].append({
                "plan_no": p["plan_no"], "plan_date": p["plan_date"], "factory_code": p["factory_code"],
                "product_code": p["product_code"], "product_name": p.get("product_name"),
                "planned_qty": round_qty(p["standard_planned_qty"]),
                "bom_qty_per": b["qty_per"], "bom_unit": b.get("unit"), "bom_qty_per_base": round_qty(b["standard_qty_per"]),
                "scrap_rate": b["scrap_rate"], "effective_from": b["effective_from"], "effective_to": b["effective_to"],
                "contribution": round_qty(gross),
            })

    rows: list[dict] = []
    trace: dict[str, dict] = {}
    summary_by_material: dict[str, dict] = {}

    for key in sorted(involved_keys):
        fcode, mcode = key
        mat = materials.get(mcode)
        if not mat:
            continue
        unit = mat["unit"]
        safety_stock = mat.get("safety_stock")
        lead_time = mat.get("lead_time_days")
        safety_missing = safety_stock is None
        lead_missing = lead_time is None
        trace_key = f"{fcode}|{mcode}"
        material_issues: list[str] = []

        # initial inventory: latest snapshot per warehouse <= as_of, only shareable warehouses of this factory
        if mode == data_env.MODE_EXTERNAL:
            inv_rows = []
        else:
            inv_flag = 1 if mode == data_env.MODE_SIMULATED else 0
            inv_rows = conn.execute(
                """SELECT s.*, w.name AS warehouse_name, w.shareable
                   FROM inventory_snapshots s
                   JOIN warehouses w ON w.code=s.warehouse_code
                   JOIN (
                     SELECT warehouse_code, item_code, MAX(snapshot_date) AS md
                     FROM inventory_snapshots WHERE snapshot_date <= ? AND is_simulated=?
                     GROUP BY warehouse_code, item_code
                   ) latest ON s.warehouse_code=latest.warehouse_code AND s.item_code=latest.item_code AND s.snapshot_date=latest.md
                   WHERE s.factory_code=? AND s.item_code=? AND s.item_type='material' AND s.is_simulated=?""",
                (as_of_s, inv_flag, fcode, mcode, inv_flag),
            ).fetchall()
        inv_rows = [dict(r) for r in inv_rows]
        excluded_inventory = []
        initial_available = 0.0
        inv_invalid = False
        inv_sources = []
        for s in inv_rows:
            line = {
                "warehouse_code": s["warehouse_code"], "warehouse_name": s.get("warehouse_name"),
                "snapshot_date": s["snapshot_date"], "shareable": bool(s["shareable"]),
                "on_hand_qty": round_qty(s["standard_on_hand_qty"]),
                "reserved_qty": round_qty(s["standard_reserved_qty"]),
                "frozen_qty": round_qty(s["standard_frozen_qty"]),
            }
            if not s["shareable"]:
                line["available_qty"] = None
                line["excluded_reason"] = "非共享仓库库存不并入工厂 MRP 共享池"
                excluded_inventory.append(line)
                continue
            if s["standard_on_hand_qty"] is None or s["standard_reserved_qty"] is None or s["standard_frozen_qty"] is None:
                inv_invalid = True
                line["available_qty"] = None
                line["excluded_reason"] = "单位无法换算"
                inv_sources.append(line)
                continue
            avail = float(s["standard_on_hand_qty"]) - float(s["standard_reserved_qty"]) - float(s["standard_frozen_qty"])
            initial_available += avail
            line["available_qty"] = round_qty(avail)
            inv_sources.append(line)
        no_inventory_snapshot = not inv_rows
        if inv_invalid:
            incompatible_keys.add(key)
            add_issue(
                "UNIT_INCOMPATIBLE", f"工厂 {fcode} 物料 {mcode} 的库存快照单位无法换算，不能计算 MRP",
                factory_code=fcode, material_code=mcode,
            )

        # purchase in-transit: active open/confirmed purchase lines, remaining qualified qty
        if mode == data_env.MODE_EXTERNAL:
            po_rows = []
        else:
            po_flag = 1 if mode == data_env.MODE_SIMULATED else 0
            po_rows = conn.execute(
                """SELECT po.*, s.name AS supplier_name FROM purchase_orders po
                   LEFT JOIN suppliers s ON s.code=po.supplier_code
                   WHERE po.factory_code=? AND po.material_code=? AND po.status IN ('open','confirmed')
                     AND po.is_simulated=?""",
                (fcode, mcode, po_flag),
            ).fetchall()
        arrivals: dict[int, float] = defaultdict(float)
        po_sources = []
        for po in po_rows:
            po = dict(po)
            if po["standard_ordered_qty"] is None or po["standard_received_qty"] is None:
                incompatible_keys.add(key)
                add_issue(
                    "UNIT_INCOMPATIBLE", f"采购行 {po['po_no']}/{po['line_no']} 单位无法换算，不能纳入 MRP 在途",
                    factory_code=fcode, material_code=mcode, po_no=po["po_no"], line_no=po["line_no"],
                )
                continue
            remaining = max(float(po["standard_ordered_qty"]) - float(po["standard_received_qty"]), 0.0)
            if remaining <= 0:
                continue
            promised = parse_date(po["promised_date"])
            if not promised:
                add_issue("MISSING_DATE", f"采购行 {po['po_no']}/{po['line_no']} 缺少承诺到货日，未纳入在途", factory_code=fcode, material_code=mcode)
                continue
            arrival_week = week_start(promised)
            if arrival_week < start:
                idx = 0
            else:
                idx = (arrival_week - start).days // 7
            if idx >= horizon_weeks:
                po_sources.append({
                    "po_no": po["po_no"], "line_no": po["line_no"], "supplier_code": po["supplier_code"],
                    "promised_date": po["promised_date"], "remaining_qty": round_qty(remaining),
                    "included": False, "reason": "预计到货超出现有计划时间范围",
                })
                continue
            arrivals[idx] += remaining
            po_sources.append({
                "po_no": po["po_no"], "line_no": po["line_no"], "supplier_code": po["supplier_code"],
                "supplier_name": po.get("supplier_name"), "promised_date": po["promised_date"],
                "remaining_qty": round_qty(remaining), "arrival_bucket": idx, "included": True,
                "note": "早于当前周的逾期在途计入首个时间桶，不提前抵扣更早需求" if promised < start else None,
            })

        trace[trace_key] = {
            "factory_code": fcode, "factory_name": factories.get(fcode), "material_code": mcode,
            "material_name": mat["name"], "unit": unit,
            "safety_stock": safety_stock, "lead_time_days": lead_time,
            "initial_available_inventory": round_qty(initial_available) if not inv_invalid else None,
            "inventory_sources": inv_sources, "excluded_non_shareable_inventory": excluded_inventory,
            "purchase_sources": po_sources, "as_of": as_of_s,
        }

        if key in incompatible_keys:
            for idx, bstart in enumerate(buckets):
                rows.append({
                    "factory_code": fcode, "factory_name": factories.get(fcode),
                    "material_code": mcode, "material_name": mat["name"], "unit": unit,
                    "bucket_index": idx, "week_start": bstart.isoformat(),
                    "week_end": (bstart + timedelta(days=6)).isoformat(),
                    "demand_date": bstart.isoformat(),
                    "gross_demand": None, "opening_inventory": None, "arrivals": None,
                    "safety_stock": safety_stock, "net_demand": None, "planned_receipt": None,
                    "ending_inventory": None, "suggested_order_date": None,
                    "suggested_order_status": "cannot_compute",
                    "status": "UNIT_INCOMPATIBLE", "flags": ["UNIT_INCOMPATIBLE"],
                    "demand_sources": demand_sources.get((fcode, mcode, idx), []),
                    "supply_sources": [], "notes": ["存在单位无法换算的相关数据，未强行计算"],
                })
            continue

        opening = initial_available
        suggested_lead_ok = lead_time is not None
        material_shortage_total = 0.0
        material_first_shortage = None
        material_planned_total = 0.0
        for idx, bstart in enumerate(buckets):
            gross = demand[key].get(idx, 0.0)
            arr = arrivals.get(idx, 0.0)
            ss = float(safety_stock) if safety_stock is not None else 0.0
            net = max(0.0, gross + ss - opening - arr)
            planned = net
            ending = opening + arr + planned - gross
            flags: list[str] = []
            if net > 1e-9:
                flags.append("SHORTAGE")
            if safety_missing:
                flags.append("SAFETY_STOCK_MISSING")
            if lead_missing:
                flags.append("LEAD_TIME_MISSING")
            if no_inventory_snapshot:
                flags.append("NO_INVENTORY_SNAPSHOT")
            suggested_s = None
            suggested_status = "lead_time_missing"
            if suggested_lead_ok:
                suggested_date = bstart - timedelta(days=float(lead_time))
                suggested_s = suggested_date.isoformat()
                if suggested_date < as_of_date:
                    suggested_status = "expedite"
                    flags.append("EXPEDITE")
                else:
                    suggested_status = "normal"
            status = "SHORTAGE" if net > 1e-9 else "OK"
            if gross <= 0 and arr <= 0 and net <= 0:
                status = "OK"
            row_supply = []
            for po in po_sources:
                if po.get("included") and po.get("arrival_bucket") == idx:
                    row_supply.append(po)
            rows.append({
                "factory_code": fcode, "factory_name": factories.get(fcode),
                "material_code": mcode, "material_name": mat["name"], "unit": unit,
                "bucket_index": idx, "week_start": bstart.isoformat(),
                "week_end": (bstart + timedelta(days=6)).isoformat(),
                "demand_date": bstart.isoformat(),
                "gross_demand": round_qty(gross),
                "opening_inventory": round_qty(opening),
                "arrivals": round_qty(arr),
                "safety_stock": round_qty(safety_stock),
                "safety_stock_target_used": round_qty(ss),
                "net_demand": round_qty(net),
                "planned_receipt": round_qty(planned),
                "ending_inventory": round_qty(ending),
                "suggested_order_date": suggested_s,
                "suggested_order_status": suggested_status,
                "status": status, "flags": flags,
                "demand_sources": demand_sources.get((fcode, mcode, idx), []),
                "supply_sources": row_supply,
                "notes": [
                    "安全库存参数缺失，按 0 测算并标记" if safety_missing else None,
                    "采购提前期缺失，不生成建议下单日期" if lead_missing else None,
                    "无可用库存快照，期初按 0 测算并标记" if no_inventory_snapshot else None,
                    "建议下单日期早于当前日期，需要加急或已错过下单窗口" if suggested_status == "expedite" else None,
                ],
            })
            if net > 1e-9:
                material_shortage_total += net
                material_planned_total += planned
                if material_first_shortage is None:
                    material_first_shortage = bstart.isoformat()
            opening = ending
        summary_by_material[trace_key] = {
            "factory_code": fcode, "factory_name": factories.get(fcode),
            "material_code": mcode, "material_name": mat["name"], "unit": unit,
            "total_planned_receipt": round_qty(material_planned_total),
            "total_shortage": round_qty(material_shortage_total),
            "first_shortage_date": material_first_shortage,
            "safety_stock_missing": safety_missing, "lead_time_missing": lead_missing,
        }

    # Summary
    shortage_rows = [r for r in rows if r["net_demand"] and r["net_demand"] > 1e-9]
    shortage_materials = sorted({f"{r['factory_code']}|{r['material_code']}" for r in shortage_rows})
    issue_counts = defaultdict(int)
    for it in issues:
        issue_counts[it["type"]] += 1
    total_shortage_agg = agg_quantities([(r["net_demand"], r["unit"]) for r in shortage_rows])
    total_planned_agg = agg_quantities([(r["planned_receipt"], r["unit"]) for r in rows])
    first_shortage_date = min([r["week_start"] for r in shortage_rows], default=None)
    expedite_count = len([r for r in rows if "EXPEDITE" in r["flags"]])
    missing_param_rows = len([r for r in rows if "SAFETY_STOCK_MISSING" in r["flags"] or "LEAD_TIME_MISSING" in r["flags"]])
    summary = {
        "as_of": as_of_s,
        "horizon_weeks": horizon_weeks,
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "bucket_count": horizon_weeks,
        "material_factory_count": len(involved_keys),
        "row_count": len(rows),
        "shortage_row_count": len(shortage_rows),
        "shortage_material_count": len(shortage_materials),
        "shortage_materials": shortage_materials,
        "total_shortage": total_shortage_agg,
        "total_planned_receipt": total_planned_agg,
        "first_shortage_date": first_shortage_date,
        "expedite_row_count": expedite_count,
        "missing_parameter_row_count": missing_param_rows,
        "bom_missing_count": issue_counts.get("BOM_MISSING", 0),
        "unit_incompatible_count": issue_counts.get("UNIT_INCOMPATIBLE", 0),
        "issue_counts": dict(issue_counts),
        "by_material": [summary_by_material[k] for k in sorted(summary_by_material)],
        "note": "MRP 结果为计划建议，不创建真实采购订单；期末预计库存结转为下一期期初库存。",
    }
    return {
        "as_of": as_of_s,
        "horizon_weeks": horizon_weeks,
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "buckets": [
            {"index": i, "week_start": b.isoformat(), "week_end": (b + timedelta(days=6)).isoformat()}
            for i, b in enumerate(buckets)
        ],
        "filters": {"factory": factory, "material": material},
        "rows": rows,
        "issues": issues,
        "trace": trace,
        "summary": summary,
        "data_updated_at": data_updated_at(conn),
        "is_simulated": is_simulated_data(conn),
        "data_mode": mode,
        "data_mode_label": data_env.MODE_META[mode]["label"],
        "generated_at": now_iso(),
    }


def save_mrp_run(conn, as_of: str, horizon_weeks: int, filters: dict, result: dict, run_id: int | None = None) -> int:
    ts = now_iso()
    summary_json = dumps(result["summary"])
    result_json = dumps(result)
    mode = data_env.get_mode(conn)
    if run_id:
        conn.execute(
            """UPDATE mrp_runs SET status='success', summary_json=?, result_json=?, error=NULL,
               data_updated_at=?, data_env=?, completed_at=? WHERE id=?""",
            (summary_json, result_json, result.get("data_updated_at"), mode, ts, run_id),
        )
        return run_id
    cur = conn.execute(
        """INSERT INTO mrp_runs(as_of, horizon_weeks, filters_json, status, summary_json, result_json,
           data_updated_at, data_env, created_at, completed_at)
           VALUES(?, ?, ?, 'success', ?, ?, ?, ?, ?, ?)""",
        (result["as_of"], horizon_weeks, dumps(filters), summary_json, result_json, result.get("data_updated_at"), mode, ts, ts),
    )
    return cur.lastrowid


def list_mrp_runs(limit: int = 20) -> list[dict]:
    from .. import db
    mode = data_env.get_mode()
    if mode == data_env.MODE_EXTERNAL:
        return []
    rows = db.query_all(
        "SELECT id, as_of, horizon_weeks, filters_json, status, summary_json, error, data_updated_at, data_env, task_id, created_at, completed_at "
        "FROM mrp_runs WHERE data_env=? ORDER BY id DESC LIMIT ?",
        (mode, limit),
    )
    for r in rows:
        r["filters"] = loads(r.pop("filters_json"), {})
        r["summary"] = loads(r.pop("summary_json"), {})
    return rows
