# 供应链运营数据自动化分析平台

面向制造业的供应链运营数据分析平台：支持 CSV/Excel 数据接入、清洗与单位标准化、订单/生产/库存/采购/供应商 KPI、单层 BOM 滚动 MRP、异常预警、交互式看板、Excel 日/周/月报、邮件分发（Microsoft Graph / SMTP，预览 / dry-run / 真实发送）、任务与定时调度、系统运维管理，以及世界银行公开行业指标补充展示。

> 所有演示数据均为合成数据，写入时带有 `is_simulated=1` / `demo_meta.simulated_data=1` 标记，界面会显示模拟数据标识与说明，不会冒充真实企业数据。平台数据环境严格分为三类：**模拟数据 / 手动上传数据 / 外部真实数据**，可在页面右上角「数据环境」按钮切换，三类数据相互隔离、不会混合汇总。

## 1. 功能范围

| 模块 | 实现内容 |
| --- | --- |
| 数据接入 | CSV/XLSX 上传、工作表选择、数据预览、列类型识别、字段自动映射、映射校验、批次历史、错误/警告逐行反馈 |
| 数据处理 | 文本/编码清洗、日期/数字解析、单位换算（g/kg/吨、盒/件/箱）、主数据关联校验、重复键识别、幂等导入（重复导入更新不累加） |
| 供应链分析 | 订单履约/准时率、生产达成率、库存可用量/覆盖天数/周转、采购到货/准时率/延迟、供应商绩效；单位不可换算时按单位分组，缺失值显示 N/A 并说明原因 |
| MRP | 单层 BOM 展开（含损耗率）、共享仓库库存扣减、在途供应、周时间桶滚动结转、净需求、补货建议、建议下单日与加急标记、BOM 缺失/单位不兼容/安全库存与提前期缺失的风险标记、行级需求/供应溯源 |
| 异常预警 | 库存低位、MRP 短缺、采购延迟、订单逾期；按 `alert_key` 去重与自动恢复，支持 open / handled / resolved 状态 |
| 交互式看板 | 经营总览、订单、生产、库存/MRP、采购/供应商分析页面；筛选条件联动 KPI、图表与明细；数据全部来自统一分析逻辑 |
| 自动化报表 | 日报/周报/月报，按周期生成多 Sheet Excel（摘要、订单履约、生产达成、库存与 MRP、采购与供应商、异常预警、外部行业指标、口径与数据质量），可预览/下载 |
| 报表与邮件 | 支持 Microsoft Graph（Outlook / Microsoft 365）与 SMTP（QQ / 163 / 企业邮箱）两种发送方式；OAuth 授权、模板渲染、预览确认、dry-run 演练、真实发送二次确认与白名单、发送记录与失败重试；凭据 Fernet 加密存储 |
| 任务与系统管理 | 持久化任务状态/日志/重试、失败中断恢复、定时任务（日报/周报/月报生成、邮件分发、外部数据抓取）启停与立即执行、数据源配置、系统状态与磁盘统计 |
| 外部行业数据 | World Bank WDI 公开指标抓取、来源/口径/趋势展示；外部服务失败不影响内部供应链核心功能 |
| 演示数据 | 一键生成可重复、带模拟标记的合成演示数据（工厂/仓库/产品/物料/供应商/客户/订单/生产计划/BOM/库存/采购）；仅替换模拟数据，保留手动上传数据 |
| 数据环境 | 三类数据来源（模拟数据 / 手动上传数据 / 外部真实数据）右上角切换、每类记录数与更新时间展示、派生结果按环境隔离、基础主数据按编码共享；外部环境下提供独立外部数据视图 |
| 交互体验 | 可收起/展开侧边栏（桌面端图标模式，状态持久化）、自研统一 `Select` 下拉组件（键盘/定位/选中态）、响应式布局 |

不在范围：替代 ERP/MES/WMS/SRM、真实采购审批、高级 APS/多层 BOM/ML 预测、复杂 RBAC/多租户。

## 2. 技术栈与目录

- 后端：Python 3.12、FastAPI、原生 SQLite（WAL）、`ThreadPoolExecutor` 持久化任务队列、openpyxl、httpx、cryptography
- 前端：React 18、Vite 6、Recharts、lucide-react、原生 CSS（无 UI 框架）
- 认证：单管理员（默认密码 `admin123`，可用 `APP_ADMIN_PASSWORD` 覆盖），HMAC 签名会话，支持 Cookie 与 Bearer Token

```
backend/
  app/
    main.py            # FastAPI 入口与全部 API 路由、静态资源托管
    db.py              # SQLite Schema 与连接管理
    auth.py            # 单管理员认证
    config.py / util.py / security.py
    services/          # etl / analytics / mrp / alerts / reports / email_service
                       # scheduler / tasks / executors / external / demo_data / data_env / system
  tests/               # pytest 自动化测试（单位、KPI、MRP、API 全链路）
frontend/
  src/pages/           # Dashboard / Orders / Production / InventoryMrp / Purchase /
                       # Alerts / ReportsEmail / Jobs / DataImport / System / Login
  src/components/      # UI 组件、图表、筛选栏
  dist/                # 构建产物（由后端直接托管）
demo_data/             # 合成示例导入文件（销售订单 CSV + 手动上传演示数据包）
scripts/               # setup.sh / run_dev.sh / start_bg.sh / stop_bg.sh / run_tests.sh / e2e_demo.py
docs/                  # API、业务口径、验收对照与运维说明
```

## 3. 快速开始

环境要求：macOS / Linux，Python 3.12+，Node.js 20+（已验证 Node 24 / npm 11）。

```bash
git clone <repo> && cd chain
chmod +x scripts/*.sh
scripts/setup.sh        # 创建 .venv、安装依赖、构建前端
scripts/run_dev.sh      # 启动服务（前台运行，默认 http://127.0.0.1:8000）
scripts/start_bg.sh      # 后台启动服务（关闭终端后仍在运行，日志 data/server.log）
scripts/stop_bg.sh       # 停止后台服务
```

打开 <http://127.0.0.1:8000/>，默认密码 `admin123`。登录后页面右上角显示当前「数据环境」（模拟数据 / 手动上传数据 / 外部真实数据）及记录数，点击可打开三态切换面板。

### 三类数据环境（右上角「数据环境」）

| 环境 | 数据来源 | 标记与范围 | 使用方式 |
| --- | --- | --- | --- |
| 模拟数据（`simulated`） | 系统内置合成演示数据生成器 | 业务事实表 `is_simulated=1`；`demo_meta.simulated_data=1` | 系统管理 → 演示数据 →「加载模拟演示数据」；加载/重载只替换模拟数据，不会删除手动上传数据，完成后自动切到本环境 |
| 手动上传数据（`manual`） | CSV / XLSX 手工导入 | 业务事实表 `is_simulated=0` | 数据导入页上传、预览、映射、校验并提交；提交后自动切到本环境（导入可显式传 `is_simulated=true` 归入模拟数据） |
| 外部真实数据（`external`） | World Bank WDI 公开 API 自动采集 | 仅 `external_points` 指标点，不写入业务事实表 | 系统管理 → 外部行业数据 → 触发抓取；外部环境仅展示行业参考指标（外部数据总览与各内部页面的外部说明/指标视图），内部看板 / MRP / 预警 / 报表不读取业务事实数据，也不会与内部运营数据混合汇总 |

隔离规则：

- 切换环境只改变看板、MRP、预警、报表与任务历史的**读取范围**；`mrp_runs` / `alerts` / `reports` 按 `data_env` 分别存储，预警键按环境前缀隔离（如 `simulated:low_stock:...`）。
- 业务唯一键按环境隔离（唯一约束包含 `is_simulated`），同一订单号/计划号可分别存在于模拟数据与手动上传数据中，互不覆盖。
- 基础主数据（工厂、仓库、产品、物料、供应商、客户）按编码共享/复用，不因切换而丢失。
- 外部环境禁止运行内部 MRP 与生成内部运营报表（接口返回 400 并提示切换环境），避免把行业背景指标混入内部计算。

生产/自定义部署：

```bash
APP_DATA_DIR=/var/lib/chain-data \
APP_ADMIN_PASSWORD='<strong-password>' \
APP_TIMEZONE=Asia/Shanghai \
APP_PUBLIC_URL=https://chain.example.com \
APP_PORT=8000 \
scripts/run_dev.sh
```

> 关闭终端后服务会被一并关闭，导致页面报「无法连接后端服务」。需要长期运行时请用 `scripts/start_bg.sh` 后台启动，停止用 `scripts/stop_bg.sh`。
>
> 建议使用 `scripts/run_dev.sh` 或等效的 `uvicorn backend.app.main:app --host 0.0.0.0 --port 8000` 启动（需 `PYTHONPATH=.`）。首次启动自动初始化 SQLite 数据库、默认单位换算与邮件配置（默认 dry-run）。

### 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `APP_DATA_DIR` | `<repo>/data` | 数据目录（SQLite、上传文件、生成的 Excel、加密密钥） |
| `APP_TIMEZONE` | `Asia/Shanghai` | 定时任务时区 |
| `APP_ADMIN_PASSWORD` | `admin123` | 管理员密码；未设置时界面会提示默认密码 |
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8000` | 仅 `scripts/run_dev.sh` 使用 |
| `APP_MAX_UPLOAD_MB` | `20` | 单个上传文件大小上限 |
| `APP_PUBLIC_URL` | `http://localhost:8000` | 邮件 OAuth 回调地址前缀与页面跳转地址 |

## 4. 演示步骤（可重复）

### 方式 A：浏览器全流程

1. 登录后进入 **系统管理 → 演示数据**，点击「加载模拟演示数据」并二次确认（生成模拟标记数据）。界面顶部出现模拟数据提示，右上角数据环境显示「模拟数据」。加载/重载只会替换模拟数据，不会删除手动上传数据。
2. 进入 **数据导入**，选择数据集（如「销售订单」），上传 `demo_data/sample_orders.csv`（或任意 CSV/XLSX）。如需完整演示「手动上传数据」环境，上传 `demo_data/manual_upload/演示数据_手动上传.xlsx`（11 张工作表、约 278 行）后点「一键按顺序导入全部工作表」，或按 `demo_data/manual_upload/README.md` 逐张工作表导入，依次预览 → 自动映射/调整映射 → 校验映射 → 提交导入；提交后自动切换到「手动上传数据」环境，在「批次历史」查看新增/更新/跳过/错误统计。可在右上角「数据环境」随时切回「模拟数据」或「外部真实数据」。
3. 进入 **库存与 MRP**，点击「运行 MRP」（默认计划窗口 8 周，as_of 可选）；查看短缺汇总、工厂物料周明细、点击任意周明细行查看需求来源与在途供应溯源。可切换历史运行记录。
4. 进入 **异常预警**，按类型/状态筛选，确认（handled）或解决（resolved）；再次刷新预警时已恢复的预警自动标记 resolved。
5. 进入各分析页面（订单 / 生产 / 库存 / 采购 / 供应商 / 总览），调整日期、工厂、客户、物料、供应商等筛选条件，KPI、图表与明细联动刷新；注意单位分组与 N/A 说明。
6. 进入 **报表与邮件**：「生成报表」选择日/周/月报并生成；预览/下载 Excel；对报告执行「预览邮件」→ 填写收件人 →「发送邮件」（默认 dry-run，需勾选确认）。
7. 进入 **任务与调度**：查看任务状态与日志、失败重试、新建定时任务（日报生成/邮件分发/外部抓取）、立即执行或启停。
8. 进入 **系统管理**：查看系统状态与三类数据环境记录数；在外部数据源区域触发世界银行公开指标抓取并查看外部行业指标来源与口径；右上角切换到「外部真实数据」可验证外部指标独立展示、内部运营指标不读取；外部环境下不同页面按业务主题展示对应外部指标（订单→贸易需求、生产→制造景气、库存→物流环境、采购→进口与成本、预警→宏观风险、报表→外部指标对照表），不再所有页面展示相同内容。

> 外部数据自动采集：已实现 World Bank WDI 抓取链路（`external.refresh_external`，`external_points` 落库），支持手动触发（`POST /api/data-sources/world_bank/refresh`）和定时任务 `job_type=external_fetch` 自动触发；当前默认不启用定时抓取，需要在「任务与调度」新建启用，或随时手动触发一次。详细来源、限制与下一步见第 8 节。

### 方式 B：命令行端到端脚本

先启动服务，再执行：

```bash
.venv/bin/python scripts/e2e_demo.py --base-url http://127.0.0.1:8000
```

脚本自动完成：登录 → 加载演示数据 → 上传导入示例 CSV → 运行 MRP → 查看预警 → 生成日报 → 邮件预览与 dry-run 发送 → 创建并立即执行定时任务 → 检查外部数据隔离。

## 5. 测试

```bash
scripts/run_tests.sh
```

当前自动化测试覆盖（30 项，全部通过）：

- 单位换算、缺失值解析、数量按单位分组不强行汇总
- 订单履约率/准时率/逾期/单位异常/缺失交付日期
- 生产达成率/缺少实际产量/草稿排除
- 库存低位、可用库存单位分组
- 采购准时率/在途/取消排除、供应商合格率
- MRP 正常滚动结转、晚到在途不抵扣早期需求、逾期在途入首桶、非共享库存排除
- MRP BOM 缺失、单位无法换算、安全库存/提前期缺失风险标记
- CSV 导入（含文件内重复、重复导入更新不累加、任务日志）、XLSX 导入（工作表）、错误映射校验
- 认证保护、MRP/预警/看板筛选一致性、日/周/月报生成与 Excel Sheet 校验、报表下载
- 邮件预览不发送、dry-run、真实发送二次确认与凭据门禁、收件人白名单
- 定时任务创建/停用/立即执行/删除、任务失败重试与幂等、重启用中断任务恢复、下次执行时间计算
- 外部数据隔离：外部未抓取时内部核心功能正常；外部环境下内部看板/MRP/预警/报表为空且禁止内部 MRP/报表
- 三类数据环境：环境切换、模拟数据与手动上传数据同业务键共存、演示数据重载保留手动数据、历史库 `data_env` 迁移与 `alert_key` 前缀迁移

## 6. 邮件真实发送配置步骤（Microsoft Graph / SMTP）

系统默认处于 **dry-run 演练模式**，预览与发送均不会实际发出邮件。真实发送需要同时满足以下全部条件：

1. 发送方式配置完整且已通过连接测试/授权。
2. 关闭 `dry_run` 并开启 `real_send_enabled`。
3. 已填写发件邮箱（SMTP 模式下可留空，默认使用 SMTP 账号）。
4. 发送时前端强制勾选二次确认（后端校验 `confirm_real_send=true`）。
5. 收件人/抄送必须命中白名单（如配置了白名单）。

### 6.1 方式一：QQ 邮箱 SMTP（推荐，免费）

QQ 邮箱 SMTP 参数：服务器 `smtp.qq.com`，端口 `465`，加密方式 `SSL`（也支持 `587` + `STARTTLS`），账号为完整 QQ 邮箱地址，密码为 QQ 邮箱生成的 **16 位 SMTP 授权码**（不是 QQ 登录密码）。

1. 电脑浏览器登录 `https://mail.qq.com` → 右上角「设置」→「账户」→ 找到「POP3/IMAP/SMTP/Exchange/CardDAV/CalDAV 服务」。
2. 开启「IMAP/SMTP 服务」（或「POP3/SMTP 服务」），按提示完成短信验证并生成授权码。
3. 进入平台 **报表与邮件 → 邮箱配置**，发送方式选择「SMTP 邮箱（QQ / 163 / 企业邮箱）」。
4. 填写 SMTP 服务器 `smtp.qq.com`、端口 `465`、加密方式 `SSL`、SMTP 账号（完整邮箱地址）、SMTP 授权码，并保存。
5. 点击「测试连接」，提示连接成功即表示 SMTP 认证可用。
6. 配置收件人白名单（建议第一封真实邮件只发给自己），关闭 `dry_run`、开启「允许真实发送开关」。
7. 在「邮件分发」选择报告 → 预览邮件 → 发送邮件 → 勾选二次确认执行真实发送；结果与 Message-ID 写入「发送记录」。

> 163 邮箱参数：`smtp.163.com`、SSL `465`，同样使用客户端授权码；企业邮箱按管理员提供的 SMTP 参数填写。也可继续使用 Microsoft Graph 路径。

### 6.2 方式二：Microsoft Graph（Outlook / Microsoft 365）

1. 在 Azure 门户注册应用（Microsoft Entra ID → 应用注册），记录 **租户 ID**、**客户端 ID**，创建 **客户端密钥**。
2. 在「API 权限」中添加 Microsoft Graph 委托权限 `User.Read`、`Mail.Send`、`offline_access` 并授予管理员同意。
3. 在「身份验证」中添加重定向 URI：`${APP_PUBLIC_URL}/api/email/auth/callback`（本地默认 `http://localhost:8000/api/email/auth/callback`）。
4. 进入平台 **报表与邮件 → 邮箱配置**，发送方式选择「Microsoft Graph」，填写租户 ID、客户端 ID、客户端密钥、发件邮箱、允许收件人白名单（可选默认收件人/抄送/模板），保存。
5. 点击『连接 Outlook』跳转微软登录并同意授权；回调成功后显示已连接账号。可在界面点击「测试连接」校验 Graph。
6. 关闭 `dry_run` 并开启 `real_send_enabled`；发送时前端强制勾选二次确认（后端校验 `confirm_real_send=true`），且收件人/抄送必须命中白名单（如配置了白名单）。
7. 每次发送（dry-run / real）都会写入发送记录并保留 Graph 返回状态或 request-id（SMTP 模式记录 Message-ID）；失败可在发送记录中重试。

> 说明：SMTP 与 Graph 两条发送链路均已实现并通过自动化测试（含模拟 SMTP 握手的完整真实发送流程）；Graph 路径的真实发信仍依赖外部 Azure 应用与邮箱授权凭据，交付环境未配置真实凭据；SMTP 路径由使用者在本地填写 QQ 邮箱授权码后即可真实发信。

## 7. 数据口径与安全约束

- 缺失值统一显示 N/A 并给出原因；不同计量单位无换算关系时按单位分组展示，不强行汇总（后端返回 `value/groups/unavailable_reason`）。
- 演示数据与导入数据分别通过 `is_simulated` 标记；界面与报表/邮件摘要展示模拟数据提示。
- 数据环境三态隔离：模拟数据（`is_simulated=1`）、手动上传数据（`is_simulated=0`）、外部真实数据（仅 `external_points`）；外部公开指标只作行业参考，不与内部运营数据混合汇总。
- 邮件默认 dry-run；真实发送需 `dry_run=false` + `real_send_enabled=true` + 已授权/已配置并连通（Graph 或 SMTP） + 发件邮箱 + `confirm_real_send=true` + 白名单校验；客户端密钥、SMTP 授权码与 token 使用 Fernet 加密存储。
- 任务幂等：导入、MRP、报表、邮件等支持 `idempotency_key` 复用；定时任务通过数据库条件更新抢占执行槽位，重复触发不会重复执行副作用。
## 8. 外部数据自动采集说明（来源、方式与边界）

- **已实现采集链路**：数据源 `data_sources.code='world_bank'`，`external.refresh_external()` 通过 `httpx` 调用 World Bank WDI 公开 API：`https://api.worldbank.org/v2/country/WLD/indicator/{indicator}?format=json&per_page=100`（超时 25s，带 User-Agent），默认抓取 15 项全球指标（覆盖制造、贸易、物流、宏观与风险：制造业增加值/占比、工业/农业占比、商品贸易与进出口、商品出口额/进口额、高技术出口占比、物流绩效指数、通胀率、失业率、全球 GDP 与人口），并发请求后写入 `external_points`（唯一键 `source_code + indicator_code + observation_date`，含 `fetched_at` 与指标分类）。
- **触发方式**：① 系统管理 → 外部行业数据 → 抓取（`POST /api/data-sources/world_bank/refresh`，后台任务，前端 `pollTask` 轮询）；② 定时任务 `job_type='external_fetch'`（每日/每周/每月周期，调度器自动提交抓取任务）；③ `PUT /api/data-sources/world_bank` 可配置启用/禁用、`api_url`、指标列表。抓取失败记录 `last_error` 并支持重试，不影响内部核心功能。
- **边界/缺口**：当前外部数据源只有行业背景指标（World Bank WDI），**不存在可映射到工厂/仓库/物料/订单/库存/采购的外部业务事实数据源**；外部环境下内部运营看板为空，不混合汇总。下一步如需真实外部业务数据，需新增供应商/物流/LME 等外部 API 数据源与实体映射规则（如供应商主数据匹配、物料编码映射、时区/币种/单位换算、增量同步与冲突处理），并补充对应数据质量与权限治理。
- **实测**：本机已触发一次 World Bank 抓取，任务 `success`，15 项指标共 990 个年度数据点（每项 66 个年度观测）；最新年度值优先取最近一个非空观测，例如 `NV.IND.MANF.ZS` 2025 年 15.1447%、`NV.IND.MANF.KD` 2024 年 14.81 万亿美元（不变价）、`LP.LPI.OVRL.XQ` 2022 年 3.0 分。

- 页面功能说明（用户版）见 [docs/USER_GUIDE.md](docs/USER_GUIDE.md)，功能清单见 [docs/FEATURES.md](docs/FEATURES.md)，详细口径见 [docs/METRICS_AND_RULES.md](docs/METRICS_AND_RULES.md)，API 说明见 [docs/API.md](docs/API.md)，PRD 验收对照见 [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)，运维说明见 [docs/OPERATIONS.md](docs/OPERATIONS.md)。
