"""End-to-end API flow tests (import, MRP, alerts, report, email, jobs, external isolation)."""
from __future__ import annotations

import io
from pathlib import Path

from openpyxl import Workbook, load_workbook

from backend.tests.conftest import wait_task


def test_auth_required_and_login(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/system/status").status_code == 401
    bad = client.post("/api/auth/login", json={"password": "wrong"})
    assert bad.status_code == 401
    ok = client.post("/api/auth/login", json={"password": "admin123"})
    assert ok.status_code == 200
    token = ok.json()["token"]
    me = client.get("/api/auth/me", headers={"Authorization": "Bearer " + token})
    assert me.status_code == 200 and me.json()["authenticated"] is True


def _import_file(client, headers, filename: str, content: bytes, mapping: dict, idem: str | None = None):
    up = client.post("/api/import/upload", headers=headers, files={"file": (filename, content)})
    assert up.status_code == 200, up.text
    file_id = up.json()["file_id"]
    sheets = client.get(f"/api/import/files/{file_id}/sheets", headers=headers)
    assert sheets.status_code == 200
    suggest = client.post(
        "/api/import/suggest", headers=headers,
        json={"file_id": file_id, "dataset_type": "sales_orders", "sheet_name": sheets.json()["sheets"][0]},
    )
    assert suggest.status_code == 200, suggest.text
    preview = suggest.json()["preview"]
    assert preview["row_count"] > 0
    val = client.post(
        "/api/import/validate", headers=headers,
        json={"file_id": file_id, "dataset_type": "sales_orders", "sheet_name": preview["sheet_name"], "mapping": mapping},
    )
    assert val.json()["valid"] is True, val.text
    payload = {
        "file_id": file_id, "dataset_type": "sales_orders", "sheet_name": preview["sheet_name"], "mapping": mapping,
    }
    if idem:
        payload["idempotency_key"] = idem
    commit = client.post("/api/import/commit", headers=headers, json=payload)
    assert commit.status_code == 200, commit.text
    body = commit.json()
    task = wait_task(client, headers, body["task"]["id"])
    return file_id, body, task


def test_csv_import_duplicate_and_reimport_no_double_count(client, seeded_headers):
    h = seeded_headers
    before = client.get("/api/system/status", headers=h).json()["counts"]["sales_orders"]
    csv_text = (
        "order_no,line_no,customer_code,product_code,order_date,required_date,ordered_qty,delivered_qty,delivery_date,unit\n"
        "SO-API-001,1,C001,P1001,2026-12-20,2026-12-28,10,4,,件\n"
        "SO-API-001,1,C001,P1001,2026-12-20,2026-12-28,10,4,,件\n"
        "SO-API-001,2,C001,P1001,2026-12-20,2026-12-28,5,0,,件\n"
    ).encode("utf-8")
    mapping = {
        "order_no": "order_no", "line_no": "line_no", "customer_code": "customer_code",
        "product_code": "product_code", "order_date": "order_date", "required_date": "required_date",
        "ordered_qty": "ordered_qty", "delivered_qty": "delivered_qty",
        "delivery_date": "delivery_date", "unit": "unit",
    }
    file_id, body, task = _import_file(client, h, "api_orders.csv", csv_text, mapping, idem="api-import-1")
    assert task["status"] == "success", task
    assert task["result"]["inserted_rows"] == 2
    assert task["result"]["skipped_rows"] == 1
    assert task["result"]["duplicate_rows"] == 1
    assert task["result"]["error_count"] == 0
    # task logs written through executor transaction are persisted immediately
    detail = client.get(f"/api/tasks/{task['id']}", headers=h).json()
    logs = " | ".join(l["message"] for l in detail["logs"])
    assert "导入完成" in logs
    assert "已根据最新导入数据刷新异常预警" in logs
    batch_id = body["batch"]["id"]
    batch = client.get(f"/api/import/batches/{batch_id}", headers=h).json()
    assert batch["status"] == "success"
    assert batch["inserted_rows"] == 2 and batch["duplicate_rows"] == 1
    # Manual import auto-switches to the manual environment; simulated rows stay isolated
    env = client.get("/api/data-environment", headers=h).json()
    assert env["current"] == "manual"
    modes = {m["key"]: m for m in env["modes"]}
    assert modes["manual"]["counts"]["sales_orders"] == 2
    assert modes["simulated"]["counts"]["sales_orders"] == before
    after1 = client.get("/api/system/status", headers=h).json()["counts"]["sales_orders"]
    assert after1 == 2

    # Re-import same file: updates only, never accumulates
    _, _, task2 = _import_file(client, h, "api_orders.csv", csv_text, mapping)
    assert task2["status"] == "success" and task2["result"]["inserted_rows"] == 0
    assert task2["result"]["updated_rows"] == 2
    after2 = client.get("/api/system/status", headers=h).json()["counts"]["sales_orders"]
    assert after2 == after1

    # Switching back to simulated restores the untouched demo dataset
    switched = client.put("/api/data-environment", headers=h, json={"mode": "simulated"})
    assert switched.status_code == 200 and switched.json()["current"] == "simulated"
    assert client.get("/api/system/status", headers=h).json()["counts"]["sales_orders"] == before
    assert len(client.get("/api/import/batches", headers=h).json()["batches"]) == 0

    # Same idempotency key reuses original task/batch
    existing = client.post("/api/import/commit", headers=h, json={
        "file_id": file_id, "dataset_type": "sales_orders", "sheet_name": "CSV", "mapping": mapping,
        "idempotency_key": "api-import-1",
    })
    assert existing.json()["idempotent_reused"] is True
    assert existing.json()["task"]["id"] == task["id"]


def test_xlsx_import_flow(client, seeded_headers):
    h = seeded_headers
    wb = Workbook()
    ws = wb.active
    ws.title = "订单数据"
    ws.append(["订单号", "行号", "客户编码", "产品编码", "下单日期", "要求交付日期", "订单数量", "已交付数量", "实际交付日期", "单位"])
    ws.append(["SO-XLSX-001", "1", "C001", "P1001", "2026-12-21", "2026-12-29", 8, 3, "", "件"])
    buf = io.BytesIO()
    wb.save(buf)
    mapping = {
        "order_no": "订单号", "line_no": "行号", "customer_code": "客户编码", "product_code": "产品编码",
        "order_date": "下单日期", "required_date": "要求交付日期", "ordered_qty": "订单数量",
        "delivered_qty": "已交付数量", "delivery_date": "实际交付日期", "unit": "单位",
    }
    _, body, task = _import_file(client, h, "api_orders.xlsx", buf.getvalue(), mapping)
    assert task["status"] == "success", task
    assert body["batch"]["sheet_name"] == "订单数据"
    assert task["result"]["inserted_rows"] == 1
    assert task["result"]["updated_rows"] == 0


def test_invalid_mapping_and_file_type(client, seeded_headers):
    h = seeded_headers
    bad_type = client.post("/api/import/upload", headers=h, files={"file": ("x.txt", b"abc")})
    assert bad_type.status_code == 400
    up = client.post("/api/import/upload", headers=h, files={"file": ("x.csv", b"a,b\n1,2\n")})
    fid = up.json()["file_id"]
    val = client.post("/api/import/validate", headers=h, json={
        "file_id": fid, "dataset_type": "sales_orders", "mapping": {"order_no": "a"},
    })
    assert val.json()["valid"] is False
    commit = client.post("/api/import/commit", headers=h, json={
        "file_id": fid, "dataset_type": "sales_orders", "mapping": {"order_no": "a"},
    })
    assert commit.status_code == 400


def test_mrp_alerts_dashboard_filter_consistency(client, seeded_headers):
    h = seeded_headers
    run = client.post("/api/mrp/run", headers=h, json={"as_of": "2026-12-23", "horizon_weeks": 8, "idempotency_key": "mrp-test-1"})
    assert run.status_code == 200, run.text
    task = wait_task(client, h, run.json()["task"]["id"])
    assert task["status"] == "success", task
    latest = client.get("/api/mrp/latest", headers=h).json()
    result = latest["run"]["result"]
    assert result["summary"]["bom_missing_count"] >= 1
    assert result["summary"]["shortage_material_count"] >= 1
    assert result["summary"]["missing_parameter_row_count"] >= 1
    assert len(result["rows"]) >= 1
    # trace data present
    first_key = next(iter(result["trace"]))
    assert "demand" in result["trace"][first_key] or "purchase_sources" in result["trace"][first_key]

    alerts = client.get("/api/alerts", headers=h).json()
    assert alerts["counts_by_type"]["mrp_shortage"] >= 1
    assert alerts["counts_by_type"]["low_stock"] >= 1
    assert alerts["counts_by_type"]["purchase_delay"] >= 1
    assert alerts["counts_by_type"]["order_overdue"] >= 1
    alert = alerts["alerts"][0]
    patch = client.patch(f"/api/alerts/{alert['id']}", headers=h, json={"status": "handled"})
    assert patch.status_code == 200 and patch.json()["alert"]["status"] == "handled"
    bad_patch = client.patch(f"/api/alerts/{alert['id']}", headers=h, json={"status": "acknowledged"})
    assert bad_patch.status_code == 400

    overview = client.get("/api/dashboard/overview", headers=h, params={
        "date_from": "2026-12-01", "date_to": "2026-12-23", "as_of": "2026-12-23",
    }).json()
    assert overview["meta"]["is_simulated"] is True
    assert overview["mrp"]["summary"]["shortage_material_count"] == result["summary"]["shortage_material_count"]
    # filter changes dashboard data
    filtered = client.get("/api/dashboard/overview", headers=h, params={
        "date_from": "2026-12-01", "date_to": "2026-12-23", "as_of": "2026-12-23", "factory": "F01",
    }).json()
    assert filtered["filters"]["factory"] == "F01"
    assert filtered["production"]["kpis"]["plan_rows"] <= overview["production"]["kpis"]["plan_rows"]


def test_reports_all_types_and_download_consistency(client, seeded_headers):
    h = seeded_headers
    created = {}
    for rtype, anchor in [("daily", "2026-12-23"), ("weekly", "2026-12-23"), ("monthly", "2026-12-23")]:
        payload = {"report_type": rtype, "anchor_date": anchor}
        if rtype == "daily":
            payload["idempotency_key"] = "report-daily-1"
        r = client.post("/api/reports", headers=h, json=payload)
        assert r.status_code == 200, r.text
        task = wait_task(client, h, r.json()["task"]["id"])
        assert task["status"] == "success", task
        rid = r.json()["report"]["id"]
        detail = client.get(f"/api/reports/{rid}", headers=h).json()
        assert detail["status"] == "success" and detail["file_size"] > 0
        assert detail["has_simulated"] == 1
        created[rtype] = (rid, detail)

    rid, detail = created["daily"]
    dl = client.get(f"/api/reports/{rid}/download", headers=h)
    assert dl.status_code == 200 and dl.content[:2] == b"PK"
    wb = load_workbook(io.BytesIO(dl.content), read_only=True)
    for sheet in ["订单履约", "生产达成", "库存与MRP", "采购与供应商", "异常预警", "外部行业指标", "口径与数据质量"]:
        assert sheet in wb.sheetnames, wb.sheetnames
    wb.close()
    # report KPI口径 shares analytics output
    overview = client.get("/api/dashboard/overview", headers=h, params={
        "date_from": detail["period_start"], "date_to": detail["period_end"],
    }).json()
    assert detail["summary"]["orders_kpis"]["order_lines"] == overview["orders"]["kpis"]["order_lines"]
    # idempotent report generation
    reuse = client.post("/api/reports", headers=h, json={
        "report_type": "daily", "anchor_date": "2026-12-23", "idempotency_key": "report-daily-1",
    })
    assert reuse.status_code == 200
    assert reuse.json()["idempotent_reused"] is True
    assert reuse.json()["report"]["id"] == rid


def test_email_preview_dry_run_and_real_send_guards(client, seeded_headers):
    h = seeded_headers
    r = client.post("/api/reports", headers=h, json={"report_type": "daily", "anchor_date": "2026-12-23"})
    rid = r.json()["report"]["id"]
    wait_task(client, h, r.json()["task"]["id"])
    logs_before = client.get("/api/email/logs", headers=h).json()["logs"]

    preview = client.post("/api/email/preview", headers=h, json={"report_id": rid, "recipients": ["test@example.com"]})
    assert preview.status_code == 200
    p = preview.json()
    assert p["mode"] == "dry_run" and p["subject"] and p["attachment"]["file_name"]
    assert client.get("/api/email/logs", headers=h).json()["logs"] == logs_before

    sent = client.post("/api/email/send", headers=h, json={"report_id": rid, "recipients": ["test@example.com"]})
    assert sent.status_code == 200, sent.text
    log_id = sent.json()["email_log"]["id"]
    task = wait_task(client, h, sent.json()["task"]["id"])
    assert task["status"] == "success", task
    logs = client.get("/api/email/logs", headers=h).json()["logs"]
    log = next(l for l in logs if l["id"] == log_id)
    assert log["mode"] == "dry_run" and log["status"] == "dry_run"

    # enabling real mode requires explicit second confirmation
    cfg = client.put("/api/email/config", headers=h, json={"dry_run": False, "real_send_enabled": True})
    assert cfg.status_code == 200
    no_confirm = client.post("/api/email/send", headers=h, json={
        "report_id": rid, "recipients": ["test@example.com"],
    })
    assert no_confirm.status_code == 400 and "二次确认" in no_confirm.text
    # even with confirmation, missing Outlook credentials must block real send
    still_blocked = client.post("/api/email/send", headers=h, json={
        "report_id": rid, "recipients": ["test@example.com"], "confirm_real_send": True,
    })
    assert still_blocked.status_code == 400 and "真实发送条件未满足" in still_blocked.text
    # whitelist enforced
    client.put("/api/email/config", headers=h, json={"allowed_recipients": ["allowed@example.com"], "dry_run": True})
    blocked = client.post("/api/email/send", headers=h, json={"report_id": rid, "recipients": ["other@example.com"]})
    assert blocked.status_code == 400 and "白名单" in blocked.text



def test_smtp_email_provider_config_connection_and_real_send(client, seeded_headers, monkeypatch):
    from backend.app.services import email_service
    h = seeded_headers

    r = client.put("/api/email/config", headers=h, json={
        "provider": "smtp", "dry_run": False, "real_send_enabled": True,
        "smtp_host": "smtp.qq.com", "smtp_port": 465, "smtp_security": "ssl",
        "smtp_username": "sender@qq.com", "smtp_password": "smtp-auth-code-secret",
        "sender_email": "sender@qq.com", "sender_name": "供应链运营中心",
        "allowed_recipients": ["to@example.com"],
    })
    assert r.status_code == 200, r.text
    body = r.json()
    cfg = body["config"]
    assert cfg["provider"] == "smtp" and cfg["smtp_host"] == "smtp.qq.com" and cfg["smtp_port"] == 465
    assert cfg["smtp_password_set"] is True
    assert "smtp-auth-code-secret" not in r.text
    caps = body["capabilities"]
    assert caps["provider"] == "smtp" and caps["can_real_send"] is True
    assert caps["real_send_blockers"] == []
    assert caps["account_email"] == "sender@qq.com"

    sent_messages = []

    class FakeSMTP:
        def login(self, username, password):
            assert username == "sender@qq.com" and password == "smtp-auth-code-secret"
            return (235, b"ok")
        def noop(self):
            return (250, b"ok")
        def send_message(self, msg, from_addr=None, to_addrs=None):
            sent_messages.append({"msg": msg, "from": from_addr, "to": to_addrs})
            return {}
        def quit(self):
            return (221, b"bye")

    monkeypatch.setattr(email_service, "_smtp_open_connection", lambda cfg: FakeSMTP())
    conn = client.post("/api/email/test-connection", headers=h)
    assert conn.status_code == 200, conn.text
    assert conn.json()["provider"] == "smtp" and conn.json()["account_email"] == "sender@qq.com"

    r = client.post("/api/reports", headers=h, json={"report_type": "daily", "anchor_date": "2026-12-23"})
    rid = r.json()["report"]["id"]
    wait_task(client, h, r.json()["task"]["id"])
    sent = client.post("/api/email/send", headers=h, json={
        "report_id": rid, "recipients": ["to@example.com"], "confirm_real_send": True,
    })
    assert sent.status_code == 200, sent.text
    log_id = sent.json()["email_log"]["id"]
    task = wait_task(client, h, sent.json()["task"]["id"])
    assert task["status"] == "success", task
    logs = client.get("/api/email/logs", headers=h).json()["logs"]
    log = next(l for l in logs if l["id"] == log_id)
    assert log["mode"] == "real" and log["status"] == "sent"
    assert log["graph_request_id"] and log["graph_request_id"].endswith("@qq.com>")
    assert log["error"] is None
    assert len(sent_messages) == 1
    m = sent_messages[0]
    assert "to@example.com" in m["to"] and m["from"] == "sender@qq.com"
    atts = list(m["msg"].iter_attachments())
    assert len(atts) == 1 and atts[0].get_filename().endswith(".xlsx")

    # Missing provider fields keep ability disabled and surface blockers.
    client.put("/api/email/config", headers=h, json={"smtp_host": "", "smtp_username": ""})
    blocked = client.get("/api/email/config", headers=h).json()
    assert blocked["capabilities"]["can_real_send"] is False
    assert any("SMTP" in b for b in blocked["capabilities"]["real_send_blockers"])

def test_jobs_create_run_toggle_delete(client, seeded_headers):
    h = seeded_headers
    created = client.post("/api/jobs", headers=h, json={
        "name": "每日日报测试", "job_type": "report_generate", "report_type": "daily",
        "schedule_type": "daily", "time_of_day": "08:00",
    })
    assert created.status_code == 200, created.text
    job = created.json()["job"]
    assert job["enabled"] is True and job["next_run_at"]
    # update and disable
    upd = client.put(f"/api/jobs/{job['id']}", headers=h, json={"enabled": False, "name": "停用日报"})
    assert upd.status_code == 200
    assert upd.json()["job"]["enabled"] is False and upd.json()["job"]["next_run_at"] is None
    # immediate run still works and creates report task
    run = client.post(f"/api/jobs/{job['id']}/run", headers=h)
    assert run.status_code == 200, run.text
    task = wait_task(client, h, run.json()["task"]["id"])
    assert task["status"] == "success", task
    assert task["result"].get("report_id")
    # invalid schedule rejected
    bad = client.post("/api/jobs", headers=h, json={
        "name": "bad", "job_type": "report_generate", "report_type": "daily",
        "schedule_type": "hourly", "time_of_day": "08:00",
    })
    assert bad.status_code == 400
    deleted = client.delete(f"/api/jobs/{job['id']}", headers=h)
    assert deleted.status_code == 200
    assert all(j["id"] != job["id"] for j in client.get("/api/jobs", headers=h).json()["jobs"])


def test_external_data_isolated_from_core(client, seeded_headers):
    h = seeded_headers
    ext = client.get("/api/external/data", headers=h)
    assert ext.status_code == 200
    assert "indicators" in ext.json() and "total_points" in ext.json()
    sources = client.get("/api/data-sources", headers=h).json()["sources"]
    assert any(s["code"] == "world_bank" for s in sources)
    # core dashboard works regardless of whether external fetch has ever succeeded
    overview = client.get("/api/dashboard/overview", headers=h)
    assert overview.status_code == 200
    status = client.get("/api/system/status", headers=h).json()
    assert status["app"]["version"] == "4.0-core"
    assert status["counts"]["sales_orders"] > 0
