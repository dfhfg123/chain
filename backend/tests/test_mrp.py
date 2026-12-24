"""MRP: rolling buckets, carry-over, late supply, anomalies."""
from __future__ import annotations

from backend.app import db
from backend.app.services.mrp import compute_mrp


def _base(conn):
    conn.execute("INSERT INTO factories(code,name) VALUES('F1','一厂')")
    conn.execute("INSERT INTO warehouses(code,name,factory_code,shareable) VALUES('W1','共享仓','F1',1)")
    conn.execute("INSERT INTO warehouses(code,name,factory_code,shareable) VALUES('W2','冻结仓','F1',0)")
    conn.execute("INSERT INTO products(code,name,unit) VALUES('P1','成品','件')")
    conn.execute("INSERT INTO suppliers(code,name) VALUES('S1','供应商1')")


def _bom(conn, product, material, qty, unit="kg", std=None, scrap=0.0, effective_from="2026-01-01"):
    conn.execute(
        """INSERT INTO bom_lines(product_code,material_code,qty_per,scrap_rate,effective_from,unit,standard_qty_per,base_unit)
           VALUES(?,?,?,?,?,?,?,?)""",
        (product, material, qty, scrap, effective_from, unit, qty if std is None else std, "kg"),
    )


def _plan(conn, no, product, plan_date, qty):
    conn.execute(
        """INSERT INTO production_plans(plan_no,factory_code,product_code,plan_date,planned_qty,status,unit,
           standard_planned_qty,base_unit)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (no, "F1", product, plan_date, qty, "confirmed", "件", qty, "件"),
    )


def _inv(conn, warehouse, material, snapshot_date, on_hand, reserved=0, frozen=0, unit="kg"):
    conn.execute(
        """INSERT INTO inventory_snapshots(snapshot_date,factory_code,warehouse_code,item_type,item_code,
           on_hand_qty,reserved_qty,frozen_qty,unit,standard_on_hand_qty,standard_reserved_qty,standard_frozen_qty,base_unit)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (snapshot_date, "F1", warehouse, "material", material, on_hand, reserved, frozen, unit,
         on_hand, reserved, frozen, unit),
    )


def _po(conn, no, material, promised, ordered, received=0):
    conn.execute(
        """INSERT INTO purchase_orders(po_no,line_no,supplier_code,factory_code,material_code,order_date,
           promised_date,ordered_qty,qualified_received_qty,rejected_qty,status,unit,
           standard_ordered_qty,standard_received_qty,standard_rejected_qty,base_unit)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (no, "1", "S1", "F1", material, "2026-12-01", promised, ordered, received, 0, "open", "kg",
         ordered, received, 0, "kg"),
    )


def test_mrp_rolling_buckets_carryover_and_late_supply(isolated_data):
    with db.connect() as conn:
        _base(conn)
        conn.execute("INSERT INTO materials(code,name,unit,safety_stock,lead_time_days) VALUES('M1','原料1','kg',5,3)")
        _bom(conn, "P1", "M1", 2, scrap=0.1)
        _plan(conn, "PP1", "P1", "2026-12-22", 10)  # week of 2026-12-21 -> gross = 10*2*1.1 = 22
        # available = 10 - 2 - 1 = 7
        _inv(conn, "W1", "M1", "2026-12-22", 10, 2, 1)
        # non-shareable stock must be ignored
        _inv(conn, "W2", "M1", "2026-12-22", 100)
        # arrives in week 2 (2026-12-28) and must NOT offset week 1 demand
        _po(conn, "PO1", "M1", "2026-12-29", 5, 0)
        res = compute_mrp(conn, as_of="2026-12-23", horizon_weeks=3)
        rows = [r for r in res["rows"] if r["material_code"] == "M1"]
        assert len(rows) == 3
        w1, w2, w3 = rows
        assert w1["week_start"] == "2026-12-21"
        assert w1["gross_demand"] == 22.0
        assert w1["opening_inventory"] == 7.0
        assert w1["arrivals"] == 0.0
        assert w1["net_demand"] == 20.0  # 22 + safety 5 - opening 7, late PO ignored
        assert w1["planned_receipt"] == 20.0
        assert w1["ending_inventory"] == 5.0
        assert w1["suggested_order_date"] == "2026-12-18"
        assert w1["suggested_order_status"] == "expedite"
        assert "EXPEDITE" in w1["flags"]
        # week 2: opening carried over = 5, PO arrives 5, safety 5 -> no net demand
        assert w2["opening_inventory"] == 5.0
        assert w2["arrivals"] == 5.0
        assert w2["net_demand"] == 0.0
        assert w2["ending_inventory"] == 10.0
        # week 3 carries ending 10
        assert w3["opening_inventory"] == 10.0
        # trace excludes non-shareable inventory
        trace = res["trace"]["F1|M1"]
        assert trace["initial_available_inventory"] == 7.0
        assert len(trace["excluded_non_shareable_inventory"]) == 1
        assert res["summary"]["shortage_material_count"] == 1
        assert res["summary"]["shortage_row_count"] == 1
        assert res["summary"]["total_shortage"]["value"] == 20.0
        assert res["summary"]["total_shortage"]["unit"] == "kg"


def test_mrp_overdue_in_transit_goes_to_first_bucket(isolated_data):
    with db.connect() as conn:
        _base(conn)
        conn.execute("INSERT INTO materials(code,name,unit,safety_stock,lead_time_days) VALUES('M1','原料1','kg',0,3)")
        _bom(conn, "P1", "M1", 1)
        _plan(conn, "PP1", "P1", "2026-12-22", 10)
        _po(conn, "PO-OVERDUE", "M1", "2026-12-10", 4, 0)
        res = compute_mrp(conn, as_of="2026-12-23", horizon_weeks=2)
        w1 = res["rows"][0]
        assert w1["arrivals"] == 4.0
        assert w1["net_demand"] == 6.0  # 10 demand - 4 overdue in-transit in first bucket
        assert res["trace"]["F1|M1"]["purchase_sources"][0]["arrival_bucket"] == 0


def test_mrp_anomalies_missing_bom_incompatible_unit_missing_params(isolated_data):
    with db.connect() as conn:
        _base(conn)
        conn.execute("INSERT INTO products(code,name,unit) VALUES('P_NOBOM','无BOM','件')")
        conn.execute("INSERT INTO products(code,name,unit) VALUES('P_BAD','单位不兼容','件')")
        conn.execute("INSERT INTO products(code,name,unit) VALUES('P_MISS','参数缺失','件')")
        conn.execute("INSERT INTO materials(code,name,unit,safety_stock,lead_time_days) VALUES('M_BAD','坏单位','kg',0,2)")
        conn.execute("INSERT INTO materials(code,name,unit,safety_stock,lead_time_days) VALUES('M_MISS','缺参数','kg',NULL,NULL)")
        _plan(conn, "PP-NOBOM", "P_NOBOM", "2026-12-22", 5)
        _plan(conn, "PP-BAD", "P_BAD", "2026-12-22", 5)
        _plan(conn, "PP-MISS", "P_MISS", "2026-12-22", 5)
        # BOM unit cannot convert kg <- 桶 (unknown unit) -> standard null
        conn.execute(
            """INSERT INTO bom_lines(product_code,material_code,qty_per,scrap_rate,effective_from,unit,standard_qty_per,base_unit)
               VALUES('P_BAD','M_BAD',1,0,'2026-01-01','桶',NULL,'kg')"""
        )
        _bom(conn, "P_MISS", "M_MISS", 1)

        res = compute_mrp(conn, as_of="2026-12-23", horizon_weeks=2)
        issue_types = {i["type"] for i in res["issues"]}
        assert "BOM_MISSING" in issue_types
        assert "UNIT_INCOMPATIBLE" in issue_types
        assert res["summary"]["bom_missing_count"] == 1
        assert res["summary"]["unit_incompatible_count"] >= 1

        bad_rows = [r for r in res["rows"] if r["material_code"] == "M_BAD"]
        assert bad_rows and all(r["status"] == "UNIT_INCOMPATIBLE" for r in bad_rows)
        assert all(r["suggested_order_status"] == "cannot_compute" for r in bad_rows)
        assert all(r["net_demand"] is None for r in bad_rows)

        miss_rows = [r for r in res["rows"] if r["material_code"] == "M_MISS"]
        first = miss_rows[0]
        assert first["net_demand"] == 5.0
        assert "SAFETY_STOCK_MISSING" in first["flags"]
        assert "LEAD_TIME_MISSING" in first["flags"]
        assert "NO_INVENTORY_SNAPSHOT" in first["flags"]
        assert first["suggested_order_date"] is None
        assert first["suggested_order_status"] == "lead_time_missing"
        assert res["summary"]["missing_parameter_row_count"] >= 1
        assert any("提前期" in n for n in first["notes"])
