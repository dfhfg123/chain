"""Three-mode data environment: simulated / manual upload / external real data."""
from __future__ import annotations

import sqlite3

from backend.app import db, config
from backend.app.services import data_env


def test_environment_payload_and_external_isolation(client, seeded_headers):
    h = seeded_headers
    env = client.get("/api/data-environment", headers=h).json()
    assert env["current"] == "simulated"
    assert env["current_label"] == "模拟数据"
    by_key = {m["key"]: m for m in env["modes"]}
    assert set(by_key) == {"simulated", "manual", "external"}
    assert by_key["simulated"]["active"] is True and by_key["simulated"]["ready"] is True
    assert by_key["simulated"]["counts"]["sales_orders"] > 0
    assert by_key["manual"]["ready"] is False
    assert by_key["external"]["counts"].get("external_points", 0) >= 0

    # Switch to external real-data mode: internal operational views become empty
    switched = client.put("/api/data-environment", headers=h, json={"mode": "external"})
    assert switched.status_code == 200 and switched.json()["current"] == "external"
    overview = client.get("/api/dashboard/overview", headers=h, params={
        "date_from": "2026-12-01", "date_to": "2026-12-23", "as_of": "2026-12-23",
    }).json()
    assert overview["meta"]["data_mode"] == "external"
    assert overview["meta"]["is_simulated"] is False
    assert overview["orders"]["kpis"]["order_lines"] == 0
    assert overview["production"]["kpis"]["plan_rows"] == 0
    assert overview["inventory"]["kpis"]["item_count"] == 0
    assert overview["inventory"]["kpis"]["snapshot_date"] is None
    assert overview["purchase"]["kpis"]["po_lines"] == 0
    assert overview["alerts"]["total"] == 0

    assert client.get("/api/alerts", headers=h).json()["total"] == 0
    assert client.get("/api/mrp/latest", headers=h).json()["run"] is None
    assert client.get("/api/reports", headers=h).json()["reports"] == []
    assert client.post("/api/mrp/run", headers=h, json={}).status_code == 400
    assert client.post("/api/reports", headers=h, json={"report_type": "daily"}).status_code == 400
    # External data source stays accessible and is not mixed into operational tables
    ext = client.get("/api/external/data", headers=h)
    assert ext.status_code == 200 and "indicators" in ext.json()

    # Switch back to simulated: demo data is still intact
    restored = client.put("/api/data-environment", headers=h, json={"mode": "simulated"})
    assert restored.status_code == 200 and restored.json()["current"] == "simulated"
    overview2 = client.get("/api/dashboard/overview", headers=h, params={
        "date_from": "2026-12-01", "date_to": "2026-12-23", "as_of": "2026-12-23",
    }).json()
    assert overview2["orders"]["kpis"]["order_lines"] > 0
    assert overview2["meta"]["is_simulated"] is True
    assert client.get("/api/alerts", headers=h).json()["total"] > 0


def test_demo_reseed_preserves_manual_uploads(client, seeded_headers):
    h = seeded_headers
    # Insert a manual operation row while in simulated mode; it must survive demo reload
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO sales_orders(order_no,line_no,customer_code,product_code,order_date,required_date,
               ordered_qty,delivered_qty,unit,standard_ordered_qty,standard_delivered_qty,base_unit,is_simulated)
               VALUES('SO-MANUAL-KEEP','1','C001','P1001','2026-12-20','2026-12-28',1,0,'件',1,0,'件',0)"""
        )
    seeded_before = client.get("/api/demo/status", headers=h).json()["counts"]["sales_orders"]
    r = client.post("/api/demo/seed", headers=h, json={})
    assert r.status_code == 200
    from backend.tests.conftest import wait_task
    task = wait_task(client, h, r.json()["task"]["id"])
    assert task["status"] == "success"
    env = client.get("/api/data-environment", headers=h).json()
    by_key = {m["key"]: m for m in env["modes"]}
    assert env["current"] == "simulated"
    assert by_key["simulated"]["counts"]["sales_orders"] == seeded_before
    assert by_key["manual"]["counts"]["sales_orders"] == 1
    with db.connect() as conn:
        keep = conn.execute("SELECT COUNT(*) AS c FROM sales_orders WHERE order_no='SO-MANUAL-KEEP'").fetchone()["c"]
    assert keep == 1


def test_same_business_key_can_coexist_across_environments(isolated_data):
    with db.connect() as conn:
        conn.execute("INSERT INTO customers(code,name) VALUES('C1','客户一')")
        conn.execute("INSERT INTO products(code,name,unit) VALUES('P1','产品一','件')")
        for flag in (1, 0):
            conn.execute(
                """INSERT INTO sales_orders(order_no,line_no,customer_code,product_code,order_date,required_date,
                   ordered_qty,delivered_qty,unit,standard_ordered_qty,standard_delivered_qty,base_unit,is_simulated)
                   VALUES('SO-SAME','1','C1','P1','2026-12-20','2026-12-28',?,0,'件',?,0,'件',?)""",
                (10 if flag else 20, 10 if flag else 20, flag),
            )
        rows = conn.execute(
            "SELECT is_simulated, ordered_qty FROM sales_orders WHERE order_no='SO-SAME' ORDER BY is_simulated DESC"
        ).fetchall()
    assert [(r["is_simulated"], r["ordered_qty"]) for r in rows] == [(1, 10), (0, 20)]


def test_environment_api_validation_and_auth(client, auth_headers):
    client.cookies.clear()
    assert client.get("/api/data-environment").status_code == 401
    assert client.put("/api/data-environment", headers=auth_headers, json={"mode": "bogus"}).status_code == 400
    # default fresh environment has no simulated rows; switching without data is allowed
    ok = client.put("/api/data-environment", headers=auth_headers, json={"mode": "manual"})
    assert ok.status_code == 200 and ok.json()["current"] == "manual"


def test_legacy_migration_adds_data_env_and_prefixes_alert_keys(isolated_data):
    path = isolated_data / "legacy.db"
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE mrp_runs (id INTEGER PRIMARY KEY, as_of TEXT, horizon_weeks INTEGER);
        CREATE TABLE alerts (id INTEGER PRIMARY KEY, alert_key TEXT UNIQUE, alert_type TEXT, severity TEXT);
        CREATE TABLE reports (id INTEGER PRIMARY KEY, has_simulated INTEGER);
        INSERT INTO mrp_runs(id, as_of, horizon_weeks) VALUES(1, '2026-12-23', 8);
        INSERT INTO alerts(id, alert_key, alert_type, severity) VALUES(1, 'low_stock:F1:W1:M1', 'low_stock', 'warning');
        INSERT INTO reports(id, has_simulated) VALUES(1, 1);
        INSERT INTO reports(id, has_simulated) VALUES(2, 0);
        """
    )
    db._run_migrations(conn)
    conn.commit()
    assert db._has_column(conn, "mrp_runs", "data_env")
    assert conn.execute("SELECT data_env FROM mrp_runs WHERE id=1").fetchone()["data_env"] == "simulated"
    assert conn.execute("SELECT alert_key FROM alerts WHERE id=1").fetchone()["alert_key"] == "simulated:low_stock:F1:W1:M1"
    assert conn.execute("SELECT data_env FROM reports WHERE id=1").fetchone()["data_env"] == "simulated"
    assert conn.execute("SELECT data_env FROM reports WHERE id=2").fetchone()["data_env"] == "manual"
    # idempotent
    db._run_migrations(conn)
    assert conn.execute("SELECT alert_key FROM alerts WHERE id=1").fetchone()["alert_key"] == "simulated:low_stock:F1:W1:M1"
    conn.close()


def test_clear_manual_data_removes_only_manual_rows(client, seeded_headers):
    h = seeded_headers
    # Create manual data (masters + facts + batch + derived rows) alongside simulated data
    with db.connect() as conn:
        conn.execute("INSERT INTO customers(code,name,is_simulated) VALUES('CUS-01','手动客户',0)")
        conn.execute("INSERT INTO products(code,name,unit,is_simulated) VALUES('FG-X','手动产品','件',0)")
        conn.execute(
            """INSERT INTO sales_orders(order_no,line_no,customer_code,product_code,order_date,required_date,
               ordered_qty,delivered_qty,unit,standard_ordered_qty,standard_delivered_qty,base_unit,is_simulated)
               VALUES('SO-MANUAL-DEL','1','CUS-01','FG-X','2026-12-20','2026-12-28',3,0,'件',3,0,'件',0)"""
        )
        conn.execute(
            """INSERT INTO import_batches(dataset_type, filename, status, is_simulated, total_rows, inserted_rows)
               VALUES('sales_orders','manual.xlsx','success',0,1,1)"""
        )
        conn.execute("INSERT INTO alerts(alert_key, data_env, alert_type, severity) VALUES('manual:test','manual','low_stock','warning')")
        conn.execute("INSERT INTO mrp_runs(as_of, horizon_weeks, status, data_env) VALUES('2026-12-23',8,'success','manual')")
        conn.execute("INSERT INTO reports(report_type, period_start, period_end, status, data_env) VALUES('daily','2026-12-23','2026-12-23','success','manual')")
    data_env.set_mode(data_env.MODE_MANUAL)

    env_before = client.get("/api/data-environment", headers=h).json()
    by_key = {m["key"]: m for m in env_before["modes"]}
    assert env_before["current"] == "manual"
    assert by_key["manual"]["counts"]["sales_orders"] == 1
    sim_orders_before = by_key["simulated"]["counts"]["sales_orders"]

    # Auth required
    client.cookies.clear()
    assert client.delete("/api/import/manual-data").status_code == 401

    r = client.delete("/api/import/manual-data", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["cleared"] is True
    assert body["deleted"]["sales_orders"] == 1
    assert body["deleted"]["customers"] == 1
    assert body["deleted"]["products"] == 1
    assert body["deleted"]["import_batches"] == 1
    assert body["deleted"]["alerts"] == 1
    assert body["deleted"]["mrp_runs"] == 1
    assert body["deleted"]["reports"] == 1
    assert body["previous_mode"] == "manual"
    assert body["current_mode"] == "simulated"
    assert body["environment"]["current"] == "simulated"

    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM sales_orders WHERE is_simulated=0").fetchone()["c"] == 0
        assert conn.execute("SELECT COUNT(*) AS c FROM customers WHERE code='CUS-01'").fetchone()["c"] == 0
        assert conn.execute("SELECT COUNT(*) AS c FROM import_batches WHERE is_simulated=0").fetchone()["c"] == 0
        assert conn.execute("SELECT COUNT(*) AS c FROM alerts WHERE data_env='manual'").fetchone()["c"] == 0
        assert conn.execute("SELECT COUNT(*) AS c FROM mrp_runs WHERE data_env='manual'").fetchone()["c"] == 0
        assert conn.execute("SELECT COUNT(*) AS c FROM reports WHERE data_env='manual'").fetchone()["c"] == 0
        # simulated demo data untouched
        assert conn.execute("SELECT COUNT(*) AS c FROM sales_orders WHERE is_simulated=1").fetchone()["c"] == sim_orders_before
        assert conn.execute("SELECT COUNT(*) AS c FROM alerts WHERE data_env='simulated'").fetchone()["c"] > 0

    # Overview still shows simulated data
    overview = client.get("/api/dashboard/overview", headers=h, params={
        "date_from": "2026-12-01", "date_to": "2026-12-23", "as_of": "2026-12-23",
    }).json()
    assert overview["meta"]["is_simulated"] is True
    assert overview["orders"]["kpis"]["order_lines"] > 0

    # Idempotent: clearing again when nothing manual is a no-op
    r2 = client.delete("/api/import/manual-data", headers=h)
    assert r2.status_code == 200
    assert r2.json()["deleted"]["total_facts"] == 0
    assert r2.json()["deleted"]["total_masters"] == 0
    assert r2.json()["current_mode"] == "simulated"
