# Demo data

`sample_orders.csv` is a small **synthetic** sales-order file for demonstrating the
CSV import flow after loading the built-in demo dataset. All values are fabricated
and must not be treated as real company data.

The main repeatable demo dataset (factories, warehouses, products, materials,
suppliers, customers, sales orders, production plans, BOMs, inventory snapshots and
purchase orders) is generated deterministically by the platform (`POST /api/demo/seed`,
or the "加载模拟演示数据" button under **系统管理**). Generated demo rows carry
`is_simulated = 1` and the UI shows a simulated-data banner.
