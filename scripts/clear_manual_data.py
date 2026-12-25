#!/usr/bin/env python3
"""Clear all manually uploaded data (is_simulated=0) from the platform database.

Removes:
  - manual rows from master tables (factories / warehouses / products / materials /
    suppliers / customers) and operational tables (sales_orders / production_plans /
    bom_lines / inventory_snapshots / purchase_orders)
  - manual import batch history (import_batches.is_simulated=0)
  - manual derived results: alerts / mrp_runs / reports with data_env='manual'
    (and the manual report XLSX files under data/reports)
  - switches the data environment back to ``simulated`` if it was ``manual``

Built-in simulated demo data, email config, scheduled jobs and uploaded source
files under data/uploads are untouched.

Usage:
    .venv/bin/python scripts/clear_manual_data.py
    .venv/bin/python scripts/clear_manual_data.py --yes    # skip confirmation
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import config, db  # noqa: E402


def manual_summary() -> dict:
    from app.services import data_env

    with db.connect() as conn:
        counts, total, _ = data_env._env_counts(conn, data_env.MODE_MANUAL)
        return {"mode": data_env.get_mode(conn), "counts": counts, "total_facts": total}


def main() -> int:
    parser = argparse.ArgumentParser(description="清除手动上传的数据并切回模拟数据环境")
    parser.add_argument("--yes", "-y", action="store_true", help="跳过确认")
    args = parser.parse_args()

    from app.services import data_env

    db.init_db()
    summary = manual_summary()
    masters = summary["counts"].get("masters", 0)
    print(f"数据库：{config.db_path()}")
    print(f"当前数据环境：{summary['mode']}")
    print(f"手动上传数据：业务事实 {summary['total_facts']} 行，主数据 {masters} 行")
    if summary["total_facts"] == 0 and masters == 0:
        print("没有需要清除的手动上传数据。")
        if summary["mode"] == data_env.MODE_MANUAL:
            with db.connect() as conn:
                data_env.set_mode(data_env.MODE_SIMULATED, conn)
            print("数据环境已切回 simulated。")
        return 0
    if not args.yes:
        ans = input("确认永久删除以上手动数据？(y/N) ").strip().lower()
        if ans not in ("y", "yes"):
            print("已取消。")
            return 1
    with db.connect() as conn:
        res = data_env.clear_manual_data(conn)
    d = res["deleted"]
    print(
        f"已清除：业务事实 {d['total_facts']} 行，主数据 {d['total_masters']} 行，"
        f"导入批次 {d['import_batches']} 条，预警 {d['alerts']} 条，MRP {d['mrp_runs']} 次，报表 {d['reports']} 份"
    )
    print(f"数据环境：{res['previous_mode']} -> {res['current_mode']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
