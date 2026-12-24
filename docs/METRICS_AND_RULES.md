# 业务口径与计算规则

本文档说明平台的数据模型、标准化规则、KPI 公式、MRP 时间桶逻辑、预警规则、报表与邮件安全约束。

## 1. 数据接入与标准化

### 1.1 支持的数据集

| key | 名称 | 业务唯一键 | 关键字段（required） |
| --- | --- | --- | --- |
| `factories` | 工厂 | `code` | 工厂编码、名称 |
| `warehouses` | 仓库 | `code` | 仓库编码、名称、工厂编码；`shareable` 是否共享仓 |
| `products` | 产品 | `code` | 产品编码、名称、单位 |
| `materials` | 物料 | `code` | 物料编码、名称、单位；可选安全库存、采购提前期（天） |
| `suppliers` | 供应商 | `code` | 供应商编码、名称 |
| `customers` | 客户 | `code` | 客户编码、名称 |
| `sales_orders` | 销售订单 | `order_no + line_no` | 订单号、客户编码、产品编码、下单日期、要求交付日期、订单数量；可选已交付数量、实际交付日期、单位 |
| `production_plans` | 生产计划 | `plan_no + factory_code + product_code + plan_date` | 计划号、工厂、产品、计划日期、计划数量；可选实际数量、状态（默认 confirmed）、单位 |
| `bom_lines` | BOM | `product_code + material_code + effective_from` | 产品、物料、单位用量、生效日期；可选损耗率、失效日期、单位 |
| `inventory_snapshots` | 库存快照 | `snapshot_date + warehouse_code + item_code` | 快照日期、工厂、仓库、物料编码、在库/预留/冻结数量；可选单位 |
| `purchase_orders` | 采购订单 | `po_no + line_no` | 采购单号、供应商、工厂、物料、下单日期、承诺到货日期、订购数量；可选合格收货数量、不良数量、收货日期、状态、单位 |
| `external_points` | 外部指标点 | `source_code + indicator_code + observation_date` | 由外部数据源配置，不通过文件导入 |

### 1.2 清洗与标准化

- 日期：支持 `YYYY-MM-DD`、`YYYY/M/D`、`YYYY年M月D日`、带时间字符串、Excel 序列日期等，统一转 ISO 日期。无法解析的必需日期按行错误处理。
- 数字：去除千分位、货币符号与空白；`N/A`、`null`、`-`、`—` 等视为缺失；百分比字符串去掉 `%` 保留数值。
- 编码/文本：去首尾空白、压缩内部空白、编码统一大写。
- 状态：各数据集允许值做规范化映射（如订单/采购/计划状态），非法值回退默认或给出警告。
- 单位：`KG/千克` → `kg`，支持单位表与换算图（`g ↔ kg ↔ 吨`，`盒 ↔ 件 ↔ 箱`，1 盒=100 件，1 箱=12 件）。换算失败时该行 `standard_* = NULL`，并记录 `etl_warnings`，后续指标排除该行并给出警告，不强行按错误单位汇总。
- 主数据关联：导入订单/计划/库存/采购/BOM 时校验关联的客户/产品/物料/工厂/仓库是否存在；缺失按行错误记录。BOM 用量按物料单位换算，无法换算时保留原值并记录 `standard_qty_per = NULL`。
- 重复检测：同一文件内业务键重复的行先标记为重复并跳过，不覆盖已有统计；跨批次重复导入按业务键更新，不新增重复记录。
- 模拟标记：导入可传 `is_simulated=true`；演示数据写入 `is_simulated=1` 及 `demo_meta`（`simulated_data=1`、`demo_loaded_at`、`demo_as_of`）。
- 环境隔离：业务事实表（销售订单、生产计划、BOM、库存快照、采购订单）唯一约束包含 `is_simulated`，同一业务键可在模拟（1）与手动上传（0）环境共存，互不覆盖；基础主数据（工厂/仓库/产品/物料/供应商/客户）按编码共享复用。

### 1.4 三类数据环境规则

平台只允许三类数据环境，状态存于 `app_settings.data_environment`，通过页面右上角「数据环境」或 `PUT /api/data-environment` 切换：

| 环境 | 来源 | 读取范围 | 限制 |
| --- | --- | --- | --- |
| `simulated` 模拟数据 | 演示数据生成器写入 `is_simulated=1`；`demo_meta` 记录 `simulated_data=1` | 业务事实表 `is_simulated=1`；`mrp_runs`/`alerts`/`reports` 中 `data_env='simulated'` | 加载演示数据后自动切入；重载只删除模拟数据，保留手动上传数据 |
| `manual` 手动上传数据 | CSV/XLSX 导入 `is_simulated=0` | 业务事实表 `is_simulated=0`；派生结果 `data_env='manual'` | 导入提交后自动切入；无数据时看板/MRP/预警/报表为空并提示前往导入 |
| `external` 外部真实数据 | `external_points`（World Bank WDI 公开行业指标） | 内部业务事实读取为空，仅展示外部指标 | 禁止运行内部 MRP/生成内部运营报表（400）；外部指标不参与内部 KPI/MRP/报表计算 |

- **过滤入口**：`data_env.env_filter(alias, conn)` 统一生成 `AND alias.is_simulated=?`；`mrp_runs`/`alerts`/`reports` 表新增 `data_env` 列并按当前环境查询；`alerts.alert_key` 带环境前缀（如 `simulated:low_stock:...`）。
- **主数据共享**：`MASTER_TABLES`（factories/warehouses/products/materials/suppliers/customers）不按环境过滤；演示数据写入采用按编码 upsert，手动导入主数据同样按编码复用/更新。
- **演示数据重载语义**：`POST /api/demo/seed` 仅删除 `is_simulated=1` 的业务表行、`data_env='simulated'` 的 `alerts/mrp_runs/reports`、`is_simulated=1` 的 `import_batches` 与 `demo_meta`；不会删除 `is_simulated=0` 的手动上传数据；完成后设置 `data_environment='simulated'`。
- **导入自动切环境**：`POST /api/import/commit` 按 `is_simulated` 写 `import_batches.is_simulated`，并在任务创建后自动切换为 `simulated`（true）或 `manual`（false）。
- **空环境处理**：`manual` 无数据时 KPI/趋势/明细为空并给出“尚未接入业务数据”提示；`external` 环境看板/MRP/预警/报表为空，外部提示条展示外部指标来源与数量。
- **迁移**：历史数据库启动时自动为 `mrp_runs`/`alerts`/`reports` 增加 `data_env`，历史 `mrp_runs`/`alerts` 归入 `simulated`，历史 `reports` 按 `has_simulated` 推断环境；旧预警 `alert_key` 自动补前缀 `simulated:`；旧业务事实表唯一约束自动升级为包含 `is_simulated`。

### 1.3 缺失与单位安全

所有数量型 KPI 与聚合值返回：

```json
{
  "value": 100.0,
  "unit": "kg",
  "groups": [{"unit": "kg", "value": 100.0}],
  "missing_count": 0,
  "unavailable_reason": null
}
```

- 仅有单一单位时返回 `value + unit`。
- 存在多个不可换算单位时 `value=null`、`unavailable_reason` 说明，`groups` 按单位分组，不强行求和。
- 缺失值不按 0 参与比率计算；缺失数量统计在 `missing_count` 并展示 N/A 与原因。

## 2. 供应链 KPI

筛选窗口默认最近 30 天；`date_from` / `date_to` 为统计窗口，`as_of` 为快照/逾期判断基准日（默认等于 `date_to`）。筛选字段：`factory`、`warehouse`、`product`、`material`、`customer`、`supplier`。仪表盘、报表、预警共用 `analytics.py` 的统一分析函数。

### 2.1 订单履约（sales_orders）

- 数量均使用换算到产品单位的 `standard_ordered_qty` / `standard_delivered_qty`，按 `base_unit` 分组。
- 未交付量 `open_qty = max(ordered - delivered, 0)`。
- 完成：`open_qty ≤ 1e-9`；逾期：未完成且 `required_date < as_of`。
- 履约率（数量口径）= Σ已交付 / Σ订单数量；按单位分组分别计算。
- 准时率：分母为「可判断行」——已完成且有交付日期，或已逾期未完成；已完成交付日期 ≤ 要求日期为准时；已逾期未完成视为不准时。未到期未完成行不计入分母。
- 若已完成但缺少实际交付日期，无法判断准时性，给出警告。
- 单位不可换算行 `status=invalid_unit`，不计入数量指标并给出警告。

### 2.2 生产达成（production_plans）

- 仅统计 `status in ('confirmed','approved')` 的计划；草稿/取消计划计入 `excluded_rows` 并给出警告。
- 计划量按 `standard_planned_qty`/`base_unit` 聚合；实际量仅统计有实际值且可换算的行。
- 达成率 = Σ实际合格产量 / Σ计划量（按单位分组）；缺少实际产量或无法换算的行不进入比率分母。
- 按计划日期分桶趋势，并按工厂/产品汇总。

### 2.3 库存（inventory_snapshots）

- 每个仓库+物料/产品取 `snapshot_date <= as_of` 的最新快照（`_latest_snapshots`）。
- 可用量 `available_qty = on_hand - reserved - frozen`；无法换算时为 NULL。
- 低位判断：物料 `available_qty < safety_stock`（按工厂+仓库快照逐条统计；安全库存缺失时不计入并可统计 `not_evaluated_low_stock`）。
- 聚合在库/可用/预留/冻结数量按单位分组（不同物料单位不同则返回 groups）。
- 覆盖天数 `coverage_days = 可用量 / 日均耗用量`；日均耗用 = 统计窗口内已确认生产计划按单层 BOM 展开的物料耗用 / 窗口天数；无耗用或无法计算时返回 N/A 及原因。
- 库存周转 = 窗口耗用量 / 窗口内平均可用库存（按日期先汇总再求均值）；按单位分组展示，不跨单位汇总。

### 2.4 采购与供应商（purchase_orders）

- 排除 `status='cancelled'` 行并给出警告。
- 未清量 `outstanding = max(ordered - received, 0)`；有效在途 = 未关闭且未完成行的未清量。
- 完成：`received ≥ ordered`；逾期在途：未完成且有效且 `promised_date < as_of`。
- 收货完成且有收货日期才可判断准时：`receipt_date <= promised_date` 为准时；延迟天数 `receipt_date - promised_date`。
- 采购准时率 = 准时完成行数 / 可判断完成行数（分母为 0 返回 N/A 与原因）；延迟天数均值仅基于已完成且可判断行。
- 合格率（供应商）= 合格收货数量 / (合格收货数量 + 不良数量)（按单位分组）；合格行率 = 无不良记录行 / 总行数。
- 供应商指标包含 PO 行数、完成行数、准时率、平均延迟天数、延迟行数、逾期未完成行数、订购/收货/不良数量（单位安全）、合格率。

## 3. MRP 计算规则

单层 BOM、周粒度滚动计划（1–52 周，默认 8 周）。`as_of` 所在周的周一为第一个时间桶起点，每桶 7 天。

- **需求展开**：取窗口内 `confirmed/approved` 生产计划，按计划日期匹配有效 BOM（`effective_from <= plan_date` 且 `effective_to` 为空或 `>= plan_date`）。毛需求 = 计划量 × 单耗 × (1 + 损耗率)。
- **期初库存**：仅统计该工厂的**共享仓库**、`snapshot_date <= as_of` 的最新物料快照；可用量 = 在库 − 预留 − 冻结。非共享仓库库存列入 `excluded_non_shareable_inventory`，不并入共享池。
- **在途供应**：状态为 `open/confirmed` 的采购行，剩余量 = `max(ordered - received, 0)`，按 `promised_date` 所在周进入对应时间桶；早于当前周（逾期）的在途计入第一个时间桶，不提前抵扣更早需求；超出计划窗口的显示为未纳入并注明原因。
- **周计算顺序**（每个时间桶）：

  1. `净需求 = max(0, 毛需求 + 安全库存 − 期初库存 − 当期到货)`
  2. `建议补货 = 净需求`（本版仅建议，不创建采购订单）
  3. `期末预计库存 = 期初库存 + 当期到货 + 建议补货 − 毛需求`
  4. 期末预计库存结转为下一期期初库存
  5. 安全库存缺失时按 0 测算并打 `SAFETY_STOCK_MISSING`
  6. 采购提前期缺失时不计建议下单日，状态 `lead_time_missing`
  7. 建议下单日 = 周起始日 − 提前期天数；若早于 `as_of` 标记 `EXPEDITE`（加急/已错过窗口）
  8. 无可用库存快照时按 0 并打 `NO_INVENTORY_SNAPSHOT`

- **异常/不可计算**：
  - 产品无有效 BOM：`BOM_MISSING` 问题，不生成需求。
  - BOM 用量单位无法换算为物料单位、库存/采购行单位无法换算：`UNIT_INCOMPATIBLE`；相关行所有数量为 NULL、状态 `cannot_compute` / `UNIT_INCOMPATIBLE`，不强行计算。
  - 缺安全库存/提前期/库存快照：按规则测算并打标，汇总计入 `missing_parameter_row_count`。
- **汇总指标**：`material_factory_count`（工厂-物料组合数）、`shortage_material_count`（短缺的工厂-物料组合数）、`shortage_row_count`、`total_shortage`（单位安全聚合）、`total_planned_receipt`、`first_shortage_date`、`expedite_row_count`、`missing_parameter_row_count`、`bom_missing_count`、`unit_incompatible_count`。
- **溯源**：每行返回 `demand_sources`（生产计划、BOM 单耗/损耗率、贡献量）与 `supply_sources`（采购单、供应商、承诺日、剩余量）；`trace` 提供工厂物料级期初库存来源、非共享排除、采购来源与参数。

## 4. 异常预警

按统一业务键 `alert_key` 做持久化 upsert，条件持续存在时更新最后检测时间；历史已解决再次命中时重新打开；条件消失时自动置 `resolved`（保留历史记录）。状态仅支持 `open / handled / resolved`。

| 类型 | 触发规则 |
| --- | --- |
| `low_stock` 库存低位 | 最新库存快照可用量 < 物料安全库存 |
| `mrp_shortage` MRP 短缺 | 最近一次成功 MRP 结果中存在净需求 > 0 的行（汇总到工厂+物料） |
| `purchase_delay` 采购延迟 | 未完成且未关闭的采购行，`promised_date < as_of`（逾期未到），或已完成但 `receipt_date > promised_date`（延迟完成） |
| `order_overdue` 订单逾期 | 未完成销售订单行且 `required_date < as_of` |

预警条目包含严重级别、标题、描述、业务实体（工厂/物料/订单/采购单等）和明细，界面支持筛选与状态流转。

## 5. 报表口径

- 日报：`anchor_date` 当天；周报：`anchor_date` 所在自然周（周一至周日）；月报：自然月。
- 报表直接复用 `analytics` 与最近一次成功 MRP/预警结果，与看板口径一致。
- 输出 XLSX 含 8 个工作表：摘要、订单履约、生产达成、库存与 MRP、采购与供应商、异常预警、外部行业指标、口径与数据质量。
- 报表与摘要带 `has_simulated` / 模拟数据提示；生成幂等（同报告 record 成功且文件存在时复用）。
- 报告文件保存在 `APP_DATA_DIR/reports/`，可下载；失败可重试。

## 6. 任务、调度与外部数据

- 任务持久化于 `tasks` / `task_logs`：`pending → running → success / failed`；服务异常重启会把未完成任务标记为失败并注明可重试。
- `POST /api/tasks/{id}/retry` 仅允许失败且 retryable 的任务，创建新 attempt，保留 `retry_of`。
- 幂等键：提交时若存在同 key 的 `pending/running/success` 任务直接复用；导入/报表/MRP/邮件/定时任务均支持。
- 定时任务支持 `report_generate`、`report_email`、`external_fetch`；周期 `daily / weekly / monthly`，时区 `APP_TIMEZONE`；调度器每 15 秒检查到期任务，通过 `next_run_at` 条件更新抢占槽位，避免重复执行。定时邮件若请求真实发送但条件不满足，自动降级 dry-run 并记录警告。
- 外部行业数据源默认为 World Bank WDI，默认配置 15 项全球指标（制造 / 贸易 / 物流 / 宏观 / 风险五类），可配置启用/禁用与指标；抓取失败记录错误但不影响内部供应链功能。外部数据仅作为独立行业参考，不与企业内部运营数据混合计算。
- 外部数据抓取：`external.refresh_external()` 调用 `https://api.worldbank.org/v2/country/WLD/indicator/{indicator}?format=json&per_page=100`（`httpx`，25s 超时，带 UA），按 `(source_code, indicator_code, observation_date)` upsert 至 `external_points`；可通过 `POST /api/data-sources/world_bank/refresh` 手动触发，或通过 `job_type='external_fetch'` 定时任务自动执行；失败记录 `last_error` 并可重试。当前默认未创建/启用定时抓取任务。
- 外部采集边界：现有外部源只有宏观行业指标，没有可映射到工厂/仓库/物料/订单/库存/采购的外部业务事实数据源；外部数据环境（`external`）内部运营读取为空，不能运行内部 MRP/生成内部运营报表；如需接入外部供应链业务数据，需要新增数据源、实体映射（供应商/物料/组织编码）与同步/冲突/质量规则。
