# API 说明

Base URL：`http://<host>:<port>`；所有 `/api/*`（除健康检查与登录）均需认证。认证支持：

- 浏览器：登录后写入 `chain_session` HttpOnly Cookie；
- 脚本/集成：`Authorization: Bearer <token>`（登录接口返回 `token`）。

错误统一返回 `{"detail": "错误说明"}`（`ValueError` / `RuntimeError` 映射 400，认证失败 401，未找到 404）。交互式文档：`/docs`（Swagger UI）。

## 1. 健康检查与认证

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 服务与数据库健康检查，返回版本、`db`、模拟数据标记 |
| POST | `/api/auth/login` | Body `{"password":"..."}`；返回 `token`、`expires_at`、用户信息并设置 Cookie |
| POST | `/api/auth/logout` | 清除会话 Cookie |
| GET | `/api/auth/me` | 当前登录状态与默认密码提示 |

## 2. 元数据与看板分析

| 方法 | 路径 | 参数/说明 |
| --- | --- | --- |
| GET | `/api/meta/datasets` | 支持导入的数据集定义（字段、必填、键、单位提示） |
| GET | `/api/meta/filter-options` | 过滤器候选项（工厂/仓库/产品/物料/客户/供应商等）及日期范围；`meta` 含 `data_mode`、`data_mode_label` |
| GET | `/api/data-environment` | 当前数据环境与三类模式分布：`{current, current_label, current_description, modes[{key,label,short_label,description,source,counts,total_records,ready,last_updated_at,active}], note}` |
| PUT | `/api/data-environment` | Body `{"mode":"simulated|manual|external"}`；切换读取范围并持久化；返回同 GET 结构并附 `switched: true`；非法模式返回 400 |
| GET | `/api/dashboard/overview` | 总览：订单/生产/库存/采购/MRP/预警摘要；支持筛选参数；`meta` 含 `data_mode`、`data_mode_label`、`is_simulated` |
| GET | `/api/orders/analysis` | 订单履约 KPI、趋势、状态分布、警告 |
| GET | `/api/orders/details` | 订单明细（分页/筛选，含 `status`、单位异常标记） |
| GET | `/api/production/analysis` | 生产达成 KPI、趋势、工厂/产品维度 |
| GET | `/api/inventory/analysis` | 库存 KPI、低位清单、覆盖/周转、警告 |
| GET | `/api/purchase/analysis` | 采购 KPI、趋势、供应商列表、警告 |
| GET | `/api/supplier/analysis` | 供应商绩效指标 |

通用筛选 query 参数：`date_from`、`date_to`、`as_of`、`factory`、`warehouse`、`product`、`material`、`customer`、`supplier`。

数据环境口径：`simulated` 仅统计 `is_simulated=1` 的业务表数据；`manual` 仅统计 `is_simulated=0` 的业务表数据；`external` 下内部业务事实读取为空（`scope_meta.data_mode='external'`），仅外部指标独立展示。基础主数据按编码共享。

## 3. MRP 与预警

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/mrp/run` | Body `{"as_of":"YYYY-MM-DD","horizon_weeks":8,"idempotency_key":"..."}`；创建异步任务，返回 `task` 与 `run` |
| GET | `/api/mrp/runs` | 历史运行列表 |
| GET | `/api/mrp/latest` | 最近一次成功运行（含 summary、rows、issues、trace） |
| GET | `/api/mrp/runs/{run_id}` | 指定运行详情 |
| GET | `/api/alerts` | 预警列表与统计；可选 `status`、`alert_type` 筛选 |
| POST | `/api/alerts/refresh` | 按当前数据重新计算并 upsert 预警 |
| PATCH | `/api/alerts/{alert_id}` | Body `{"status":"open|handled|resolved","note":"..."}` |

示例 MRP 运行返回结构（`/api/mrp/latest`）：`{run, result:{as_of, horizon_weeks, window, buckets, rows, issues, trace, summary, generated_at, is_simulated, data_mode, data_mode_label}}`。

环境相关行为：
- `POST /api/mrp/run` 在 `external` 环境返回 400（当前为外部真实数据环境，不支持运行内部 MRP，请切换数据环境）；运行记录的 `data_env` 记录运行所属环境。
- `GET /api/mrp/runs` / `GET /api/mrp/latest` 按当前环境过滤；`external` 环境返回空列表 / `{run: null, latest_run: null}`。
- `GET /api/alerts` 按当前环境过滤（`external` 返回 `total: 0`）；返回含 `data_mode`、`data_mode_label`；`POST /api/alerts/refresh` 只计算/更新当前环境预警，`alert_key` 形如 `simulated:low_stock:F01:WH-F01-MAIN:M2001`。

## 4. 数据导入（ETL）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/import/upload` | `multipart/form-data`，字段 `file`；返回 `file_id`、文件名、大小、detected_type 等 |
| GET | `/api/import/files/{file_id}/sheets` | CSV 返回单表；XLSX 返回工作表列表 |
| GET | `/api/import/files/{file_id}/preview` | 参数 `sheet_name`、`limit`；返回 columns/预览行 |
| POST | `/api/import/suggest` | Body `{"file_id","dataset_type","sheet_name"}`；返回建议映射与列信息 |
| POST | `/api/import/validate` | Body 同上 + `mapping`；返回 `{valid, missing, invalid_columns}` |
| POST | `/api/import/commit` | Body `{"file_id","dataset_type","sheet_name","mapping","is_simulated":false,"idempotency_key"}`；创建导入任务并返回 `task`、`batch` |
| GET | `/api/import/batches` | 导入批次历史 |
| GET | `/api/import/batches/{batch_id}` | 批次详情（含 warnings/errors、任务号） |
| DELETE | `/api/import/manual-data` | 清除所有手动上传的数据（`is_simulated=0` 的主数据与业务事实）、手动导入批次及手动环境派生结果（预警 / MRP / 报表），若当前为 `manual` 环境则自动切回 `simulated`；返回 `deleted` 各表计数与最新 `environment` |

导入任务结果（`GET /api/tasks/{id}` 的 `result`）：`{batch_id, total_rows, inserted_rows, updated_rows, skipped_rows, duplicate_rows, warning_count, error_count, warnings, errors}`。导入完成会自动刷新异常预警。

导入与环境：
- `POST /api/import/commit` 的 `is_simulated` 会写入 `import_batches.is_simulated` 与业务表行，并在任务创建后自动切换环境：`is_simulated=true` → `simulated`，否则 → `manual`。
- `GET /api/import/batches` 按当前环境过滤（`external` 返回空）；同业务键在模拟与手动环境可共存（唯一约束含 `is_simulated`），重复导入只更新当前环境内记录。
- `DELETE /api/import/manual-data` 不可撤销：只删除手动上传数据与手动环境派生结果，模拟演示数据、邮箱配置、定时任务和上传源文件（`data/uploads/`）不受影响；无手动数据时重复调用为幂等空操作。

## 5. 报表

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/reports` | Body `{"report_type":"daily|weekly|monthly","anchor_date":"YYYY-MM-DD","idempotency_key"}`；创建生成任务，返回 `report` 与 `task` |
| GET | `/api/reports` | 报告列表（可按类型/状态筛选） |
| GET | `/api/reports/{report_id}` | 报告详情、生成摘要、模拟数据标记 |
| GET | `/api/reports/{report_id}/download` | 下载 XLSX 文件 |
| POST | `/api/reports/{report_id}/retry` | 重试失败的报告生成 |

报表按当前数据环境生成并持久化 `data_env`；`GET /api/reports` 按当前环境过滤，`external` 环境返回空列表；`POST /api/reports` 在 `external` 环境返回 400（不支持生成内部运营报表，请切换环境）。

## 6. 邮件（Microsoft Graph / SMTP）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/email/config` | 读取配置（密钥不返回明文，仅返回是否已配置）、能力状态与未就绪原因 |
| PUT | `/api/email/config` | 更新 `provider`（`graph` / `smtp`）、租户/客户端/密钥、SMTP 服务器/端口/加密/账号/授权码、发件人/收件人/白名单/模板/`dry_run`/`real_send_enabled` |
| POST | `/api/email/auth/url` | 生成 Microsoft OAuth 授权地址（含 state） |
| GET | `/api/email/auth/callback` | OAuth 回调（浏览器跳转），保存加密 refresh/access token |
| POST | `/api/email/disconnect` | 断开授权并清除 token |
| POST | `/api/email/test-connection` | 按当前发送方式测试连接：`smtp` 执行 SMTP 登录校验，`graph` 校验 `/me` 与令牌 |
| POST | `/api/email/preview` | Body `{"report_id","recipients":[],"cc":[],"subject","body"}`；返回 `subject/mode/recipients/cc/attachment{file_name,file_size}/simulated_notice/body`，不发送 |
| POST | `/api/email/send` | Body `{"report_id","recipients":[],"cc":[],"confirm_real_send":false,"idempotency_key"}`；默认 dry-run；真实发送需通过全部门禁（见下） |
| GET | `/api/email/logs` | 发送记录（mode/status/收件人/错误/request-id） |
| POST | `/api/email/logs/{log_id}/retry` | 重试失败发送记录 |

真实发送校验链：`dry_run=false` + `real_send_enabled=true` +（SMTP：`smtp_host`/`smtp_port`/`smtp_username`/`smtp_password` 完整；Graph：Azure 配置完整且 Outlook 已授权）+ 发件邮箱存在（SMTP 模式可回退为账号）+ `confirm_real_send=true` + 收件人/抄送命中白名单（如已配置）。任一不满足返回 400 并说明原因。`/api/email/config` 返回的 `capabilities.provider` 指示当前发送方式，`smtp_password_set`/`client_secret_set` 仅表示是否已加密保存，不返回明文。

## 7. 任务与定时调度

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/tasks` | 任务列表（状态/类型/时间筛选） |
| GET | `/api/tasks/{task_id}` | 任务详情（含 params/result/logs） |
| POST | `/api/tasks/{task_id}/retry` | 重试失败任务（返回新任务） |
| GET | `/api/jobs` | 定时任务列表（含 next_run_at、last_run 信息） |
| POST | `/api/jobs` | 创建定时任务：`name`、`job_type`（`report_generate|report_email|external_fetch`）、`schedule_type`（`daily|weekly|monthly`）、`time_of_day`、`day_of_week`/`day_of_month`、`job_config`、`enabled` |
| GET | `/api/jobs/{job_id}` | 定时任务详情 |
| PUT | `/api/jobs/{job_id}` | 更新定时任务 |
| DELETE | `/api/jobs/{job_id}` | 删除定时任务 |
| POST | `/api/jobs/{job_id}/run` | 立即执行（生成任务，不影响下次计划时间） |

任务通用返回：`{id, task_type, title, status, params, result, result_ref, error, idempotency_key, retry_of, created_at, started_at, ended_at, logs?}`。

## 8. 外部数据、演示数据与系统

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/data-sources` | 数据源列表（含配置、状态、最近结果） |
| PUT | `/api/data-sources/{code}` | 更新启用状态/配置；`world_bank` 的 `api_url` 必须为 `https://api.worldbank.org/` 开头 |
| POST | `/api/data-sources/{code}/refresh` | 触发抓取任务（异步） |
| GET | `/api/external/data` | 外部指标数据；返回 `source`、`indicators[]`（含 points/latest/count）、`total_points`、`note` |
| GET | `/api/demo/status` | 是否已加载演示数据、模拟数据标记、`data_mode` 与 as_of；`counts` 为 `is_simulated=1` 的模拟记录数 |
| POST | `/api/demo/seed` | 生成合成演示数据（幂等键可用）；仅替换 `is_simulated=1` 业务数据与 `data_env='simulated'` 的预警/MRP/报表，保留手动上传数据，完成后自动切换至 `simulated` 环境；返回 `task` |
| GET | `/api/system/status` | 系统状态：版本、时区、数据目录、磁盘、按当前环境统计的 `counts`（`external` 运营计数为 0）、`data_environment{mode,label,description,source}`、任务统计、邮件能力、数据源、最近导入/报表/任务、模拟标记 |

### 外部数据采集说明

- 数据源 `world_bank` 默认 `api_url=https://api.worldbank.org/v2/`，默认配置 15 项全球指标（制造 / 贸易 / 物流 / 宏观 / 风险分类，含 `NV.IND.MANF.KD`、`NV.IND.MANF.ZS`、`TG.VAL.TOTL.GD.ZS`、`BX.GSR.MRCH.CD`、`BM.GSR.MRCH.CD`、`LP.LPI.OVRL.XQ`、`FP.CPI.TOTL.ZG` 等）；抓取函数 `external.refresh_external` 使用 `httpx` 超时 25s 并带 User-Agent，并发请求各指标后统一按 `(source_code, indicator_code, observation_date)` upsert 到 `external_points`。
- 可通过 `POST /api/data-sources/world_bank/refresh` 手动触发，或创建 `job_type='external_fetch'` 的定时任务由调度器自动触发；失败写入 `data_sources.last_error`，支持重试且不影响内部核心功能。
- `GET /api/external/data` 返回 `source`、`indicators[]`（含 `category`/`points`/`latest`/`count`）、`total_points`、`note`；外部指标只作行业参考，不参与内部 KPI/MRP 计算，`external` 数据环境也不会把外部指标混入业务表。
