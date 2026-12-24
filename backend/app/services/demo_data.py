"""Deterministic synthetic demo data generator (explicitly marked simulated)."""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

from ..util import now_iso, parse_date, round_qty, today, week_start
from . import data_env


def generate_demo_datasets(as_of: date | None = None) -> dict[str, list[dict]]:
    as_of = as_of or today()
    ws = week_start(as_of)
    rng = random.Random(20261223)

    factories = [
        {"code": "F01", "name": "华东制造基地", "location": "苏州"},
        {"code": "F02", "name": "华南制造基地", "location": "佛山"},
    ]
    warehouses = [
        {"code": "WH-F01-MAIN", "name": "华东主仓", "factory_code": "F01", "shareable": 1},
        {"code": "WH-F01-LOCK", "name": "华东隔离仓（不共享）", "factory_code": "F01", "shareable": 0},
        {"code": "WH-F02-MAIN", "name": "华南主仓", "factory_code": "F02", "shareable": 1},
    ]
    products = [
        {"code": "P1001", "name": "智能泵总成", "category": "流体设备", "unit": "件"},
        {"code": "P1002", "name": "控制阀总成", "category": "流体设备", "unit": "件"},
        {"code": "P1003", "name": "定制机架", "category": "结构件", "unit": "件"},
    ]
    materials = [
        {"code": "M2001", "name": "钢材", "category": "金属材料", "unit": "kg", "safety_stock": 800, "lead_time_days": 14},
        {"code": "M2002", "name": "驱动电机", "category": "电气件", "unit": "件", "safety_stock": 150, "lead_time_days": 10},
        {"code": "M2003", "name": "控制器", "category": "电气件", "unit": "件", "safety_stock": 120, "lead_time_days": 21},
        {"code": "M2004", "name": "包装箱", "category": "包装材料", "unit": "件", "safety_stock": 300, "lead_time_days": 5},
        {"code": "M2005", "name": "铝合金型材", "category": "金属材料", "unit": "kg", "safety_stock": 400, "lead_time_days": 12},
        {"code": "M2006", "name": "紧固件", "category": "标准件", "unit": "件", "safety_stock": 500, "lead_time_days": None},
        {"code": "M2007", "name": "密封圈", "category": "密封件", "unit": "件", "safety_stock": None, "lead_time_days": 7},
    ]
    suppliers = [
        {"code": "S001", "name": "华东金属材料有限公司", "contact": "张工 021-55501001"},
        {"code": "S002", "name": "精密电机制造有限公司", "contact": "李工 0512-55501002"},
        {"code": "S003", "name": "智控系统供应商", "contact": "王工 0755-55501003"},
        {"code": "S004", "name": "通用包装紧固件公司", "contact": "赵工 020-55501004"},
    ]
    customers = [
        {"code": "C001", "name": "华北装备集团", "phone": "010-55502001"},
        {"code": "C002", "name": "华东自动化科技", "phone": "021-55502002"},
        {"code": "C003", "name": "南方机械制造", "phone": "020-55502003"},
        {"code": "C004", "name": "中原重工", "phone": "0371-55502004"},
        {"code": "C005", "name": "西部能源装备", "phone": "028-55502005"},
    ]
    eff_from = (as_of - timedelta(days=400)).isoformat()
    old_from = (as_of - timedelta(days=700)).isoformat()
    old_to = (as_of - timedelta(days=500)).isoformat()
    bom = [
        # expired old version should be ignored by MRP
        {"product_code": "P1001", "material_code": "M2001", "qty_per": 2.8, "scrap_rate": 0.03, "effective_from": old_from, "effective_to": old_to, "unit": "kg"},
        {"product_code": "P1001", "material_code": "M2001", "qty_per": 2.5, "scrap_rate": 0.02, "effective_from": eff_from, "effective_to": None, "unit": "kg"},
        {"product_code": "P1001", "material_code": "M2002", "qty_per": 1, "scrap_rate": 0.0, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        {"product_code": "P1001", "material_code": "M2004", "qty_per": 1, "scrap_rate": 0.01, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        {"product_code": "P1001", "material_code": "M2007", "qty_per": 4, "scrap_rate": 0.02, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        {"product_code": "P1002", "material_code": "M2001", "qty_per": 1.2, "scrap_rate": 0.015, "effective_from": eff_from, "effective_to": None, "unit": "kg"},
        {"product_code": "P1002", "material_code": "M2003", "qty_per": 1, "scrap_rate": 0.01, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        # unit conversion demonstration: 1200 g -> 1.2 kg
        {"product_code": "P1002", "material_code": "M2005", "qty_per": 1200, "scrap_rate": 0.02, "effective_from": eff_from, "effective_to": None, "unit": "g"},
        # 0.02 盒 -> 2 件 via 1 盒 = 100 件
        {"product_code": "P1002", "material_code": "M2006", "qty_per": 0.02, "scrap_rate": 0.01, "effective_from": eff_from, "effective_to": None, "unit": "盒"},
        {"product_code": "P1002", "material_code": "M2004", "qty_per": 1, "scrap_rate": 0.01, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        # P1003 intentionally has no BOM to demonstrate BOM_MISSING
    ]

    plans = []
    for w in range(-4, 7):
        plan_date = ws + timedelta(days=7 * w + 2)
        for fi, fcode in enumerate(["F01", "F02"]):
            for pi, (pcode, base) in enumerate([("P1001", 62), ("P1002", 44)]):
                qty = base + (8 if fcode == "F02" else 0) + ((w + pi + fi) % 4) * 3
                plan_no = f"PP-{plan_date.strftime('%m%d')}-{fcode}-{pcode}"
                is_past = plan_date <= as_of - timedelta(days=1)
                if is_past:
                    actual = round(qty * rng.uniform(0.86, 1.05), 0)
                else:
                    actual = None
                plans.append({
                    "plan_no": plan_no, "factory_code": fcode, "product_code": pcode,
                    "plan_date": plan_date.isoformat(), "planned_qty": qty, "actual_qty": actual,
                    "status": "approved" if (w + fi) % 2 == 0 else "confirmed", "unit": "件",
                })
    # P1003 without BOM
    plans.append({"plan_no": f"PP-NOBOM-F02-1", "factory_code": "F02", "product_code": "P1003", "plan_date": (ws + timedelta(days=9)).isoformat(), "planned_qty": 20, "actual_qty": None, "status": "confirmed", "unit": "件"})
    plans.append({"plan_no": f"PP-NOBOM-F02-2", "factory_code": "F02", "product_code": "P1003", "plan_date": (ws + timedelta(days=23)).isoformat(), "planned_qty": 18, "actual_qty": None, "status": "approved", "unit": "件"})
    # draft / cancelled plans must be excluded from MRP and production KPI
    plans.append({"plan_no": "PP-DRAFT-F01", "factory_code": "F01", "product_code": "P1001", "plan_date": (ws + timedelta(days=10)).isoformat(), "planned_qty": 999, "actual_qty": None, "status": "draft", "unit": "件"})
    plans.append({"plan_no": "PP-CANCEL-F02", "factory_code": "F02", "product_code": "P1002", "plan_date": (ws + timedelta(days=11)).isoformat(), "planned_qty": 888, "actual_qty": None, "status": "cancelled", "unit": "件"})
    # missing actual output
    plans.append({"plan_no": "PP-MISSING-ACT", "factory_code": "F02", "product_code": "P1002", "plan_date": (as_of - timedelta(days=5)).isoformat(), "planned_qty": 35, "actual_qty": None, "status": "confirmed", "unit": "件"})

    # Inventory base values at as_of
    inv_latest = [
        ("WH-F01-MAIN", "F01", "material", "M2001", 600, 50, 20),
        ("WH-F01-MAIN", "F01", "material", "M2002", 350, 20, 10),
        ("WH-F01-MAIN", "F01", "material", "M2003", 100, 10, 5),
        ("WH-F01-MAIN", "F01", "material", "M2004", 250, 10, 0),
        ("WH-F01-MAIN", "F01", "material", "M2005", 800, 40, 0),
        ("WH-F01-MAIN", "F01", "material", "M2006", 600, 10, 0),
        ("WH-F01-MAIN", "F01", "material", "M2007", 200, 10, 0),
        ("WH-F01-MAIN", "F01", "product", "P1001", 45, 5, 0),
        ("WH-F01-LOCK", "F01", "material", "M2004", 500, 0, 0),
        ("WH-F02-MAIN", "F02", "material", "M2001", 700, 20, 0),
        ("WH-F02-MAIN", "F02", "material", "M2002", 180, 5, 0),
        ("WH-F02-MAIN", "F02", "material", "M2003", 150, 5, 0),
        ("WH-F02-MAIN", "F02", "material", "M2004", 400, 10, 0),
        ("WH-F02-MAIN", "F02", "material", "M2005", 500, 20, 0),
        ("WH-F02-MAIN", "F02", "material", "M2006", 550, 0, 0),
        ("WH-F02-MAIN", "F02", "material", "M2007", 120, 0, 0),
        ("WH-F02-MAIN", "F02", "product", "P1002", 26, 2, 0),
    ]
    unit_map = {m["code"]: m["unit"] for m in materials}
    unit_map.update({p["code"]: p["unit"] for p in products})
    inventory = []
    for snap_date, factor in [(as_of - timedelta(days=14), 1.18), (as_of - timedelta(days=7), 1.08), (as_of, 1.0)]:
        for wcode, fcode, itype, icode, on_hand, res, frz in inv_latest:
            oh = round(on_hand * factor) if factor != 1.0 else on_hand
            inventory.append({
                "snapshot_date": snap_date.isoformat(), "factory_code": fcode, "warehouse_code": wcode,
                "item_type": itype, "item_code": icode, "unit": unit_map[icode],
                "on_hand_qty": oh, "reserved_qty": res, "frozen_qty": frz,
            })

    def po(no, line, supplier, factory, material, order_ago, promised_delta, ordered, recv=0, rej=0, receipt_delta=None, status="open"):
        order_date = as_of - timedelta(days=order_ago)
        promised = as_of + timedelta(days=promised_delta)
        receipt = (as_of + timedelta(days=receipt_delta)).isoformat() if receipt_delta is not None else None
        return {
            "po_no": no, "line_no": str(line), "supplier_code": supplier, "factory_code": factory,
            "material_code": material, "order_date": order_date.isoformat(), "promised_date": promised.isoformat(),
            "ordered_qty": ordered, "qualified_received_qty": recv, "rejected_qty": rej,
            "receipt_date": receipt, "status": status, "unit": unit_map[material],
        }
    purchase_orders = [
        po("PO-1001", 1, "S001", "F01", "M2001", 20, 10, 700, 200, 20, None, "open"),
        po("PO-1002", 1, "S002", "F01", "M2002", 18, -8, 200, 200, 0, -9, "closed"),
        po("PO-1003", 1, "S003", "F01", "M2003", 15, -5, 100, 100, 0, -2, "closed"),
        po("PO-1004", 1, "S004", "F01", "M2006", 12, -5, 300, 0, 0, None, "open"),
        po("PO-1005", 1, "S001", "F01", "M2005", 10, 14, 600, 150, 0, None, "open"),
        po("PO-1006", 1, "S004", "F01", "M2007", 8, -2, 500, 500, 0, -4, "closed"),
        po("PO-1007", 1, "S002", "F01", "M2002", 6, -1, 120, 120, 0, -1, "closed"),
        po("PO-1008", 1, "S001", "F01", "M2001", 4, 12, 400, 0, 0, None, "open"),
        po("PO-1009", 1, "S001", "F01", "M2001", 5, 5, 900, 0, 0, None, "cancelled"),
        po("PO-1016", 1, "S001", "F01", "M2005", 22, -15, 500, 500, 10, -16, "closed"),
        po("PO-1011", 1, "S001", "F02", "M2001", 14, 7, 600, 100, 0, None, "open"),
        po("PO-1012", 1, "S002", "F02", "M2002", 13, -9, 150, 150, 0, -8, "closed"),
        po("PO-1013", 1, "S003", "F02", "M2003", 11, -4, 100, 100, 0, -3, "closed"),
        po("PO-1014", 1, "S004", "F02", "M2004", 7, 9, 300, 0, 0, None, "open"),
        po("PO-1015", 1, "S004", "F01", "M2004", 5, 2, 200, 0, 0, None, "open"),
    ]

    sales_orders = []
    customers_codes = [c["code"] for c in customers]
    products_codes = [p["code"] for p in products]
    seq = 1

    def add_order(required_offset, delivered_ratio, delivery_offset, order_ago, product_idx=None):
        nonlocal seq
        od = as_of - timedelta(days=order_ago)
        req = as_of + timedelta(days=required_offset)
        pcode = products_codes[(product_idx if product_idx is not None else seq + 1) % 3]
        ccode = customers_codes[seq % len(customers_codes)]
        ordered = 25 + (seq * 7) % 55
        delivered = round(ordered * delivered_ratio) if delivered_ratio is not None else 0
        delivery_date = (req + timedelta(days=delivery_offset)).isoformat() if delivery_offset is not None else None
        row = {
            "order_no": f"SO-{seq:04d}", "line_no": "1", "customer_code": ccode, "product_code": pcode,
            "order_date": od.isoformat(), "required_date": req.isoformat(),
            "ordered_qty": ordered, "delivered_qty": delivered, "delivery_date": delivery_date, "unit": "件",
        }
        seq += 1
        sales_orders.append(row)

    # completed on-time (8)
    for i in range(8):
        req_offset = -18 + i * 2
        add_order(req_offset, 1.0, -1 if i % 2 == 0 else 0, 26 - i * 2)
    # completed late (3)
    for i in range(3):
        req_offset = -7 + i
        add_order(req_offset, 1.0, 2 + i, 20 - i)
    # overdue open / partially delivered (4)
    for i in range(4):
        req_offset = -(2 + i * 2)
        add_order(req_offset, 0.0 if i % 2 == 0 else 0.35, None, 24 - i * 2)
    # future partial (4) — not yet due, not judgeable
    for i in range(4):
        add_order(3 + i * 2, 0.4, None, 9 - i)
    # future open (4) — not yet due
    for i in range(4):
        add_order(4 + i * 3, 0.0, None, 8 - i)
    # completed but missing delivery date (1) — warning, excluded from on-time denominator
    add_order(-4, 1.0, None, 10, product_idx=0)

    return {
        "factories": factories,
        "warehouses": warehouses,
        "products": products,
        "materials": materials,
        "suppliers": suppliers,
        "customers": customers,
        "bom": bom,
        "production_plans": plans,
        "inventory": inventory,
        "purchase_orders": purchase_orders,
        "sales_orders": sales_orders,
    }


def seed_demo_data(conn, as_of: date | None = None) -> dict:
    as_of = as_of or today()
    ds = generate_demo_datasets(as_of)
    ts = now_iso()
    from .etl import convert_quantity

    # Replace only simulated operational facts/derived results; preserve manually uploaded data
    # and shared master data. Master rows are upserted by code below.
    for t in ["sales_orders", "production_plans", "bom_lines", "inventory_snapshots", "purchase_orders"]:
        conn.execute(f"DELETE FROM {t} WHERE is_simulated=1")
    conn.execute("DELETE FROM alerts WHERE data_env='simulated'")
    conn.execute("DELETE FROM mrp_runs WHERE data_env='simulated'")
    conn.execute("DELETE FROM reports WHERE data_env='simulated'")
    conn.execute("DELETE FROM import_batches WHERE is_simulated=1")
    conn.execute("DELETE FROM demo_meta")

    for r in ds["factories"]:
        conn.execute(
            """INSERT INTO factories(code, name, location, is_simulated, updated_at) VALUES(?, ?, ?, 1, ?)
               ON CONFLICT(code) DO UPDATE SET name=excluded.name, location=excluded.location,
                 is_simulated=1, updated_at=excluded.updated_at""",
            (r["code"], r["name"], r.get("location"), ts),
        )
    for r in ds["warehouses"]:
        conn.execute(
            """INSERT INTO warehouses(code, name, factory_code, shareable, is_simulated, updated_at) VALUES(?, ?, ?, ?, 1, ?)
               ON CONFLICT(code) DO UPDATE SET name=excluded.name, factory_code=excluded.factory_code,
                 shareable=excluded.shareable, is_simulated=1, updated_at=excluded.updated_at""",
            (r["code"], r["name"], r["factory_code"], int(r.get("shareable", 1)), ts),
        )
    for r in ds["products"]:
        conn.execute(
            """INSERT INTO products(code, name, category, unit, is_simulated, updated_at) VALUES(?, ?, ?, ?, 1, ?)
               ON CONFLICT(code) DO UPDATE SET name=excluded.name, category=excluded.category,
                 unit=excluded.unit, is_simulated=1, updated_at=excluded.updated_at""",
            (r["code"], r["name"], r.get("category"), r["unit"], ts),
        )
    for r in ds["materials"]:
        conn.execute(
            """INSERT INTO materials(code, name, category, unit, safety_stock, lead_time_days, is_simulated, updated_at)
               VALUES(?, ?, ?, ?, ?, ?, 1, ?)
               ON CONFLICT(code) DO UPDATE SET name=excluded.name, category=excluded.category,
                 unit=excluded.unit, safety_stock=excluded.safety_stock, lead_time_days=excluded.lead_time_days,
                 is_simulated=1, updated_at=excluded.updated_at""",
            (r["code"], r["name"], r.get("category"), r["unit"], r.get("safety_stock"), r.get("lead_time_days"), ts),
        )
    for r in ds["suppliers"]:
        conn.execute(
            """INSERT INTO suppliers(code, name, contact, is_simulated, updated_at) VALUES(?, ?, ?, 1, ?)
               ON CONFLICT(code) DO UPDATE SET name=excluded.name, contact=excluded.contact,
                 is_simulated=1, updated_at=excluded.updated_at""",
            (r["code"], r["name"], r.get("contact"), ts),
        )
    for r in ds["customers"]:
        conn.execute(
            """INSERT INTO customers(code, name, is_simulated, updated_at) VALUES(?, ?, 1, ?)
               ON CONFLICT(code) DO UPDATE SET name=excluded.name, is_simulated=1, updated_at=excluded.updated_at""",
            (r["code"], r["name"], ts),
        )
    mat_unit = {r["code"]: r["unit"] for r in ds["materials"]}
    prod_unit = {r["code"]: r["unit"] for r in ds["products"]}
    for r in ds["bom"]:
        std, err = convert_quantity(conn, r["qty_per"], r.get("unit") or mat_unit[r["material_code"]], mat_unit[r["material_code"]])
        conn.execute(
            """INSERT INTO bom_lines(product_code, material_code, qty_per, scrap_rate, effective_from, effective_to,
               unit, standard_qty_per, base_unit, is_simulated, created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (
                r["product_code"], r["material_code"], r["qty_per"], r["scrap_rate"], r["effective_from"],
                r.get("effective_to"), r.get("unit") or mat_unit[r["material_code"]], std, mat_unit[r["material_code"]], ts, ts,
            ),
        )
    for r in ds["production_plans"]:
        base = prod_unit[r["product_code"]]
        std_p, _ = convert_quantity(conn, r["planned_qty"], r.get("unit") or base, base)
        std_a = None
        if r.get("actual_qty") is not None:
            std_a, _ = convert_quantity(conn, r["actual_qty"], r.get("unit") or base, base)
        conn.execute(
            """INSERT INTO production_plans(plan_no, factory_code, product_code, plan_date, planned_qty, actual_qty,
               status, unit, standard_planned_qty, standard_actual_qty, base_unit, is_simulated, created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (
                r["plan_no"], r["factory_code"], r["product_code"], r["plan_date"], r["planned_qty"],
                r.get("actual_qty"), r["status"], r.get("unit") or base, std_p, std_a, base, ts, ts,
            ),
        )
    for r in ds["inventory"]:
        base = prod_unit.get(r["item_code"]) or mat_unit.get(r["item_code"])
        unit = r.get("unit") or base
        soh, _ = convert_quantity(conn, r["on_hand_qty"], unit, base)
        sres, _ = convert_quantity(conn, r.get("reserved_qty") or 0, unit, base)
        sfrz, _ = convert_quantity(conn, r.get("frozen_qty") or 0, unit, base)
        conn.execute(
            """INSERT INTO inventory_snapshots(snapshot_date, factory_code, warehouse_code, item_type, item_code,
               unit, on_hand_qty, reserved_qty, frozen_qty, standard_on_hand_qty, standard_reserved_qty,
               standard_frozen_qty, base_unit, is_simulated, created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (
                r["snapshot_date"], r["factory_code"], r["warehouse_code"], r["item_type"], r["item_code"],
                unit, r["on_hand_qty"], r.get("reserved_qty") or 0, r.get("frozen_qty") or 0,
                soh, sres, sfrz, base, ts, ts,
            ),
        )
    for r in ds["purchase_orders"]:
        base = mat_unit[r["material_code"]]
        unit = r.get("unit") or base
        so, _ = convert_quantity(conn, r["ordered_qty"], unit, base)
        sr, _ = convert_quantity(conn, r.get("qualified_received_qty") or 0, unit, base)
        sj, _ = convert_quantity(conn, r.get("rejected_qty") or 0, unit, base)
        conn.execute(
            """INSERT INTO purchase_orders(po_no, line_no, supplier_code, factory_code, material_code, order_date,
               promised_date, ordered_qty, qualified_received_qty, rejected_qty, receipt_date, status, unit,
               standard_ordered_qty, standard_received_qty, standard_rejected_qty, base_unit, is_simulated,
               created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (
                r["po_no"], r["line_no"], r["supplier_code"], r["factory_code"], r["material_code"], r["order_date"],
                r["promised_date"], r["ordered_qty"], r.get("qualified_received_qty") or 0, r.get("rejected_qty") or 0,
                r.get("receipt_date"), r["status"], unit, so, sr, sj, base, ts, ts,
            ),
        )
    for r in ds["sales_orders"]:
        base = prod_unit[r["product_code"]]
        unit = r.get("unit") or base
        so, _ = convert_quantity(conn, r["ordered_qty"], unit, base)
        sd, _ = convert_quantity(conn, r.get("delivered_qty") or 0, unit, base)
        conn.execute(
            """INSERT INTO sales_orders(order_no, line_no, customer_code, product_code, order_date, required_date,
               ordered_qty, delivered_qty, delivery_date, unit, standard_ordered_qty, standard_delivered_qty,
               base_unit, is_simulated, created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (
                r["order_no"], r["line_no"], r["customer_code"], r["product_code"], r["order_date"],
                r["required_date"], r["ordered_qty"], r.get("delivered_qty") or 0, r.get("delivery_date"),
                unit, so, sd, base, ts, ts,
            ),
        )
    conn.execute("INSERT OR REPLACE INTO demo_meta(key, value) VALUES('simulated_data', '1')")
    conn.execute("INSERT OR REPLACE INTO demo_meta(key, value) VALUES('demo_loaded_at', ?)", (ts,))
    conn.execute("INSERT OR REPLACE INTO demo_meta(key, value) VALUES('demo_as_of', ?)", (as_of.isoformat(),))
    data_env.set_mode(data_env.MODE_SIMULATED, conn)
    conn.commit()

    from .alerts import compute_alerts
    alert_result = compute_alerts(conn, as_of=as_of.isoformat(), persist=True)
    counts = {k: len(v) for k, v in ds.items()}
    return {
        "as_of": as_of.isoformat(),
        "counts": counts,
        "alerts_created": len(alert_result["alerts"]),
        "summary": {
            "factories": len(ds["factories"]), "warehouses": len(ds["warehouses"]),
            "products": len(ds["products"]), "materials": len(ds["materials"]),
            "suppliers": len(ds["suppliers"]), "customers": len(ds["customers"]),
            "sales_orders": len(ds["sales_orders"]), "production_plans": len(ds["production_plans"]),
            "bom_lines": len(ds["bom"]), "inventory_snapshots": len(ds["inventory"]),
            "purchase_orders": len(ds["purchase_orders"]),
        },
        "note": "以上全部为固定规则生成的模拟演示数据，不代表任何真实企业运营数据。",
        "is_simulated": True,
    }
