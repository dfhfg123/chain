"""KPI calculations: missing values, unit grouping, filters."""
from __future__ import annotations

from backend.app import db
from backend.app.services import analytics


def _seed(conn):
    conn.execute("INSERT INTO factories(code,name) VALUES('F1','一厂')")
    conn.execute("INSERT INTO warehouses(code,name,factory_code,shareable) VALUES('W1','主仓','F1',1)")
    conn.execute("INSERT INTO products(code,name,unit) VALUES('P1','成品A','件')")
    conn.execute("INSERT INTO materials(code,name,unit,safety_stock,lead_time_days) VALUES('M1','原料A','件',10,5)")
    conn.execute("INSERT INTO materials(code,name,unit,safety_stock,lead_time_days) VALUES('M2','原料B','kg',NULL,3)")
    conn.execute("INSERT INTO suppliers(code,name) VALUES('S1','供应商1')")
    conn.execute("INSERT INTO customers(code,name) VALUES('C1','客户1')")
    # orders: completed on time, overdue open, completed missing delivery date, invalid unit
    rows = [
        ("SO1", "1", "C1", "P1", "2026-12-10", "2026-12-20", 10, 10, "2026-12-19", "件", 10, 10, "件"),
        ("SO2", "1", "C1", "P1", "2026-12-15", "2026-12-20", 10, 0, None, "件", 10, 0, "件"),
        ("SO3", "1", "C1", "P1", "2026-12-16", "2026-12-22", 10, 10, None, "件", 10, 10, "件"),
        ("SO4", "1", "C1", "P1", "2026-12-17", "2026-12-22", 5, 0, None, "桶", None, None, "件"),
    ]
    conn.executemany(
        """INSERT INTO sales_orders(order_no,line_no,customer_code,product_code,order_date,required_date,
           ordered_qty,delivered_qty,delivery_date,unit,standard_ordered_qty,standard_delivered_qty,base_unit)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        rows,
    )
    # production: confirmed ok, confirmed missing actual, draft excluded
    conn.executemany(
        """INSERT INTO production_plans(plan_no,factory_code,product_code,plan_date,planned_qty,actual_qty,unit,
           standard_planned_qty,standard_actual_qty,base_unit,status)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        [
            ("PP1", "F1", "P1", "2026-12-22", 10, 9, "件", 10, 9, "件", "confirmed"),
            ("PP2", "F1", "P1", "2026-12-23", 10, None, "件", 10, None, "件", "confirmed"),
            ("PP3", "F1", "P1", "2026-12-23", 99, 99, "件", 99, 99, "件", "draft"),
        ],
    )
    # inventory snapshots: M1 low stock, M2 in kg (mixed unit grouping)
    conn.executemany(
        """INSERT INTO inventory_snapshots(snapshot_date,factory_code,warehouse_code,item_type,item_code,
           on_hand_qty,reserved_qty,frozen_qty,unit,standard_on_hand_qty,standard_reserved_qty,standard_frozen_qty,base_unit)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [
            ("2026-12-22", "F1", "W1", "material", "M1", 8, 1, 0, "件", 8, 1, 0, "件"),
            ("2026-12-22", "F1", "W1", "material", "M2", 5, 0, 0, "kg", 5, 0, 0, "kg"),
        ],
    )
    # purchase: one completed on-time, one open overdue, one cancelled
    conn.executemany(
        """INSERT INTO purchase_orders(po_no,line_no,supplier_code,factory_code,material_code,order_date,
           promised_date,ordered_qty,qualified_received_qty,rejected_qty,receipt_date,status,unit,
           standard_ordered_qty,standard_received_qty,standard_rejected_qty,base_unit)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [
            ("PO1", "1", "S1", "F1", "M1", "2026-12-01", "2026-12-16", 10, 10, 0, "2026-12-15", "closed", "件", 10, 10, 0, "件"),
            ("PO2", "1", "S1", "F1", "M1", "2026-12-05", "2026-12-20", 10, 0, 0, None, "open", "件", 10, 0, 0, "件"),
            ("PO3", "1", "S1", "F1", "M1", "2026-12-05", "2026-12-20", 99, 0, 0, None, "cancelled", "件", 99, 0, 0, "件"),
        ],
    )


def test_orders_kpis_missing_and_invalid_units(isolated_data):
    with db.connect() as conn:
        _seed(conn)
    res = analytics.orders_analysis({"date_from": "2026-12-01", "date_to": "2026-12-31", "as_of": "2026-12-23"})
    k = res["kpis"]
    assert k["fulfillment_rate"]["value"] == round(20 / 30, 4)
    assert k["on_time_rate"]["value"] == 0.5
    assert k["overdue_orders"] == 1 and k["overdue_lines"] == 1
    assert k["invalid_unit_lines"] == 1
    assert k["ordered_qty"]["value"] == 30 and k["ordered_qty"]["unit"] == "件"
    assert any("缺少实际交付日期" in w for w in res["warnings"])
    assert any("单位无法换算" in w for w in res["warnings"])
    # customer filter changes result
    filtered = analytics.orders_analysis({"date_from": "2026-12-01", "date_to": "2026-12-31", "as_of": "2026-12-23", "customer": "NOPE"})
    assert filtered["kpis"]["order_lines"] == 0
    assert filtered["kpis"]["fulfillment_rate"]["value"] is None


def test_production_achievement_and_missing_actual(isolated_data):
    with db.connect() as conn:
        _seed(conn)
    res = analytics.production_analysis({"date_from": "2026-12-01", "date_to": "2026-12-31", "as_of": "2026-12-23"})
    k = res["kpis"]
    assert k["plan_rows"] == 2
    assert k["planned_qty"]["value"] == 20
    assert k["actual_qty"]["value"] == 9
    assert k["achievement_rate"]["value"] == 0.9
    assert k["missing_actual_rows"] == 1
    assert k["excluded_rows"] == 1
    assert any("缺少实际合格产量" in w for w in res["warnings"])
    assert any("草稿/取消" in w for w in res["warnings"])


def test_inventory_low_stock_and_unit_grouping(isolated_data):
    with db.connect() as conn:
        _seed(conn)
    res = analytics.inventory_analysis({"date_from": "2026-12-01", "date_to": "2026-12-31", "as_of": "2026-12-23"})
    k = res["kpis"]
    assert k["low_stock_count"] == 1
    assert res["low_stock"][0]["item_code"] == "M1"
    assert res["low_stock"][0]["available_qty"] == 7
    assert res["low_stock"][0]["gap"] == 3
    # M1 in 件, M2 in kg -> no forced total
    assert k["available_qty"]["value"] is None
    assert {g["unit"] for g in k["available_qty"]["groups"]} == {"件", "kg"}
    assert k["item_count"] == 2


def test_purchase_and_supplier_metrics(isolated_data):
    with db.connect() as conn:
        _seed(conn)
    res = analytics.purchase_analysis({"date_from": "2026-12-01", "date_to": "2026-12-31", "as_of": "2026-12-23"})
    k = res["kpis"]
    assert k["po_lines"] == 2  # cancelled excluded
    assert k["completed_lines"] == 1
    assert k["judgeable_lines"] == 1
    assert k["on_time_rate"]["value"] == 1.0
    assert k["open_overdue_lines"] == 1
    assert k["received_rate"]["value"] == round(10 / 20, 4)
    supplier = res["suppliers"][0]
    assert supplier["supplier_code"] == "S1"
    assert supplier["qualified_rate"]["value"] == 1.0


def test_overview_combines_all_sections(isolated_data):
    with db.connect() as conn:
        _seed(conn)
    data = analytics.overview({"date_from": "2026-12-01", "date_to": "2026-12-31", "as_of": "2026-12-23"})
    for key in ("orders", "production", "inventory", "purchase", "mrp", "alerts", "meta"):
        assert key in data
    assert data["meta"]["is_simulated"] is False
    assert data["orders"]["kpis"]["order_lines"] == 4
