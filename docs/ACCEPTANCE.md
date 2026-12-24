# PRD v4 验收对照表（AC-01 ~ AC-14）

状态说明：**已完成** = 功能实现且有自动化测试或浏览器实测证据；**受外部凭据限制** = 代码链路完整、本地可控部分已验证，但依赖外部账号/凭据的最终真实链路未在本环境实测；**未完成** = 未实现。

| 编号 | 验收场景 | 状态 | 实现与验证证据 |
| --- | --- | --- | --- |
| AC-01 | CSV / XLSX 导入（上传、预览、映射、校验、提交、批次历史） | 已完成 | `POST /api/import/*` + 数据导入页面；pytest `test_api_flow.py` 覆盖 CSV 与 XLSX（多工作表预览与提交）、非法映射拒绝；浏览器完成 CSV 上传→预览→建议映射→校验→提交任务；`scripts/e2e_demo.py` 用 `demo_data/sample_orders.csv` 实测导入 3 行 0 错误 |
| AC-02 | 数据进入分析且重复导入不累计 | 已完成 | 业务键去重 + 跨批次 upsert；pytest 验证同文件重复行跳过、重复导入 `updated_rows` 增加而 `inserted_rows=0`、总行数不翻倍；实测任务 #6 重复导入 `inserted_rows=0, updated_rows=2`，日志完整、任务秒级完成；手动导入后自动切到 `manual` 环境，重导不累计且不覆盖模拟数据，切回 `simulated` 恢复原基线 |
| AC-03 | 供应链 KPI（订单/生产/库存/采购/供应商） | 已完成 | `analytics.py` 统一计算 + 看板各页面；pytest `test_analytics.py` 覆盖履约率、准时率、逾期、生产达成、库存低位、采购准时率、供应商合格率、缺失值与单位分组；浏览器各页面无错误渲染，实测订单履约率 53.66%、生产达成率 95.53%、采购准时率 57.14% |
| AC-04 | MRP 正常计算（单层 BOM、净需求、建议补货、共享库存、在途） | 已完成 | `mrp.py` + 库存与 MRP 页面；pytest `test_mrp.py` 验证单层展开含损耗、共享仓库存扣减、非共享库存排除、在途按承诺日所在周供应；实测 as_of 2026-12-23 8 周窗口 2026-12-21~2027-02-14 正常运行 |
| AC-05 | MRP 时间桶滚动结转 | 已完成 | 周桶 `opening_inventory`、`ending_inventory` 逐周结转；pytest 验证期末库存结转为下周期初、跨周需求与到货顺序、逾期在途进入首桶且不提前抵扣更早需求；浏览器周明细与溯源 Modal 验证 |
| AC-06 | MRP 异常处理（BOM 缺失 / 单位不兼容 / 安全库存或提前期缺失 / 无库存快照 / 加急） | 已完成 | 行级 `flags` + `issues` + `suggested_order_status`；pytest 覆盖四类异常；浏览器实测 BOM 缺失 2、参数缺失 32 行、加急 28 行、短缺 13 物料 / 78 行；单位不可换算行不强行计算 |
| AC-07 | 异常预警（库存低位 / MRP 短缺 / 采购延迟 / 订单逾期） | 已完成 | `alerts.py` 持久化 upsert 与自动 resolved；pytest 验证预警生成/状态流转/条件消失恢复；浏览器实测 90 条（low_stock 4 / mrp_shortage 78 / purchase_delay 4 / order_overdue 4），筛选、确认、解决正常 |
| AC-08 | 看板交互（筛选联动、图表、明细、N/A 与单位分组说明） | 已完成 | 总览/订单/生产/库存/采购/供应商页面全部接入真实 API；pytest 覆盖筛选条件与跨模块指标一致性；浏览器全路由巡检无 `.error-box`、无崩溃，筛选与图表联动正常；数量指标按单位分组并显示缺失原因 |
| AC-09 | 报表生成（日/周/月报、Excel 多 Sheet、下载） | 已完成 | `reports.py` + 报表页面；pytest 覆盖三类报表生成、Excel Sheet 名称与口径一致性、下载；实测日报 32 KB 可预览/下载；`scripts/e2e_demo.py` 生成日报并读取详情成功 |
| AC-10 | 邮件预览与发送（dry-run、真实发送开关、二次确认、白名单、日志） | 已完成（SMTP 链路已测试；Graph 受外部凭据限制） | 预览、模板渲染、dry-run 发送、发送日志、失败重试、白名单、真实发送二次确认与凭据门禁均已实现并通过 pytest 与浏览器实测；新增 SMTP 发送方式（QQ/163/企业邮箱，支持 SSL/STARTTLS、授权码 Fernet 加密、连接测试、附件与 Message-ID 记录），SMTP 真实发送链路已通过自动化测试（模拟 SMTP 握手）；Microsoft Graph OAuth 授权、token 刷新与 `sendMail` 链路代码完整，但本环境无 Azure 应用注册与 Outlook 授权凭据。配置步骤见 README 第 6 节 |
| AC-11 | 任务与调度（任务日志、失败重试、幂等、定时任务 CRUD、立即执行、中断恢复） | 已完成 | `tasks.py` / `scheduler.py` + 任务与调度页面；pytest 覆盖重试、幂等复用、调度时间计算、中断任务标记失败；修复了执行器日志与业务写锁自锁问题（日志复用事务连接并在失败回滚后补写）；实测定时任务下次执行时间与立即执行成功 |
| AC-12 | 外部数据隔离（外部失败不影响核心功能；独立展示来源与口径） | 已完成 | `external.py` + 系统管理外部数据区域 + 右上角三态数据环境；pytest 验证外部未抓取时 `/api/external/data`、看板与系统状态正常且指标独立存放；`external` 环境下内部看板/MRP/预警/报表为空且 `POST /api/mrp/run`、`POST /api/reports` 返回 400，外部指标不参与内部 KPI/MRP 计算；实测 World Bank 抓取任务 `success`，15 项指标共 990 个年度数据点（最新 `NV.IND.MANF.ZS` 2025 年 15.1447%），来源/口径在系统管理外部数据与外部环境提示条独立展示，且外部环境下各业务页按主题展示不同外部指标视图 |
| AC-13 | 全链路演示（演示数据 + 端到端步骤） | 已完成 | `POST /api/demo/seed` 一键生成带模拟标记数据且只替换模拟数据、保留手动上传数据并自动切到 `simulated` 环境；`scripts/e2e_demo.py` 自动跑通 登录→演示数据→CSV 导入→MRP→预警→日报→邮件预览/dry-run→定时任务→外部隔离；README 提供三类数据环境说明与浏览器分步演示步骤 |
| AC-14 | 干净环境启动（安装脚本、空数据目录初始化、健康检查、自动化测试） | 已完成 | `scripts/setup.sh` 创建 `.venv`/安装依赖/构建前端；`scripts/run_dev.sh` 自动初始化空数据目录；已用全新 `APP_DATA_DIR=/tmp/chain-e2e-test` 启动并通过健康检查与 e2e 脚本；`scripts/run_tests.sh` 30 项测试全部通过 |

## Definition of Done 对照

| 要求 | 状态 | 证据 |
| --- | --- | --- |
| 核心功能均有真实入口（非静态/假按钮） | 已完成 | 所有页面调用真实 API；导入、MRP、预警、报表、邮件、任务、调度、外部抓取、系统管理均落库可查 |
| KPI / 单位换算 / MRP 时间桶自动化测试 | 已完成 | `backend/tests/test_units_and_util.py`、`test_analytics.py`、`test_mrp.py` 等 30 项通过 |
| 通用合成演示数据与端到端步骤 | 已完成 | `demo_data/`、演示数据生成器、`scripts/e2e_demo.py`、README 第 4 节 |
| README / 配置 / 口径 / 运维文档 | 已完成 | `README.md`、`docs/API.md`、`docs/METRICS_AND_RULES.md`、`docs/OPERATIONS.md`、本文件 |
| 缺失值 N/A、单位分组不强行汇总 | 已完成 | 后端 `AggValue`/`RateValue` 结构 + 前端 `AggValue`/`RateValue` 渲染；单测覆盖 |
| 模拟数据显式标记 | 已完成 | `is_simulated`、`demo_meta.simulated_data`、界面横幅、报表/邮件提示 |
| 邮件默认 dry-run 且真实发送需显式开关 + 二次确认 + 白名单 | 已完成 | 后端多重门禁 + pytest；前端二次确认勾选；SMTP 真实发送链路已用模拟 SMTP 服务器通过自动化测试；Graph 真实发信受外部凭据限制 |

## 追加需求验收（三类数据模式与外部采集说明）

| 编号 | 追加需求 | 状态 | 实现与验证证据 |
| --- | --- | --- | --- |
| R-01 | 数据模式只保留三类：模拟数据、手动上传数据、外部真实数据 | 已完成 | `backend/app/services/data_env.py` 固定 `MODE_SIMULATED / MODE_MANUAL / MODE_EXTERNAL` 与 `MODE_META`；`GET /api/data-environment` 返回三态；`PUT /api/data-environment` 仅接受三值，非法值返回 400；pytest `test_data_env.py` 与浏览器实测覆盖切换、隔离与迁移 |
| R-02 | 页面右上角清晰的数据环境切换按钮 | 已完成 | 登录后全局顶栏右上角 `.env-switch`（显示当前环境标签与记录数）打开三态切换 Modal（描述/来源/记录数/更新时间/切换按钮/快捷入口）；每页顶部显示对应环境提示条；系统管理页新增「数据环境（三类数据来源）」卡片；ego-browser 实测 simulated→manual→external→simulated 切换与提示条更新正常 |
| R-03 | 三类数据互不混合，派生结果按环境隔离 | 已完成 | 看板/KPI/MRP/预警/报表/系统统计均按当前环境过滤；`mrp_runs`/`alerts`/`reports` 增加 `data_env`；业务事实表唯一约束含 `is_simulated` 允许同键跨环境共存；演示数据重载只替换模拟数据、保留手动上传；外部环境内部数据为空且禁止内部 MRP/报表；pytest 30 项通过 |
| R-04 | 说明外部数据自动采集实现、来源、方式、缺口与下一步 | 已完成（文档+实测） | README 第 8 节、`docs/FEATURES.md`、`docs/METRICS_AND_RULES.md`；世界银行 WDI 抓取（默认 15 项全球指标）通过手动 `POST /api/data-sources/world_bank/refresh` 与 `external_fetch` 定时任务触发；本机实测抓取任务成功、`external_points` 990 点；缺口为仅宏观行业指标、无可映射到内部业务事实的供应链外部源，默认未启用定时抓取任务 |

## 明确未完成 / 受限项

1. **真实发送实测范围**：已实现 SMTP（QQ/163/企业邮箱）与 Microsoft Graph 两种发送方式。SMTP 全链路（配置加密、连接测试、MIME 附件、Message-ID 日志）已通过自动化测试，使用者可在本地填写 QQ 邮箱授权码后真实发信；Graph 路径因交付环境缺少 Azure 租户应用凭据与可授权邮箱，只验证到预览 / dry-run / 门禁校验。配置步骤见 README 第 6 节。
2. **外部公开指标实时抓取依赖外网**：World Bank API 在联调时曾出现一次 TLS 读取中断，重试后成功；系统已记录 `last_error` 并支持重试，且不影响内部核心功能。当前外部源仅有行业背景指标，没有可映射到工厂/仓库/物料/订单/库存/采购的外部业务数据源；且默认未启用外部抓取定时任务，需要在「任务与调度」创建 `external_fetch` 任务或手动触发。
3. **不在 PRD 范围**：替代 ERP/MES/WMS/SRM、真实采购审批、高级 APS/多层 BOM/ML 预测、复杂 RBAC/多租户，均未实现（符合 PRD 边界）。
