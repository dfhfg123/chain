#!/usr/bin/env python3
"""Generate the manual-upload demo dataset (CSV + multi-sheet XLSX).

Outputs to ``demo_data/manual_upload/``:
  - 11 CSV files (one per dataset, UTF-8 with BOM)
  - one XLSX workbook with 11 sheets in recommended import order
  - a README.md with import instructions

The dataset is synthetic and clearly separated from the built-in simulated demo
data by using its own code prefixes (MFG-*, WH-*, FG-*, RM-*, SUP-*, CUS-*).
Dates are anchored on the day the script is executed, so KPIs / MRP / alerts
stay meaningful when the files are imported soon after generation.

Usage:
    .venv/bin/python scripts/gen_manual_demo_dataset.py [--as-of 2026-12-24]
"""
from __future__ import annotations

import argparse
import csv
import random
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.etl import DATASETS  # noqa: E402

OUT_DIR = ROOT / "demo_data" / "manual_upload"

SHEETS = [
    ("factories", "01_工厂"),
    ("warehouses", "02_仓库"),
    ("products", "03_产品"),
    ("materials", "04_物料"),
    ("suppliers", "05_供应商"),
    ("customers", "06_客户"),
    ("bom", "07_BOM"),
    ("sales_orders", "08_销售订单"),
    ("production_plans", "09_生产计划"),
    ("inventory", "10_库存快照"),
    ("purchase_orders", "11_采购订单"),
]


def build_datasets(as_of: date) -> dict[str, list[dict]]:
    rng = random.Random(20261224)
    ws = as_of - timedelta(days=as_of.weekday())

    factories = [
        {"code": "MFG-SZ", "name": "华东制造基地", "location": "苏州"},
        {"code": "MFG-FS", "name": "华南制造基地", "location": "佛山"},
    ]
    warehouses = [
        {"code": "WH-SZ-MAIN", "name": "华东主仓", "factory_code": "MFG-SZ", "shareable": "是"},
        {"code": "WH-SZ-LOCK", "name": "华东隔离仓（不共享）", "factory_code": "MFG-SZ", "shareable": "否"},
        {"code": "WH-FS-MAIN", "name": "华南主仓", "factory_code": "MFG-FS", "shareable": "是"},
        {"code": "WH-FS-HUB", "name": "华南中转仓", "factory_code": "MFG-FS", "shareable": "是"},
    ]
    products = [
        {"code": "FG-1001", "name": "智能泵总成", "category": "流体设备", "unit": "件"},
        {"code": "FG-1002", "name": "控制阀总成", "category": "流体设备", "unit": "件"},
        {"code": "FG-1003", "name": "定制机架", "category": "结构件", "unit": "件"},
        {"code": "FG-1004", "name": "变频控制柜", "category": "电气设备", "unit": "件"},
    ]
    materials = [
        {"code": "RM-2001", "name": "钢材", "category": "金属材料", "unit": "kg", "safety_stock": 900, "lead_time_days": 14},
        {"code": "RM-2002", "name": "驱动电机", "category": "电气件", "unit": "件", "safety_stock": 150, "lead_time_days": 10},
        {"code": "RM-2003", "name": "控制器", "category": "电气件", "unit": "件", "safety_stock": 120, "lead_time_days": 21},
        {"code": "RM-2004", "name": "包装箱", "category": "包装材料", "unit": "件", "safety_stock": 300, "lead_time_days": 5},
        {"code": "RM-2005", "name": "铝合金型材", "category": "金属材料", "unit": "kg", "safety_stock": 450, "lead_time_days": 12},
        {"code": "RM-2006", "name": "紧固件", "category": "标准件", "unit": "件", "safety_stock": 500, "lead_time_days": None},
        {"code": "RM-2007", "name": "密封圈", "category": "密封件", "unit": "件", "safety_stock": None, "lead_time_days": 7},
        {"code": "RM-2008", "name": "线缆组件", "category": "电气件", "unit": "件", "safety_stock": 200, "lead_time_days": 15},
    ]
    suppliers = [
        {"code": "SUP-01", "name": "华东金属材料有限公司", "contact": "张工 0512-55501001"},
        {"code": "SUP-02", "name": "精密电机制造有限公司", "contact": "李工 0512-55501002"},
        {"code": "SUP-03", "name": "智控系统供应商", "contact": "王工 0755-55501003"},
        {"code": "SUP-04", "name": "通用包装紧固件公司", "contact": "赵工 020-55501004"},
        {"code": "SUP-05", "name": "华南线缆科技有限公司", "contact": "陈工 0755-55501005"},
    ]
    customers = [
        {"code": "CUS-01", "name": "华北装备集团"},
        {"code": "CUS-02", "name": "华东自动化科技"},
        {"code": "CUS-03", "name": "南方机械制造"},
        {"code": "CUS-04", "name": "中原重工"},
        {"code": "CUS-05", "name": "西部能源装备"},
        {"code": "CUS-06", "name": "沿海船舶配套"},
    ]

    eff_from = (as_of - timedelta(days=400)).isoformat()
    old_from = (as_of - timedelta(days=720)).isoformat()
    old_to = (as_of - timedelta(days=500)).isoformat()
    bom = [
        # 已失效的历史版本（MRP 应忽略）
        {"product_code": "FG-1001", "material_code": "RM-2001", "qty_per": 3.2, "scrap_rate": 0.03, "effective_from": old_from, "effective_to": old_to, "unit": "kg"},
        {"product_code": "FG-1001", "material_code": "RM-2001", "qty_per": 2.6, "scrap_rate": 0.03, "effective_from": eff_from, "effective_to": None, "unit": "kg"},
        {"product_code": "FG-1001", "material_code": "RM-2002", "qty_per": 1, "scrap_rate": 0.0, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        {"product_code": "FG-1001", "material_code": "RM-2004", "qty_per": 1, "scrap_rate": 0.01, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        {"product_code": "FG-1001", "material_code": "RM-2007", "qty_per": 4, "scrap_rate": 0.02, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        {"product_code": "FG-1001", "material_code": "RM-2008", "qty_per": 2, "scrap_rate": 0.01, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        {"product_code": "FG-1002", "material_code": "RM-2001", "qty_per": 1.2, "scrap_rate": 0.015, "effective_from": eff_from, "effective_to": None, "unit": "kg"},
        {"product_code": "FG-1002", "material_code": "RM-2003", "qty_per": 1, "scrap_rate": 0.01, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        # 单位换算演示：1200 g -> 1.2 kg
        {"product_code": "FG-1002", "material_code": "RM-2005", "qty_per": 1200, "scrap_rate": 0.02, "effective_from": eff_from, "effective_to": None, "unit": "g"},
        # 单位换算演示：0.02 盒 -> 2 件（1 盒 = 100 件）
        {"product_code": "FG-1002", "material_code": "RM-2006", "qty_per": 0.02, "scrap_rate": 0.01, "effective_from": eff_from, "effective_to": None, "unit": "盒"},
        {"product_code": "FG-1002", "material_code": "RM-2004", "qty_per": 1, "scrap_rate": 0.01, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        {"product_code": "FG-1003", "material_code": "RM-2005", "qty_per": 6.5, "scrap_rate": 0.04, "effective_from": eff_from, "effective_to": None, "unit": "kg"},
        {"product_code": "FG-1003", "material_code": "RM-2006", "qty_per": 12, "scrap_rate": 0.02, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        {"product_code": "FG-1003", "material_code": "RM-2008", "qty_per": 1, "scrap_rate": 0.0, "effective_from": eff_from, "effective_to": None, "unit": "件"},
        # FG-1004 故意不维护 BOM，用于演示 BOM_MISSING 预警
    ]

    unit_of = {m["code"]: m["unit"] for m in materials}
    unit_of.update({p["code"]: p["unit"] for p in products})

    # ---------------- 生产计划 ----------------
    plans: list[dict] = []
    prod_combos = [("FG-1001", 26), ("FG-1002", 18)]
    for w in range(-5, 9):
        plan_date = ws + timedelta(days=7 * w + 1)
        is_past = plan_date <= as_of - timedelta(days=1)
        if w <= 4:
            combos = [(f, p, b) for f in ("MFG-SZ", "MFG-FS") for p, b in prod_combos]
        else:
            combos = [(f, "FG-1001", 26) for f in ("MFG-SZ", "MFG-FS")]
        for fcode, pcode, base in combos:
            qty = base + (5 if fcode == "MFG-FS" else 0) + ((w + len(pcode) + len(fcode)) % 4) * 2
            actual = None
            if is_past:
                actual = round(qty * rng.uniform(0.82, 1.03))
            # 一条历史计划故意留空实际产量，用于演示“实际产量缺失”
            if is_past and w == -3 and fcode == "MFG-FS" and pcode == "FG-1001":
                actual = None
            plans.append({
                "plan_no": f"PP-{plan_date.strftime('%m%d')}-{fcode}-{pcode}",
                "factory_code": fcode, "product_code": pcode, "plan_date": plan_date.isoformat(),
                "planned_qty": qty, "actual_qty": actual,
                "status": "approved" if (w + len(fcode)) % 2 == 0 else "confirmed", "unit": "件",
            })
    # 草稿 / 取消计划（不参与 MRP 与产量达成）
    plans.append({"plan_no": "PP-DRAFT-SZ", "factory_code": "MFG-SZ", "product_code": "FG-1001",
                  "plan_date": (ws + timedelta(days=9)).isoformat(), "planned_qty": 999, "actual_qty": None,
                  "status": "draft", "unit": "件"})
    plans.append({"plan_no": "PP-CANCEL-FS", "factory_code": "MFG-FS", "product_code": "FG-1002",
                  "plan_date": (ws + timedelta(days=10)).isoformat(), "planned_qty": 888, "actual_qty": None,
                  "status": "cancelled", "unit": "件"})
    # 无 BOM 的成品计划（用于演示 BOM_MISSING）
    plans.append({"plan_no": "PP-NOBOM-FS-1", "factory_code": "MFG-FS", "product_code": "FG-1004",
                  "plan_date": (ws + timedelta(days=8)).isoformat(), "planned_qty": 20, "actual_qty": None,
                  "status": "confirmed", "unit": "件"})
    plans.append({"plan_no": "PP-NOBOM-FS-2", "factory_code": "MFG-FS", "product_code": "FG-1004",
                  "plan_date": (ws + timedelta(days=22)).isoformat(), "planned_qty": 16, "actual_qty": None,
                  "status": "approved", "unit": "件"})

    # ---------------- 库存快照 ----------------
    inv_latest = [
        ("WH-SZ-MAIN", "MFG-SZ", "material", "RM-2001", 620, 60, 20),
        ("WH-SZ-MAIN", "MFG-SZ", "material", "RM-2002", 320, 20, 10),
        ("WH-SZ-MAIN", "MFG-SZ", "material", "RM-2003", 95, 10, 5),
        ("WH-SZ-MAIN", "MFG-SZ", "material", "RM-2004", 240, 10, 0),
        ("WH-SZ-MAIN", "MFG-SZ", "material", "RM-2005", 760, 40, 0),
        ("WH-SZ-MAIN", "MFG-SZ", "material", "RM-2006", 560, 10, 0),
        ("WH-SZ-MAIN", "MFG-SZ", "material", "RM-2007", 180, 10, 0),
        ("WH-SZ-MAIN", "MFG-SZ", "material", "RM-2008", 260, 10, 0),
        ("WH-SZ-MAIN", "MFG-SZ", "product", "FG-1001", 42, 5, 0),
        ("WH-SZ-MAIN", "MFG-SZ", "product", "FG-1002", 18, 2, 0),
        ("WH-SZ-LOCK", "MFG-SZ", "material", "RM-2004", 500, 0, 0),
        ("WH-FS-MAIN", "MFG-FS", "material", "RM-2001", 700, 20, 0),
        ("WH-FS-MAIN", "MFG-FS", "material", "RM-2002", 160, 5, 0),
        ("WH-FS-MAIN", "MFG-FS", "material", "RM-2003", 140, 5, 0),
        ("WH-FS-MAIN", "MFG-FS", "material", "RM-2004", 380, 10, 0),
        ("WH-FS-MAIN", "MFG-FS", "material", "RM-2005", 420, 20, 0),
        ("WH-FS-MAIN", "MFG-FS", "material", "RM-2006", 520, 0, 0),
        ("WH-FS-MAIN", "MFG-FS", "material", "RM-2007", 110, 0, 0),
        ("WH-FS-MAIN", "MFG-FS", "material", "RM-2008", 130, 0, 0),
        ("WH-FS-MAIN", "MFG-FS", "product", "FG-1003", 24, 0, 0),
        ("WH-FS-HUB", "MFG-FS", "material", "RM-2001", 300, 0, 0),
        ("WH-FS-HUB", "MFG-FS", "material", "RM-2004", 260, 0, 0),
        ("WH-FS-HUB", "MFG-FS", "material", "RM-2005", 480, 0, 0),
    ]
    inventory: list[dict] = []
    snapshots = [(as_of - timedelta(days=7 * i), 1.0 + 0.06 * i) for i in range(5)][::-1]
    for snap_date, factor in snapshots:
        for wcode, fcode, itype, icode, on_hand, res, frz in inv_latest:
            oh = on_hand if factor == 1.0 else round(on_hand * factor)
            inventory.append({
                "snapshot_date": snap_date.isoformat(), "factory_code": fcode, "warehouse_code": wcode,
                "item_type": itype, "item_code": icode, "unit": unit_of[icode],
                "on_hand_qty": oh, "reserved_qty": res, "frozen_qty": frz,
            })

    # ---------------- 采购订单 ----------------
    def po(no, supplier, factory, material, order_ago, promised_delta, ordered,
           recv=0, rej=0, receipt_delta=None, status="open", unit=None):
        return {
            "po_no": no, "line_no": "1", "supplier_code": supplier, "factory_code": factory,
            "material_code": material,
            "order_date": (as_of - timedelta(days=order_ago)).isoformat(),
            "promised_date": (as_of + timedelta(days=promised_delta)).isoformat(),
            "ordered_qty": ordered, "qualified_received_qty": recv, "rejected_qty": rej,
            "receipt_date": (as_of + timedelta(days=receipt_delta)).isoformat() if receipt_delta is not None else "",
            "status": status, "unit": unit or unit_of[material],
        }

    purchase_orders = [
        # 准时关闭
        po("PO-2001", "SUP-02", "MFG-SZ", "RM-2002", 26, -15, 200, 200, 0, -16, "closed"),
        po("PO-2002", "SUP-04", "MFG-SZ", "RM-2004", 22, -12, 600, 600, 0, -13, "closed"),
        po("PO-2003", "SUP-03", "MFG-SZ", "RM-2003", 30, -9, 120, 120, 0, -10, "closed"),
        po("PO-2004", "SUP-05", "MFG-SZ", "RM-2008", 24, -8, 300, 300, 0, -9, "closed"),
        # 迟到关闭（拉低采购准时率）
        po("PO-2005", "SUP-01", "MFG-SZ", "RM-2001", 34, -12, 800, 800, 0, -3, "closed"),
        po("PO-2006", "SUP-04", "MFG-SZ", "RM-2006", 20, -9, 400, 400, 0, -4, "closed"),
        po("PO-2007", "SUP-01", "MFG-FS", "RM-2005", 28, -10, 600, 600, 20, -4, "closed"),
        # 部分收货 / 拒收
        po("PO-2008", "SUP-01", "MFG-SZ", "RM-2001", 16, -3, 700, 200, 20, -4, "closed"),
        po("PO-2009", "SUP-02", "MFG-FS", "RM-2002", 14, -2, 150, 150, 0, -2, "closed"),
        # 已逾期未交付（触发采购逾期预警）
        po("PO-2010", "SUP-04", "MFG-SZ", "RM-2006", 12, -5, 300, 0, 0, None, "open"),
        po("PO-2011", "SUP-04", "MFG-SZ", "RM-2007", 9, -2, 500, 0, 0, None, "open"),
        po("PO-2012", "SUP-03", "MFG-FS", "RM-2003", 21, -6, 100, 40, 0, None, "open"),
        # 在途（承诺到货日在未来，计入 MRP 在途）
        po("PO-2013", "SUP-01", "MFG-SZ", "RM-2001", 8, 8, 600, 0, 0, None, "open"),
        po("PO-2014", "SUP-01", "MFG-SZ", "RM-2005", 6, 14, 500, 0, 0, None, "open"),
        po("PO-2015", "SUP-02", "MFG-SZ", "RM-2002", 5, 6, 200, 0, 0, None, "open"),
        po("PO-2016", "SUP-05", "MFG-SZ", "RM-2008", 4, 11, 250, 0, 0, None, "open"),
        po("PO-2017", "SUP-04", "MFG-FS", "RM-2004", 3, 5, 300, 0, 0, None, "open"),
        po("PO-2018", "SUP-01", "MFG-FS", "RM-2001", 10, 9, 400, 100, 0, None, "open"),
        po("PO-2019", "SUP-03", "MFG-FS", "RM-2003", 2, 17, 150, 0, 0, None, "open"),
        # 吨 -> kg 单位换算演示（0.8 吨 = 800 kg）
        po("PO-2020", "SUP-01", "MFG-FS", "RM-2005", 7, 12, 0.8, 0, 0, None, "open", unit="吨"),
        # 已取消（不计入采购执行与 MRP 在途）
        po("PO-2021", "SUP-02", "MFG-FS", "RM-2002", 6, 10, 900, 0, 0, None, "cancelled"),
    ]

    # ---------------- 销售订单 ----------------
    sales_orders: list[dict] = []
    seq = 0

    def add_order(required_offset, delivered_ratio, delivery_offset, order_ago, product_code=None):
        nonlocal seq
        seq += 1
        od = as_of - timedelta(days=order_ago)
        req = as_of + timedelta(days=required_offset)
        ccode = customers[(seq - 1) % len(customers)]["code"]
        pcode = product_code or ["FG-1001", "FG-1002", "FG-1003", "FG-1001", "FG-1002"][(seq - 1) % 5]
        ordered = 20 + (seq * 9) % 50
        delivered = round(ordered * delivered_ratio) if delivered_ratio is not None else 0
        delivery_date = (req + timedelta(days=delivery_offset)).isoformat() if delivery_offset is not None else ""
        sales_orders.append({
            "order_no": f"SO-3{seq:03d}", "line_no": "1", "customer_code": ccode, "product_code": pcode,
            "order_date": od.isoformat(), "required_date": req.isoformat(),
            "ordered_qty": ordered, "delivered_qty": delivered, "delivery_date": delivery_date, "unit": "件",
        })

    # 准时完成 12 单
    for i in range(12):
        req_off = -18 + i * 1.5
        add_order(round(req_off), 1.0, -1 if i % 2 == 0 else 0, 26 - i)
    # 逾期完成 5 单（交付日期一定早于 as_of）
    for i in range(5):
        add_order(-12 + i * 2, 1.0, 2, 24 - i)
    # 已逾期未交付 / 部分交付 6 单
    for i in range(6):
        add_order(-(2 + i * 2), 0.0 if i % 2 == 0 else 0.35, None, 22 - i * 2)
    # 未到期部分交付 5 单
    for i in range(5):
        add_order(4 + i * 3, 0.4, None, 10 - i)
    # 未到期未交付 8 单
    for i in range(8):
        add_order(3 + i * 3, 0.0, None, 8 - i)
    # 已完成但缺少实际交付日期 2 单（预警：无法判断准时性）
    add_order(-4, 1.0, None, 12, product_code="FG-1001")
    add_order(-6, 1.0, None, 14, product_code="FG-1002")
    # 更早期订单（配合更宽日期区间查看趋势）
    for i in range(6):
        add_order(-(32 + i * 4), 1.0, -1 if i % 3 else 3, 45 + i * 3, product_code="FG-1003")
    # 含两行明细的订单（同一订单多产品）
    sales_orders.append({
        "order_no": "SO-3900", "line_no": "1", "customer_code": "CUS-02", "product_code": "FG-1001",
        "order_date": (as_of - timedelta(days=6)).isoformat(),
        "required_date": (as_of + timedelta(days=6)).isoformat(),
        "ordered_qty": 30, "delivered_qty": 0, "delivery_date": "", "unit": "件",
    })
    sales_orders.append({
        "order_no": "SO-3900", "line_no": "2", "customer_code": "CUS-02", "product_code": "FG-1002",
        "order_date": (as_of - timedelta(days=6)).isoformat(),
        "required_date": (as_of + timedelta(days=6)).isoformat(),
        "ordered_qty": 18, "delivered_qty": 0, "delivery_date": "", "unit": "件",
    })
    # 无 BOM 成品订单（正常发货，不影响 MRP）
    sales_orders.append({
        "order_no": "SO-3901", "line_no": "1", "customer_code": "CUS-05", "product_code": "FG-1004",
        "order_date": (as_of - timedelta(days=5)).isoformat(),
        "required_date": (as_of + timedelta(days=15)).isoformat(),
        "ordered_qty": 8, "delivered_qty": 0, "delivery_date": "", "unit": "件",
    })

    return {
        "factories": factories,
        "warehouses": warehouses,
        "products": products,
        "materials": materials,
        "suppliers": suppliers,
        "customers": customers,
        "bom": bom,
        "sales_orders": sales_orders,
        "production_plans": plans,
        "inventory": inventory,
        "purchase_orders": purchase_orders,
    }


def _headers(dataset_key: str) -> list[str]:
    return [f["label"] for f in DATASETS[dataset_key]["fields"]]


def write_csvs(ds: dict[str, list[dict]], csv_dir: Path) -> None:
    csv_dir.mkdir(parents=True, exist_ok=True)
    for dataset_key, _sheet in SHEETS:
        headers = _headers(dataset_key)
        fields = [f["key"] for f in DATASETS[dataset_key]["fields"]]
        path = csv_dir / f"{dataset_key}.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(headers)
            for row in ds[dataset_key]:
                w.writerow(["" if row.get(k) is None else row.get(k) for k in fields])


def write_xlsx(ds: dict[str, list[dict]], xlsx_path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    wb.remove(wb.active)
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="2F6F6B")
    for dataset_key, sheet_name in SHEETS:
        ws = wb.create_sheet(title=sheet_name)
        fields = [f["key"] for f in DATASETS[dataset_key]["fields"]]
        ws.append(_headers(dataset_key))
        for cell in ws[1]:
            cell.font = head_font
            cell.fill = head_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for row in ds[dataset_key]:
            ws.append(["" if row.get(k) is None else row.get(k) for k in fields])
        ws.freeze_panes = "A2"
        for idx, label in enumerate(_headers(dataset_key), start=1):
            width = max(12, min(24, len(label) * 2 + 4))
            ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = width
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(xlsx_path)


def write_readme(ds: dict[str, list[dict]], as_of: date) -> str:
    totals = "\n".join(
        f"| {idx} | `{key}` | {DATASETS[key]['label']} | {sheet} | {len(ds[key])} |"
        for idx, (key, sheet) in enumerate(SHEETS, start=1)
    )
    return f"""# 手动上传数据 · 演示数据集

本目录提供一份**合成示例数据**，用于在「手动上传数据」环境下完整演示平台功能。
所有数据均为虚构，不代表任何真实企业运营结果，且与系统内置的模拟演示数据完全隔离
（编码前缀不同：`MFG-*` / `WH-*` / `FG-*` / `RM-*` / `SUP-*` / `CUS-*`）。

- 数据基准日期（as_of）：**{as_of.isoformat()}**
- 生成脚本：`scripts/gen_manual_demo_dataset.py`
- 行数合计：**{sum(len(v) for v in ds.values())}** 行

## 一、文件说明

| 序号 | 数据集（接口 key） | 页面显示名称 | XLSX 工作表 | 行数 |
| --- | --- | --- | --- | --- |
{totals}

此外：

- `演示数据_手动上传.xlsx`：一个工作簿包含上面 11 张工作表，**按序号从上到下导入即可**。
- `csv/` 目录：与工作表内容完全一致的 11 个 CSV 文件（UTF-8 带 BOM），
  适合不使用 XLSX 或需要单个文件逐个上传的场景。

> 说明：`external_indicators`（外部行业指标）不在本数据包内。
> 外部指标属于「外部真实数据」环境，与内部运营数据隔离，可在外环境用「刷新外部数据」获取。

## 二、导入顺序（务必按主数据 → 事实数据）

1. `factories` 工厂
2. `warehouses` 仓库（依赖工厂）
3. `products` 产品
4. `materials` 物料
5. `suppliers` 供应商
6. `customers` 客户
7. `bom` BOM（依赖产品 + 物料）
8. `sales_orders` 销售订单（依赖客户 + 产品）
9. `production_plans` 生产计划（依赖工厂 + 产品）
10. `inventory` 库存快照（依赖工厂 + 仓库 + 物料/产品）
11. `purchase_orders` 采购订单（依赖供应商 + 工厂 + 物料）

## 三、页面操作步骤（使用 XLSX 一个文件即可）

1. 进入 **数据导入** 页面。
2. 目标数据集选择 `工厂 / 组织`。
3. 上传 `演示数据_手动上传.xlsx`，在「工作表与数据预览」中点击 `01_工厂`。
4. 系统会自动完成字段映射（表头即平台字段名），点击「校验映射」→「提交导入任务」。
5. 依次切换目标数据集，选择对应工作表，重复导入：
   `01_工厂 → 02_仓库 → ... → 11_采购订单`。
6. 每次导入完成后，批次统计应显示「新增 N 行，跳过 0 行」。
7. 全部导入后，右上角数据环境会变为 **手动上传数据**，各分析页面即可查看该数据集。

若使用 CSV：在上传时选择 `csv/` 下同名的 `dataset_key.csv` 文件，工作表固定为 `CSV`。

## 四、这份数据能演示哪些功能点

| 演示点 | 数据位置 | 预期现象 |
| --- | --- | --- |
| 订单履约 / 准时率 / 逾期 | `08_销售订单` | 准时完成、逾期完成、逾期未交付、未到期、部分交付、缺交付日期均有覆盖 |
| 生产计划达成率 | `09_生产计划` | 过去 5 周计划有点检产量，含 1 条缺失实际产量 |
| 草稿 / 取消计划剔除 | `09_生产计划` | `PP-DRAFT-SZ`、`PP-CANCEL-FS` 不计入 MRP 与达成率 |
| BOM 缺失预警 | `FG-1004`（无 BOM） | 触发 `BOM_MISSING` 预警 |
| BOM 失效版本处理 | `07_BOM` 中 `FG-1001/RM-2001` 旧版本 | 已过期版本不参与 MRP 展开 |
| 单位换算 | `07_BOM` 中 `1200 g`、`0.02 盒`；`11_采购订单` 中 `0.8 吨` | 入库后换算为标准数量与基本单位 |
| 低库存预警 | `10_库存快照` | `RM-2001`、`RM-2003`、`RM-2005`、`RM-2008` 低于安全库存 |
| 共享/隔离仓库存池 | `WH-SZ-LOCK` 的 `RM-2004` | 隔离仓库存不参与工厂共享库存池 |
| MRP 短缺与建议 | BOM + 库存 + 在途采购 + 未来 8 周计划 | 生成短缺物料、建议采购量与建议下单日期 |
| 参数缺失提示 | `RM-2006` 无采购提前期、`RM-2007` 无安全库存 | MRP 明确标记参数缺失，不臆造数值 |
| 采购准时率 / 拒收 | `11_采购订单` | 准时关闭、迟到关闭、部分收货+拒收、逾期未交付、已取消均在列 |
| 报表与邮件 | 全部数据 | 可生成日报/周报/月报 XLSX 并预览邮件 |

## 五、重新生成

```bash
.venv/bin/python scripts/gen_manual_demo_dataset.py
# 指定基准日期
.venv/bin/python scripts/gen_manual_demo_dataset.py --as-of 2026-12-24
```
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default=None, help="基准日期 YYYY-MM-DD，默认今天")
    args = ap.parse_args()
    as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()

    ds = build_datasets(as_of)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    write_csvs(ds, OUT_DIR / "csv")
    write_xlsx(ds, OUT_DIR / "演示数据_手动上传.xlsx")
    (OUT_DIR / "README.md").write_text(write_readme(ds, as_of), encoding="utf-8")

    print(f"as_of = {as_of.isoformat()}")
    for key, _sheet in SHEETS:
        print(f"  {key:<20} {len(ds[key]):>4} 行")
    print(f"total = {sum(len(v) for v in ds.values())} 行")
    print(f"output = {OUT_DIR}")


if __name__ == "__main__":
    main()
