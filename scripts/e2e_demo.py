#!/usr/bin/env python3
"""Repeatable end-to-end demo against a running platform instance.

Usage:
    scripts/run_dev.sh &            # start backend/UI
    .venv/bin/python scripts/e2e_demo.py --base-url http://127.0.0.1:8000

The script uses only synthetic demo data and performs:
demo seed -> CSV upload/preview/mapping/import -> MRP -> alerts -> dashboard ->
Excel report -> email preview + dry-run send -> scheduled job run/delete.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def wait_task(client: httpx.Client, headers: dict, task_id: int, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        r = client.get(f"/api/tasks/{task_id}", headers=headers)
        r.raise_for_status()
        last = r.json()
        if last.get("status") in ("success", "failed"):
            if last["status"] == "failed":
                raise SystemExit(f"task #{task_id} failed: {last.get('error')}")
            return last
        time.sleep(0.2)
    raise SystemExit(f"task #{task_id} timed out: {last.get('status')}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--password", default="admin123")
    ap.add_argument("--keep-data", action="store_true", help="do not delete the demo scheduled job")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")

    with httpx.Client(base_url=base, timeout=30.0) as client:
        health = client.get("/api/health")
        health.raise_for_status()
        print("[1/8] health:", health.json())

        login = client.post("/api/auth/login", json={"password": args.password})
        if login.status_code != 200:
            raise SystemExit(f"login failed: {login.status_code} {login.text}")
        headers = {"Authorization": "Bearer " + login.json()["token"]}
        print("[2/8] logged in")

        seed = client.post("/api/demo/seed", headers=headers, json={})
        seed.raise_for_status()
        wait_task(client, headers, seed.json()["task"]["id"])
        counts = client.get("/api/system/status", headers=headers).json()["counts"]
        print("[3/8] demo data loaded:", {k: counts[k] for k in ("sales_orders", "production_plans", "purchase_orders", "bom_lines")})

        sample = ROOT / "demo_data" / "sample_orders.csv"
        with sample.open("rb") as fh:
            up = client.post("/api/import/upload", headers=headers, files={"file": (sample.name, fh, "text/csv")})
        up.raise_for_status()
        fid = up.json()["file_id"]
        sheet = client.get(f"/api/import/files/{fid}/sheets", headers=headers).json()["sheets"][0]
        sug = client.post("/api/import/suggest", headers=headers, json={"file_id": fid, "dataset_type": "sales_orders", "sheet_name": sheet}).json()
        mapping = sug["suggested_mapping"]
        val = client.post("/api/import/validate", headers=headers, json={"file_id": fid, "dataset_type": "sales_orders", "sheet_name": sheet, "mapping": mapping}).json()
        if not val.get("valid"):
            raise SystemExit(f"mapping invalid: {val}")
        commit = client.post("/api/import/commit", headers=headers, json={
            "file_id": fid, "dataset_type": "sales_orders", "sheet_name": sheet,
            "mapping": mapping, "is_simulated": True,
        })
        commit.raise_for_status()
        import_task = wait_task(client, headers, commit.json()["task"]["id"])
        print("[4/8] CSV imported:", {k: import_task["result"].get(k) for k in ("total_rows", "inserted_rows", "updated_rows", "error_count")})

        mrp = client.post("/api/mrp/run", headers=headers, json={"as_of": "2026-12-23", "horizon_weeks": 8})
        mrp.raise_for_status()
        wait_task(client, headers, mrp.json()["task"]["id"])
        run = client.get("/api/mrp/latest", headers=headers).json()["run"]
        s = run["result"]["summary"]
        print("[5/8] MRP summary:", {
            "window": f"{s['window_start']}~{s['window_end']}",
            "shortage_materials": s["shortage_material_count"],
            "shortage_rows": s["shortage_row_count"],
            "bom_missing": s["bom_missing_count"],
            "missing_params": s["missing_parameter_row_count"],
        })
        alerts = client.get("/api/alerts", headers=headers).json()
        print("[6/8] alerts:", alerts["total"], alerts["counts_by_type"])

        rep = client.post("/api/reports", headers=headers, json={"report_type": "daily", "anchor_date": "2026-12-23"})
        rep.raise_for_status()
        rep_task = wait_task(client, headers, rep.json()["task"]["id"])
        report_id = rep.json()["report"]["id"]
        detail = client.get(f"/api/reports/{report_id}", headers=headers).json()
        print("[7/8] report generated:", detail["title"], detail["file_name"], detail["file_size"], "bytes")

        preview = client.post("/api/email/preview", headers=headers, json={"report_id": report_id, "recipients": ["demo@example.com"]})
        preview.raise_for_status()
        print("       email preview mode:", preview.json()["mode"], "subject:", preview.json()["subject"])
        send = client.post("/api/email/send", headers=headers, json={"report_id": report_id, "recipients": ["demo@example.com"]})
        send.raise_for_status()
        send_task = wait_task(client, headers, send.json()["task"]["id"])
        print("       email dry-run task:", send_task["status"], "log_id:", send.json()["email_log"]["id"])

        job = client.post("/api/jobs", headers=headers, json={
            "name": "端到端演示日报", "job_type": "report_generate", "report_type": "daily",
            "schedule_type": "daily", "time_of_day": "08:00",
        }).json()["job"]
        run_job = client.post(f"/api/jobs/{job['id']}/run", headers=headers)
        run_job.raise_for_status()
        wait_task(client, headers, run_job.json()["task"]["id"])
        if not args.keep_data:
            client.delete(f"/api/jobs/{job['id']}", headers=headers)
        ext = client.get("/api/external/data", headers=headers).json()
        print("[8/8] scheduled job ran; external data points:", ext["total_points"])
        print("E2E demo complete. Open the UI:", base)
    return 0


if __name__ == "__main__":
    sys.exit(main())
