"""Task executor adapters registered with the background task queue."""
from __future__ import annotations

from .. import db
from ..util import dumps, now_iso
from . import tasks as task_service


def etl_import_executor(conn, task_id: int, params: dict, log_fn) -> dict:
    from .etl import process_import_task
    from .alerts import compute_alerts
    batch_id = params.get("batch_id")
    try:
        result = process_import_task(conn, task_id, params, log_fn)
        try:
            conn.commit()
            ar = compute_alerts(conn, persist=True)
            result["alerts_refreshed"] = ar["total"]
            log_fn(f"已根据最新导入数据刷新异常预警，共 {ar['total']} 条")
        except Exception as e:
            log_fn(f"导入成功，但自动刷新预警失败（可手动刷新）：{e}", "warning")
        return result
    except Exception as e:
        try:
            db.execute(
                "UPDATE import_batches SET status='failed', error=?, completed_at=? WHERE id=?",
                (str(e)[:500], now_iso(), batch_id),
            ) if _has_batch_error_col() else db.execute(
                "UPDATE import_batches SET status='failed', completed_at=? WHERE id=?",
                (now_iso(), batch_id),
            )
        except Exception:
            pass
        raise


def _has_batch_error_col() -> bool:
    try:
        cols = [r["name"] for r in db.query_all("PRAGMA table_info(import_batches)")]
        return "error" in cols
    except Exception:
        return False


def mrp_compute_executor(conn, task_id: int, params: dict, log_fn) -> dict:
    from .mrp import compute_mrp, save_mrp_run
    from .alerts import compute_alerts
    run_id = params.get("run_id")
    try:
        db.execute("UPDATE mrp_runs SET status='running', task_id=COALESCE(task_id, ?) WHERE id=?", (task_id, run_id))
        log_fn(f"开始计算 MRP：as_of={params.get('as_of')}，计划期 {params.get('horizon_weeks', 8)} 周")
        result = compute_mrp(
            conn, as_of=params.get("as_of"), horizon_weeks=params.get("horizon_weeks", 8),
            factory=params.get("factory"), material=params.get("material"),
        )
        save_mrp_run(
            conn, as_of=result["as_of"], horizon_weeks=result["horizon_weeks"],
            filters=result.get("filters") or {}, result=result, run_id=run_id,
        )
        conn.execute("UPDATE mrp_runs SET task_id=? WHERE id=?", (task_id, run_id))
        conn.commit()
        s = result["summary"]
        log_fn(f"MRP 计算完成：涉及 {s['material_factory_count']} 个工厂物料组合，短缺物料 {s['shortage_material_count']} 项，需加急行 {s['expedite_row_count']}，BOM 缺失 {s['bom_missing_count']} 项")
        try:
            ar = compute_alerts(conn, as_of=result["as_of"], mrp_result=result, persist=True)
            log_fn(f"已刷新异常预警：{ar['total']} 条")
            alerts_total = ar["total"]
        except Exception as e:
            log_fn(f"MRP 已完成，但刷新预警失败：{e}", "warning")
            alerts_total = None
        return {
            "run_id": run_id, "summary": s, "alerts_total": alerts_total,
            "result_ref": f"mrp_runs:{run_id}",
        }
    except Exception as e:
        try:
            db.execute("UPDATE mrp_runs SET status='failed', error=?, completed_at=? WHERE id=?", (str(e)[:500], now_iso(), run_id))
        except Exception:
            pass
        raise


def report_generate_executor(conn, task_id: int, params: dict, log_fn) -> dict:
    from .reports import run_report_generation
    report_id = params.get("report_id")
    log_fn(f"开始生成报表 #{report_id}")
    try:
        res = run_report_generation(conn, report_id)
        log_fn(f"报表生成成功：{res.get('file_name')}（{res.get('file_size')} 字节）")
        res["result_ref"] = f"reports:{report_id}"
        return res
    except Exception as e:
        log_fn(f"报表生成失败：{e}", "error")
        raise


def email_send_executor(conn, task_id: int, params: dict, log_fn) -> dict:
    from .email_service import email_send_task
    res = email_send_task(task_id, params)
    res["result_ref"] = f"email_logs:{params.get('email_log_id')}"
    return res


def scheduled_job_executor(conn, task_id: int, params: dict, log_fn) -> dict:
    from .scheduler import scheduled_job_task
    return scheduled_job_task(task_id, params)


def external_fetch_executor(conn, task_id: int, params: dict, log_fn) -> dict:
    from .external import refresh_external
    log_fn("开始抓取世界银行公开行业指标")
    try:
        res = refresh_external(conn)
        log_fn(f"外部数据抓取成功：共 {res.get('fetched_points')} 条数据点")
        return res
    except Exception as e:
        log_fn(str(e), "error")
        raise


def demo_seed_executor(conn, task_id: int, params: dict, log_fn) -> dict:
    from .demo_data import seed_demo_data
    from ..util import parse_date
    as_of = parse_date(params.get("as_of")) or None
    log_fn("开始生成并写入模拟演示数据（仅替换 is_simulated=1 的模拟业务数据、模拟环境预警/报表/MRP，保留手动上传数据）")
    try:
        res = seed_demo_data(conn, as_of=as_of)
        c = res["summary"]
        log_fn(
            "演示数据加载完成：工厂 {factories}、仓库 {warehouses}、产品 {products}、物料 {materials}、"
            "订单 {sales_orders}、生产计划 {production_plans}、BOM {bom_lines}、库存快照 {inventory_snapshots}、采购行 {purchase_orders}；"
            "已刷新 {alerts_created} 条预警".format(**c, alerts_created=res.get("alerts_created", 0))
        )
        res["result_ref"] = "demo_meta"
        return res
    except Exception as e:
        log_fn(f"演示数据加载失败：{e}", "error")
        raise


def register_all() -> None:
    mapping = {
        "etl_import": etl_import_executor,
        "mrp_compute": mrp_compute_executor,
        "report_generate": report_generate_executor,
        "email_send": email_send_executor,
        "scheduled_job": scheduled_job_executor,
        "external_fetch": external_fetch_executor,
        "demo_seed": demo_seed_executor,
    }
    for k, fn in mapping.items():
        task_service.register_executor(k, fn)
