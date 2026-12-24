# Demo data

`sample_orders.csv` is a small **synthetic** sales-order file for demonstrating the
CSV import flow after loading the built-in demo dataset. All values are fabricated
and must not be treated as real company data.

The main repeatable demo dataset (factories, warehouses, products, materials,
suppliers, customers, sales orders, production plans, BOMs, inventory snapshots and
purchase orders) is generated deterministically by the platform (`POST /api/demo/seed`,
or the "加载模拟演示数据" button under **系统管理**). Generated demo rows carry
`is_simulated = 1` and the UI shows a simulated-data banner.

## Manual-upload demo dataset (`manual_upload/`)

`manual_upload/` contains a complete synthetic dataset for the **手动上传数据**
environment (~278 rows across 11 datasets):

- `manual_upload/演示数据_手动上传.xlsx`: one workbook, 11 sheets in recommended
  import order (`01_工厂` → `11_采购订单`).
- `manual_upload/csv/`: the same data as 11 UTF-8 (BOM) CSV files.
- `manual_upload/README.md`: import order, step-by-step instructions and the list
  of demo scenarios this dataset covers.

Codes use dedicated prefixes (`MFG-*`, `WH-*`, `FG-*`, `RM-*`, `SUP-*`, `CUS-*`)
so the manual data never collides with the built-in simulated demo data.

Regenerate (dates are anchored on the run date):

```bash
.venv/bin/python scripts/gen_manual_demo_dataset.py
.venv/bin/python scripts/gen_manual_demo_dataset.py --as-of 2026-12-24
```
