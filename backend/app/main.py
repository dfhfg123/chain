"""FastAPI application entrypoint for the supply-chain analytics platform."""
from __future__ import annotations

import json
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import auth, config, db
from .services import alerts as alerts_service
from .services import data_env
from .services import analytics, demo_data, email_service, etl, executors, external, mrp, reports, scheduler, system, tasks
from .util import dumps, loads, now_iso, parse_date, today

APP_VERSION = system.APP_VERSION


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    executors.register_all()
    tasks.fail_interrupted_tasks()
    scheduler.start_scheduler()
    yield
    scheduler.stop_scheduler()


app = FastAPI(
    title="供应链运营数据自动化分析平台",
    description="通用制造业供应链运营数据自动化分析平台 API（PRD v4 核心功能版）",
    version=APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(ValueError)
async def handle_value_error(request: Request, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(RuntimeError)
async def handle_runtime_error(request: Request, exc: RuntimeError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


def _filters_from_request(request: Request) -> dict:
    keys = ["date_from", "date_to", "as_of", "factory", "warehouse", "product", "material", "customer", "supplier"]
    out = {}
    for k in keys:
        v = request.query_params.get(k)
        if v not in (None, ""):
            out[k] = v
    return out


def _check_idempotent_task(key: str | None) -> dict | None:
    if not key:
        return None
    return db.query_one(
        "SELECT * FROM tasks WHERE idempotency_key=? AND status IN ('pending','running','success') ORDER BY id DESC LIMIT 1",
        (key,),
    )


def _task_shape(task: dict) -> dict:
    if not task:
        return task
    task = dict(task)
    if "params_json" in task:
        task["params"] = loads(task.pop("params_json"), {})
    if "result_json" in task:
        task["result"] = loads(task.pop("result_json"), None)
    return task


# ---------------------------------------------------------------------------
# Health & auth
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health():
    db_ok = False
    simulated = None
    try:
        with db.connect() as conn:
            conn.execute("SELECT 1").fetchone()
            simulated = analytics.is_simulated_data(conn)
        db_ok = True
    except Exception:
        db_ok = False
    return {"status": "ok" if db_ok else "degraded", "version": APP_VERSION, "db": "ok" if db_ok else "error", "time": now_iso(), "is_simulated": simulated}


@app.post("/api/auth/login")
def login(response: Response, payload: dict = Body(...)):
    password = str(payload.get("password") or "")
    if not auth.verify_password(password):
        raise HTTPException(status_code=401, detail="密码错误，请重试")
    token, exp = auth.create_session_token()
    response.set_cookie(
        key=auth.COOKIE_NAME, value=token, httponly=True, samesite="lax",
        max_age=auth.TOKEN_TTL_SECONDS, path="/",
    )
    me = auth.auth_me_payload()
    me["ok"] = True
    me["token"] = token
    me["expires_at"] = datetime.fromtimestamp(exp).isoformat()
    return me


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def me(request: Request):
    token = auth.token_from_request(request)
    payload = auth.verify_session_token(token)
    if not payload:
        return {"authenticated": False, "login_hint": "本地演示默认密码 admin123，可通过环境变量 APP_ADMIN_PASSWORD 修改" if auth.is_default_password() else None}
    return auth.auth_me_payload()


# ---------------------------------------------------------------------------
# Meta / options
# ---------------------------------------------------------------------------
@app.get("/api/meta/datasets", dependencies=[Depends(auth.require_auth)])
def datasets_meta():
    with db.connect() as conn:
        units = [dict(r) for r in conn.execute("SELECT code, name FROM units ORDER BY code").fetchall()]
        conversions = [dict(r) for r in conn.execute("SELECT from_unit, to_unit, factor FROM unit_conversions ORDER BY from_unit, to_unit").fetchall()]
    return {"datasets": etl.datasets_meta(), "units": units, "unit_conversions": conversions}


@app.get("/api/meta/filter-options", dependencies=[Depends(auth.require_auth)])
def filter_options():
    opts = analytics.filter_options()
    with db.connect() as conn:
        mode = data_env.get_mode(conn)
        meta = {
            "data_updated_at": analytics.data_updated_at(conn),
            "is_simulated": analytics.is_simulated_data(conn),
            "data_mode": mode,
            "data_mode_label": data_env.MODE_META[mode]["label"],
            "today": today().isoformat(),
            "timezone": config.timezone_name(),
            "demo_meta": {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM demo_meta").fetchall()},
        }
    return {"options": opts, "meta": meta}


@app.get("/api/data-environment", dependencies=[Depends(auth.require_auth)])
def get_data_environment():
    with db.connect() as conn:
        return data_env.environment_payload(conn)


@app.put("/api/data-environment", dependencies=[Depends(auth.require_auth)])
def put_data_environment(payload: dict = Body(...)):
    mode = str(payload.get("mode") or "").strip()
    if mode not in data_env.MODE_META:
        raise HTTPException(status_code=400, detail="数据环境仅支持 simulated / manual / external")
    with db.connect() as conn:
        data_env.set_mode(mode, conn)
    with db.connect() as conn:
        res = data_env.environment_payload(conn)
    res["switched"] = True
    return res


# ---------------------------------------------------------------------------
# Dashboard & analytics
# ---------------------------------------------------------------------------
@app.get("/api/dashboard/overview", dependencies=[Depends(auth.require_auth)])
def dashboard_overview(request: Request):
    filters = _filters_from_request(request)
    hw = request.query_params.get("horizon_weeks")
    if hw:
        try:
            filters["horizon_weeks"] = int(hw)
        except Exception:
            pass
    return analytics.overview(filters)


@app.get("/api/orders/analysis", dependencies=[Depends(auth.require_auth)])
def orders_analysis(request: Request):
    return analytics.orders_analysis(_filters_from_request(request))


@app.get("/api/orders/details", dependencies=[Depends(auth.require_auth)])
def orders_details(request: Request):
    q = request.query_params
    try:
        page = int(q.get("page") or 1)
        page_size = int(q.get("page_size") or 20)
    except Exception:
        raise HTTPException(status_code=400, detail="分页参数必须为整数")
    return analytics.orders_details_page(
        _filters_from_request(request), page=page, page_size=page_size,
        sort=q.get("sort") or "order_date", order=q.get("order") or "desc", search=q.get("search") or "",
    )


@app.get("/api/production/analysis", dependencies=[Depends(auth.require_auth)])
def production_analysis(request: Request):
    return analytics.production_analysis(_filters_from_request(request))


@app.get("/api/inventory/analysis", dependencies=[Depends(auth.require_auth)])
def inventory_analysis(request: Request):
    return analytics.inventory_analysis(_filters_from_request(request))


@app.get("/api/purchase/analysis", dependencies=[Depends(auth.require_auth)])
def purchase_analysis(request: Request):
    return analytics.purchase_analysis(_filters_from_request(request))


@app.get("/api/supplier/analysis", dependencies=[Depends(auth.require_auth)])
def supplier_analysis(request: Request):
    return analytics.supplier_analysis(_filters_from_request(request))


# ---------------------------------------------------------------------------
# MRP
# ---------------------------------------------------------------------------
@app.post("/api/mrp/run", dependencies=[Depends(auth.require_auth)])
def mrp_run(payload: dict | None = Body(default=None)):
    payload = payload or {}
    if data_env.get_mode() == data_env.MODE_EXTERNAL:
        raise HTTPException(status_code=400, detail="当前为外部真实数据环境，没有内部运营事实数据；请切换到模拟数据或手动上传数据环境后再运行 MRP")
    as_of_date = parse_date(payload.get("as_of")) or today()
    try:
        horizon = int(payload.get("horizon_weeks") or 8)
    except Exception:
        raise HTTPException(status_code=400, detail="计划周数必须为 1-52 的整数")
    if horizon < 1 or horizon > 52:
        raise HTTPException(status_code=400, detail="计划周数必须为 1-52 的整数")
    factory = (payload.get("factory") or "").strip() or None
    material = (payload.get("material") or "").strip() or None
    idem = payload.get("idempotency_key")
    existing = _check_idempotent_task(idem)
    if existing:
        params = loads(existing.get("params_json"), {})
        run = db.query_one("SELECT * FROM mrp_runs WHERE id=?", (params.get("run_id"),)) if params.get("run_id") else None
        if run:
            run["filters"] = loads(run.pop("filters_json"), {})
            run["summary"] = loads(run.pop("summary_json"), None)
        return {"run": run, "task": _task_shape(existing), "idempotent_reused": True}
    ts = now_iso()
    with db.connect() as conn:
        run_mode = data_env.get_mode(conn)
        cur = conn.execute(
            """INSERT INTO mrp_runs(as_of, horizon_weeks, filters_json, status, data_env, created_at)
               VALUES(?, ?, ?, 'pending', ?, ?)""",
            (as_of_date.isoformat(), horizon, dumps({"factory": factory, "material": material}), run_mode, ts),
        )
        run_id = cur.lastrowid
    task = tasks.submit(
        "mrp_compute", f"MRP 计算（{as_of_date.isoformat()}，{horizon} 周）",
        params={"run_id": run_id, "as_of": as_of_date.isoformat(), "horizon_weeks": horizon, "factory": factory, "material": material},
        idempotency_key=idem, result_ref=f"mrp_runs:{run_id}",
    )
    db.execute("UPDATE mrp_runs SET task_id=? WHERE id=?", (task["id"], run_id))
    run = db.query_one("SELECT * FROM mrp_runs WHERE id=?", (run_id,))
    run["filters"] = loads(run.pop("filters_json"), {})
    run["summary"] = loads(run.pop("summary_json"), None)
    return {"run": run, "task": _task_shape(task), "idempotent_reused": False}


@app.get("/api/mrp/runs", dependencies=[Depends(auth.require_auth)])
def mrp_runs(limit: int = Query(default=20, ge=1, le=200)):
    return {"runs": mrp.list_mrp_runs(limit)}


@app.get("/api/mrp/latest", dependencies=[Depends(auth.require_auth)])
def mrp_latest():
    mode = data_env.get_mode()
    if mode == data_env.MODE_EXTERNAL:
        return {"run": None, "latest_run": None}
    latest = db.query_one("SELECT * FROM mrp_runs WHERE data_env=? ORDER BY id DESC LIMIT 1", (mode,))
    success = db.query_one("SELECT * FROM mrp_runs WHERE data_env=? AND status='success' ORDER BY id DESC LIMIT 1", (mode,))
    def shape(row, with_result=False):
        if not row:
            return None
        row = dict(row)
        row["filters"] = loads(row.pop("filters_json", None), {})
        row["summary"] = loads(row.pop("summary_json", None), None)
        if with_result:
            row["result"] = loads(row.pop("result_json", None), None)
        else:
            row.pop("result_json", None)
        return row
    return {"run": shape(success, with_result=True), "latest_run": shape(latest)}


@app.get("/api/mrp/runs/{run_id}", dependencies=[Depends(auth.require_auth)])
def mrp_run_detail(run_id: int):
    row = db.query_one("SELECT * FROM mrp_runs WHERE id=?", (run_id,))
    if not row:
        raise HTTPException(status_code=404, detail="MRP 运行记录不存在")
    row["filters"] = loads(row.pop("filters_json", None), {})
    row["summary"] = loads(row.pop("summary_json", None), None)
    row["result"] = loads(row.pop("result_json", None), None)
    return row


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------
@app.get("/api/alerts", dependencies=[Depends(auth.require_auth)])
def get_alerts(alert_type: str | None = None, status: str | None = None):
    items = alerts_service.list_alerts(alert_type=alert_type, status=status)
    counts = {t: 0 for t in alerts_service.ALERT_TYPES}
    status_counts: dict[str, int] = {}
    for a in items:
        counts[a["alert_type"]] = counts.get(a["alert_type"], 0) + 1
        status_counts[a["status"]] = status_counts.get(a["status"], 0) + 1
    with db.connect() as conn:
        mode = data_env.get_mode(conn)
        meta = {
            "is_simulated": analytics.is_simulated_data(conn),
            "data_updated_at": analytics.data_updated_at(conn),
            "data_mode": mode,
            "data_mode_label": data_env.MODE_META[mode]["label"],
        }
    return {
        "alerts": items, "total": len(items), "counts_by_type": counts,
        "status_counts": status_counts, "type_labels": alerts_service.TYPE_LABELS, "meta": meta,
    }


@app.post("/api/alerts/refresh", dependencies=[Depends(auth.require_auth)])
def refresh_alerts(payload: dict | None = Body(default=None)):
    payload = payload or {}
    with db.connect() as conn:
        result = alerts_service.compute_alerts(conn, as_of=payload.get("as_of"), persist=True)
    return result


@app.patch("/api/alerts/{alert_id}", dependencies=[Depends(auth.require_auth)])
def patch_alert(alert_id: int, payload: dict = Body(...)):
    status = payload.get("status")
    try:
        row = alerts_service.update_alert_status(alert_id, status)
    except ValueError as e:
        if "不存在" in str(e):
            raise HTTPException(status_code=404, detail=str(e))
        raise
    row["entity"] = loads(row.pop("entity_json", None), {})
    row["details"] = loads(row.pop("details_json", None), {})
    return {"alert": row}


# ---------------------------------------------------------------------------
# Data import (upload -> sheets -> preview -> mapping -> validate -> commit)
# ---------------------------------------------------------------------------
@app.post("/api/import/upload", dependencies=[Depends(auth.require_auth)])
async def import_upload(file: UploadFile = File(...)):
    filename = file.filename or "upload"
    ext = Path(filename).suffix.lower()
    if ext not in (".csv", ".xlsx"):
        raise HTTPException(status_code=400, detail="仅支持 CSV 与 XLSX 文件")
    content = await file.read()
    max_bytes = config.max_upload_mb() * 1024 * 1024
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(content) > max_bytes:
        raise HTTPException(status_code=400, detail=f"文件超过大小限制（{config.max_upload_mb()} MB）")
    meta = etl.save_upload(filename, content)
    return {
        "file_id": meta["file_id"], "filename": meta["filename"], "ext": meta["ext"],
        "size": meta["size"], "uploaded_at": meta["uploaded_at"],
    }


@app.get("/api/import/files/{file_id}/sheets", dependencies=[Depends(auth.require_auth)])
def import_sheets(file_id: str):
    return {"file_id": file_id, "sheets": etl.list_sheets(file_id)}


@app.get("/api/import/files/{file_id}/preview", dependencies=[Depends(auth.require_auth)])
def import_preview(file_id: str, sheet_name: str | None = None, sample_limit: int = Query(default=50, ge=1, le=200)):
    return etl.preview_file(file_id, sheet_name=sheet_name, sample_limit=sample_limit)


@app.post("/api/import/suggest", dependencies=[Depends(auth.require_auth)])
def import_suggest(payload: dict = Body(...)):
    file_id = payload.get("file_id")
    dataset_type = payload.get("dataset_type")
    sheet_name = payload.get("sheet_name")
    if not file_id or not dataset_type:
        raise HTTPException(status_code=400, detail="缺少 file_id 或 dataset_type")
    preview = etl.preview_file(file_id, sheet_name=sheet_name)
    columns = [c["name"] for c in preview["columns"]]
    mapping = etl.suggest_mapping(dataset_type, columns)
    dataset = etl.DATASETS.get(dataset_type)
    if not dataset:
        raise HTTPException(status_code=400, detail="未知数据集类型")
    validation = etl.validate_mapping(dataset_type, mapping, columns)
    return {
        "preview": preview, "dataset": dataset, "suggested_mapping": mapping,
        "validation": validation, "mapping": mapping,
    }


@app.post("/api/import/validate", dependencies=[Depends(auth.require_auth)])
def import_validate(payload: dict = Body(...)):
    file_id = payload.get("file_id")
    dataset_type = payload.get("dataset_type")
    sheet_name = payload.get("sheet_name")
    mapping = payload.get("mapping") or {}
    if not file_id or not dataset_type:
        raise HTTPException(status_code=400, detail="缺少 file_id 或 dataset_type")
    preview = etl.preview_file(file_id, sheet_name=sheet_name)
    columns = [c["name"] for c in preview["columns"]]
    result = etl.validate_mapping(dataset_type, mapping, columns)
    return result


@app.post("/api/import/commit", dependencies=[Depends(auth.require_auth)])
def import_commit(payload: dict = Body(...)):
    file_id = payload.get("file_id")
    dataset_type = payload.get("dataset_type")
    sheet_name = payload.get("sheet_name")
    mapping = payload.get("mapping") or {}
    if not file_id or not dataset_type:
        raise HTTPException(status_code=400, detail="缺少 file_id 或 dataset_type")
    if dataset_type not in etl.DATASETS:
        raise HTTPException(status_code=400, detail="未知数据集类型")
    meta = etl.get_upload_meta(file_id)
    preview = etl.preview_file(file_id, sheet_name=sheet_name)
    columns = [c["name"] for c in preview["columns"]]
    val = etl.validate_mapping(dataset_type, mapping, columns)
    if not val["valid"]:
        raise HTTPException(status_code=400, detail="字段映射无效：" + "；".join(val["missing"] + val["invalid_columns"]))
    idem = payload.get("idempotency_key")
    existing = _check_idempotent_task(idem)
    if existing:
        params = loads(existing.get("params_json"), {})
        batch = db.query_one("SELECT * FROM import_batches WHERE id=?", (params.get("batch_id"),))
        if batch:
            batch = _shape_batch(batch)
        return {"batch": batch, "task": _task_shape(existing), "idempotent_reused": True}
    ts = now_iso()
    sheet_used = preview.get("sheet_name")
    import_simulated = bool(payload.get("is_simulated"))
    with db.connect() as conn:
        cur = conn.execute(
            """INSERT INTO import_batches(dataset_type, filename, sheet_name, mapping_json, status, task_id,
               created_at, total_rows, is_simulated)
               VALUES(?, ?, ?, ?, 'pending', NULL, ?, ?, ?)""",
            (dataset_type, meta["filename"], sheet_used, dumps(mapping), ts, preview.get("row_count", 0), 1 if import_simulated else 0),
        )
        batch_id = cur.lastrowid
        # 数据环境切换放在 ETL 任务真正写入成功后（见 etl.process_import_task），
        # 全部行报错时不再把用户切到空的「手动上传数据」环境。
    params = {
        "batch_id": batch_id, "file_id": file_id, "sheet_name": sheet_used,
        "dataset_type": dataset_type, "mapping": mapping,
        "is_simulated": import_simulated,
    }
    task = tasks.submit(
        "etl_import", f"导入 {etl.DATASETS[dataset_type]['label']}：{meta['filename']}",
        params=params, idempotency_key=idem, result_ref=f"import_batch:{batch_id}",
    )
    db.execute("UPDATE import_batches SET task_id=? WHERE id=?", (task["id"], batch_id))
    batch = db.query_one("SELECT * FROM import_batches WHERE id=?", (batch_id,))
    return {"batch": _shape_batch(batch), "task": _task_shape(task), "idempotent_reused": False}


def _shape_batch(row: dict) -> dict:
    row = dict(row)
    row["mapping"] = loads(row.pop("mapping_json", None), {})
    row["warnings"] = loads(row.pop("warnings_json", None), [])
    row["errors"] = loads(row.pop("errors_json", None), [])
    return row


@app.get("/api/import/batches", dependencies=[Depends(auth.require_auth)])
def import_batches(limit: int = Query(default=50, ge=1, le=200)):
    mode = data_env.get_mode()
    if mode == data_env.MODE_EXTERNAL:
        return {"batches": []}
    flag = 1 if mode == data_env.MODE_SIMULATED else 0
    rows = db.query_all(
        "SELECT * FROM import_batches WHERE is_simulated=? ORDER BY id DESC LIMIT ?",
        (flag, limit),
    )
    return {"batches": [_shape_batch(r) for r in rows]}


@app.get("/api/import/batches/{batch_id}", dependencies=[Depends(auth.require_auth)])
def import_batch_detail(batch_id: int):
    row = db.query_one("SELECT * FROM import_batches WHERE id=?", (batch_id,))
    if not row:
        raise HTTPException(status_code=404, detail="导入批次不存在")
    return _shape_batch(row)


@app.delete("/api/import/manual-data", dependencies=[Depends(auth.require_auth)])
def clear_manual_data():
    """清除所有手动上传的数据（is_simulated=0）及手动环境派生结果，并切回模拟数据环境。"""
    with db.connect() as conn:
        res = data_env.clear_manual_data(conn)
    with db.connect() as conn:
        res["environment"] = data_env.environment_payload(conn)
    return res


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------
@app.post("/api/reports", dependencies=[Depends(auth.require_auth)])
def create_report(payload: dict = Body(...)):
    if data_env.get_mode() == data_env.MODE_EXTERNAL:
        raise HTTPException(status_code=400, detail="当前为外部真实数据环境，不支持生成内部运营报表；请切换到模拟数据或手动上传数据环境")
    report_type = payload.get("report_type")
    if report_type not in reports.REPORT_TYPES:
        raise HTTPException(status_code=400, detail="报表类型仅支持 daily / weekly / monthly")
    anchor = parse_date(payload.get("anchor_date")) if payload.get("anchor_date") else today()
    if payload.get("anchor_date") and not anchor:
        raise HTTPException(status_code=400, detail="报表日期格式无效")
    filters = payload.get("filters") or {}
    if not isinstance(filters, dict):
        raise HTTPException(status_code=400, detail="筛选条件格式不正确")
    idem = payload.get("idempotency_key")
    existing = _check_idempotent_task(idem)
    if existing:
        params = loads(existing.get("params_json"), {})
        report = db.query_one("SELECT * FROM reports WHERE id=?", (params.get("report_id"),))
        if report:
            return {"report": _shape_report(report), "task": _task_shape(existing), "idempotent_reused": True}
    with db.connect() as conn:
        report = reports.create_report_record(conn, report_type, anchor, filters, created_by="user")
    task = tasks.submit(
        "report_generate", f"生成{reports.REPORT_TYPES[report_type]}：{report.get('period_label')}",
        params={"report_id": report["id"], "report_type": report_type},
        idempotency_key=idem, result_ref=f"reports:{report['id']}",
    )
    db.execute("UPDATE reports SET task_id=? WHERE id=?", (task["id"], report["id"]))
    report = db.query_one("SELECT * FROM reports WHERE id=?", (report["id"],))
    return {"report": _shape_report(report), "task": _task_shape(task), "idempotent_reused": False}


def _shape_report(row: dict) -> dict:
    row = dict(row)
    row["filters"] = loads(row.pop("filters_json", None), {})
    row["summary"] = loads(row.pop("summary_json", None), None)
    return row


@app.get("/api/reports", dependencies=[Depends(auth.require_auth)])
def list_reports(limit: int = Query(default=100, ge=1, le=500)):
    rows = reports.list_reports(limit)
    return {"reports": rows}


@app.get("/api/reports/{report_id}", dependencies=[Depends(auth.require_auth)])
def report_detail(report_id: int):
    row = db.query_one("SELECT * FROM reports WHERE id=?", (report_id,))
    if not row:
        raise HTTPException(status_code=404, detail="报表不存在")
    return _shape_report(row)


@app.get("/api/reports/{report_id}/download", dependencies=[Depends(auth.require_auth)])
def report_download(report_id: int):
    row = db.query_one("SELECT * FROM reports WHERE id=?", (report_id,))
    if not row:
        raise HTTPException(status_code=404, detail="报表不存在")
    if row["status"] != "success" or not row.get("file_path"):
        raise HTTPException(status_code=400, detail="报表尚未生成成功，无法下载")
    path = Path(row["file_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="报表文件不存在，请重新生成")
    return FileResponse(
        path=str(path), filename=row.get("file_name") or path.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.post("/api/reports/{report_id}/retry", dependencies=[Depends(auth.require_auth)])
def report_retry(report_id: int):
    row = db.query_one("SELECT * FROM reports WHERE id=?", (report_id,))
    if not row:
        raise HTTPException(status_code=404, detail="报表不存在")
    if row["status"] == "success":
        raise HTTPException(status_code=400, detail="报表已生成成功，无需重试")
    if row["status"] in ("pending", "generating"):
        raise HTTPException(status_code=400, detail="报表正在生成中")
    db.execute("UPDATE reports SET status='pending', error=NULL, updated_at=? WHERE id=?", (now_iso(), report_id))
    task = tasks.submit(
        "report_generate", f"重新生成{reports.REPORT_TYPES.get(row['report_type'], '')}报表 #{report_id}",
        params={"report_id": report_id, "report_type": row["report_type"]},
        idempotency_key=None, result_ref=f"reports:{report_id}",
    )
    db.execute("UPDATE reports SET task_id=? WHERE id=?", (task["id"], report_id))
    return {"report": _shape_report(db.query_one("SELECT * FROM reports WHERE id=?", (report_id,))), "task": _task_shape(task)}


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------
@app.get("/api/email/config", dependencies=[Depends(auth.require_auth)])
def email_config_get():
    return email_service.get_email_config()


@app.put("/api/email/config", dependencies=[Depends(auth.require_auth)])
def email_config_put(payload: dict = Body(...)):
    if "dry_run" in payload and payload["dry_run"] is False:
        # allow turning off dry_run but real_send_enabled also must be explicitly true
        pass
    return email_service.update_email_config(payload)


@app.post("/api/email/auth/url", dependencies=[Depends(auth.require_auth)])
def email_auth_url():
    return email_service.build_auth_url()


@app.get("/api/email/auth/callback")
def email_auth_callback(code: str | None = None, state: str | None = None, error: str | None = None, error_description: str | None = None):
    try:
        res = email_service.handle_oauth_callback(code, state, error or error_description)
        target = f"{config.public_base_url()}/?email=connected&account={res.get('account_email') or ''}"
        return HTMLResponse(
            f"<html><body><h3>Outlook 授权成功</h3><p>已连接账号：{res.get('account_email') or ''}</p>"
            f"<p><a href=\"{target}\">返回平台</a></p><script>window.location.replace({json.dumps(target)});</script></body></html>"
        )
    except Exception as e:
        msg = str(e)
        safe_msg = msg.replace('"', "'").replace("<", "").replace(">", "")
        html = (
            f"<html><body><h3>Outlook 授权失败</h3><p>{safe_msg}</p>"
            f"<p><a href=\"/?email=error\">返回平台</a></p></body></html>"
        )
        return HTMLResponse(html, status_code=400)


@app.post("/api/email/disconnect", dependencies=[Depends(auth.require_auth)])
def email_disconnect():
    return email_service.disconnect_email()


@app.post("/api/email/test-connection", dependencies=[Depends(auth.require_auth)])
def email_test_connection():
    return email_service.test_email_connection()


@app.post("/api/email/preview", dependencies=[Depends(auth.require_auth)])
def email_preview(payload: dict = Body(...)):
    return email_service.preview_email(payload)


@app.post("/api/email/send", dependencies=[Depends(auth.require_auth)])
def email_send(payload: dict = Body(...)):
    return email_service.create_email_send(payload)


@app.get("/api/email/logs", dependencies=[Depends(auth.require_auth)])
def email_logs(limit: int = Query(default=100, ge=1, le=300)):
    return {"logs": email_service.list_email_logs(limit)}


@app.post("/api/email/logs/{log_id}/retry", dependencies=[Depends(auth.require_auth)])
def email_log_retry(log_id: int):
    try:
        return email_service.retry_send_log(log_id)
    except ValueError as e:
        if "不存在" in str(e):
            raise HTTPException(status_code=404, detail=str(e))
        raise


# ---------------------------------------------------------------------------
# Scheduled jobs
# ---------------------------------------------------------------------------
@app.get("/api/jobs", dependencies=[Depends(auth.require_auth)])
def jobs_list():
    return {"jobs": scheduler.list_jobs(), "scheduler": scheduler.scheduler_status()}


@app.post("/api/jobs", dependencies=[Depends(auth.require_auth)])
def jobs_create(payload: dict = Body(...)):
    return {"job": scheduler.create_job(payload)}


@app.get("/api/jobs/{job_id}", dependencies=[Depends(auth.require_auth)])
def job_detail(job_id: int):
    try:
        return {"job": scheduler.get_job(job_id)}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.put("/api/jobs/{job_id}", dependencies=[Depends(auth.require_auth)])
def job_update(job_id: int, payload: dict = Body(...)):
    try:
        return {"job": scheduler.update_job(job_id, payload)}
    except ValueError as e:
        if "不存在" in str(e):
            raise HTTPException(status_code=404, detail=str(e))
        raise


@app.delete("/api/jobs/{job_id}", dependencies=[Depends(auth.require_auth)])
def job_delete(job_id: int):
    try:
        return scheduler.delete_job(job_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/jobs/{job_id}/run", dependencies=[Depends(auth.require_auth)])
def job_run(job_id: int):
    try:
        return scheduler.run_job_now(job_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------
@app.get("/api/tasks", dependencies=[Depends(auth.require_auth)])
def tasks_list(limit: int = Query(default=100, ge=1, le=300), task_type: str | None = None, status: str | None = None):
    items = tasks.list_tasks(limit=limit, task_type=task_type)
    if status:
        items = [t for t in items if t.get("status") == status]
    return {"tasks": items}


@app.get("/api/tasks/{task_id}", dependencies=[Depends(auth.require_auth)])
def task_detail(task_id: int):
    task = tasks.get_task(task_id, include_logs=True)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@app.post("/api/tasks/{task_id}/retry", dependencies=[Depends(auth.require_auth)])
def task_retry(task_id: int):
    try:
        return {"task": tasks.retry_task(task_id)}
    except ValueError as e:
        if "不存在" in str(e):
            raise HTTPException(status_code=404, detail=str(e))
        raise


# ---------------------------------------------------------------------------
# External data & data sources
# ---------------------------------------------------------------------------
@app.get("/api/data-sources", dependencies=[Depends(auth.require_auth)])
def data_sources_list():
    return {"sources": external.list_data_sources()}


@app.put("/api/data-sources/{code}", dependencies=[Depends(auth.require_auth)])
def data_source_update(code: str, payload: dict = Body(...)):
    try:
        return {"source": external.update_data_source(code, payload), "sources": external.list_data_sources()}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/data-sources/{code}/refresh", dependencies=[Depends(auth.require_auth)])
def data_source_refresh(code: str):
    if code != "world_bank":
        raise HTTPException(status_code=400, detail="该数据源不支持主动抓取")
    task = tasks.submit(
        "external_fetch", "抓取世界银行公开行业指标", params={}, idempotency_key=None,
        result_ref="data_sources:world_bank",
    )
    return {"task": _task_shape(task)}


@app.get("/api/external/data", dependencies=[Depends(auth.require_auth)])
def external_data():
    return external.get_external_data()


# ---------------------------------------------------------------------------
# Demo data & system
# ---------------------------------------------------------------------------
@app.get("/api/demo/status", dependencies=[Depends(auth.require_auth)])
def demo_status():
    with db.connect() as conn:
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM demo_meta").fetchall()}
        counts = {}
        for t in ["factories", "warehouses", "products", "materials", "suppliers", "customers"]:
            counts[t] = conn.execute(f"SELECT COUNT(*) AS c FROM {t}").fetchone()["c"]
        for t in ["sales_orders", "production_plans", "bom_lines", "inventory_snapshots", "purchase_orders"]:
            counts[t] = conn.execute(f"SELECT COUNT(*) AS c FROM {t} WHERE is_simulated=1").fetchone()["c"]
        return {
            "is_simulated": analytics.is_simulated_data(conn),
            "data_mode": data_env.get_mode(conn),
            "demo_meta": meta,
            "counts": counts,
            "data_updated_at": analytics.data_updated_at(conn),
            "note": "模拟演示数据仅用于验证业务流程与交互，不代表真实企业运营结果；加载/重载演示数据不会删除手动上传的业务数据。",
        }


@app.post("/api/demo/seed", dependencies=[Depends(auth.require_auth)])
def demo_seed(payload: dict | None = Body(default=None)):
    payload = payload or {}
    as_of = payload.get("as_of")
    if as_of and not parse_date(as_of):
        raise HTTPException(status_code=400, detail="as_of 日期格式无效")
    idem = payload.get("idempotency_key")
    existing = _check_idempotent_task(idem)
    if existing:
        return {"task": _task_shape(existing), "idempotent_reused": True}
    task = tasks.submit(
        "demo_seed", "加载模拟演示数据",
        params={"as_of": as_of}, idempotency_key=idem, result_ref="demo_meta",
    )
    return {"task": _task_shape(task), "idempotent_reused": False}


@app.get("/api/system/status", dependencies=[Depends(auth.require_auth)])
def system_status():
    return system.system_status()


# ---------------------------------------------------------------------------
# Static frontend (built assets)
# ---------------------------------------------------------------------------
FRONTEND_DIST = Path(config.ROOT_DIR) / "frontend" / "dist"
if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def serve_frontend(full_path: str):
    if full_path.startswith("api"):
        raise HTTPException(status_code=404, detail="接口不存在")
    index = FRONTEND_DIST / "index.html"
    if not index.exists():
        return JSONResponse({
            "message": "后端 API 服务运行中。前端尚未构建，请在 frontend 目录运行 npm install && npm run build，或使用 Vite 开发服务器。",
            "docs": "/docs",
        })
    candidate = FRONTEND_DIST / full_path
    if full_path and candidate.exists() and candidate.is_file():
        return FileResponse(str(candidate))
    return FileResponse(str(index))

