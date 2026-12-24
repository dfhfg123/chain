# 运维与部署说明

## 1. 运行架构

- 单进程 FastAPI 应用（`backend.app.main:app`）托管 API 与构建后的前端静态资源（`frontend/dist`）。
- 数据全部位于 `APP_DATA_DIR`（默认 `<repo>/data`）：
  - `chain.db`（SQLite，WAL 模式，可能伴随 `chain.db-wal` / `chain.db-shm`）
  - `uploads/` 上传原始文件
  - `reports/` 生成的 Excel 报表
  - `.secret_key`（首次启动自动生成，用于会话签名与邮件凭据 Fernet 加密；请勿丢失或泄露）
- 后台任务队列为进程内 `ThreadPoolExecutor(max_workers=2)`，任务状态持久化在 SQLite；调度器每 15 秒轮询一次到期定时任务。

> 由于任务队列与调度器是进程内的，生产环境请以 **单 worker 进程** 运行（多 worker 会各自启动调度器；虽然 `next_run_at` 条件抢占可防止重复执行，但任务队列不共享）。如需水平扩展，应将任务队列替换为外部队列（不在本版范围）。

## 2. 启动与停止

```bash
# 开发/单机启动（前台运行，关闭终端即停止）
scripts/run_dev.sh

# 后台启动（关闭终端后继续运行；日志 data/server.log，PID data/server.pid）
scripts/start_bg.sh
scripts/stop_bg.sh

# 或显式指定环境变量
APP_DATA_DIR=/var/lib/chain-data \
APP_ADMIN_PASSWORD='change-me' \
APP_TIMEZONE=Asia/Shanghai \
APP_PUBLIC_URL=https://chain.example.com \
PYTHONPATH=. .venv/bin/python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

停止：向进程发送 `SIGTERM` / `Ctrl+C`。强制退出后重新启动时，`fail_interrupted_tasks()` 会把仍处于 `pending/running` 的任务标记为失败（可重试），避免任务永久卡死。

前端独立开发模式（可选）：

```bash
cd frontend && npm run dev   # http://127.0.0.1:5173，/api 代理到 127.0.0.1:8000
```

## 3. 健康检查与监控

- `GET /api/health`：返回 `status`（`ok`/`degraded`）、`version`、`db`、`time`、`is_simulated`。可用于探针。
- `GET /api/system/status`（需登录）：磁盘、数据库与 WAL 大小、各表计数、运行中任务数、调度器状态、邮件能力与未就绪原因、最近导入/报表/任务。
- 日志：uvicorn 标准输出；任务执行日志持久化于 `task_logs`，可在「任务与调度」或 `GET /api/tasks/{id}` 查看。
- 常见排查：
  - 导入/报表任务失败：查看任务日志中的错误与逐行错误（`import_batches.errors_json`）。
  - 任务显示失败并提示“服务重启中断”：点击重试即可。
  - 外部数据源失败：系统管理中查看 `last_error`，不影响内部供应链分析；可重新抓取。
  - 邮件真实发送被拒：检查邮箱配置页的能力提示（未配置/未授权/未连通/dry-run/真实发送开关/发件邮箱/白名单/二次确认）。SMTP 模式先点「测试连接」；QQ 邮箱必须使用 16 位 SMTP 授权码而非登录密码，服务器 `smtp.qq.com`、端口 `465`（SSL）。

## 4. 备份与恢复

推荐停机或低峰期备份：

```bash
# 使用 sqlite 在线备份以包含 WAL 内容
sqlite3 "$APP_DATA_DIR/chain.db" ".backup '/backup/chain-$(date +%Y%m%d).db'"
tar -czf "/backup/chain-files-$(date +%Y%m%d).tgz" -C "$APP_DATA_DIR" uploads reports
```

恢复：停止服务 → 恢复 `chain.db`（删除旧 `-wal`/`-shm`）→ 恢复 `uploads/` 与 `reports/` → 启动服务。若 `.secret_key` 丢失，已有会话失效、邮件凭据无法解密，需要在邮箱配置中重新填写客户端密钥并重新授权。

## 5. 配置与凭据

| 配置 | 位置 | 说明 |
| --- | --- | --- |
| 数据目录 | `APP_DATA_DIR` | 需可写，建议独立磁盘并纳入备份 |
| 管理员密码 | `APP_ADMIN_PASSWORD` | 未设置时默认 `admin123`，登录后界面有提示；生产必须设置强密码 |
| 时区 | `APP_TIMEZONE` | 影响定时任务下次执行时间与页面展示 |
| 上传限制 | `APP_MAX_UPLOAD_MB` | 默认 20 MB |
| 回调前缀 | `APP_PUBLIC_URL` | 用于邮件 OAuth 重定向；需与 Azure 应用注册中的 Redirect URI 完全一致 |
| 邮件凭据 | 界面配置（数据库加密存储） | 客户端密钥、SMTP 授权码与 OAuth token 使用 Fernet 加密，不返回明文 |
| 外部数据源 | 界面配置 / `/api/data-sources/{code}` | World Bank API URL 必须 `https://api.worldbank.org/` 开头；可在「系统管理 → 外部行业数据」手动抓取，或在「任务与调度」创建 `external_fetch` 定时任务自动抓取（默认未启用） |
| 数据环境 | 页面右上角「数据环境」/ `PUT /api/data-environment` | 状态存于 `app_settings.data_environment`，仅支持 `simulated`/`manual`/`external`；切换只改变读取范围，不删除任何数据 |

安全建议：

1. 生产环境通过 HTTPS 反向代理暴露服务，并设置安全的 `APP_ADMIN_PASSWORD`。
2. 限制 `APP_DATA_DIR` 文件权限（建议 `700`/`600`），尤其是数据库与 `.secret_key`。
3. 保持邮件默认 dry-run；仅在完成测试并确认白名单后开启真实发送。
4. 定期清理 `uploads/`、`reports/` 历史文件并备份数据库。
5. 单管理员模式不适用于多租户/复杂权限场景（PRD 明确不在范围）。

## 6. 升级与重置

- 升级代码后执行 `scripts/setup.sh` 重新安装依赖并构建前端，重启服务；数据库为增量初始化（`CREATE TABLE IF NOT EXISTS` + 默认配置补齐）。
- 清空全部数据：停止服务后删除 `APP_DATA_DIR`（或仅删除 `chain.db*`、`uploads/`、`reports/`），启动时自动重建空库。
- 重新生成演示数据：系统管理页「加载模拟演示数据」或 `POST /api/demo/seed`（只重置 `is_simulated=1` 的模拟业务数据与 `data_env='simulated'` 的预警/MRP/报表，保留手动上传数据与主数据；加载后自动切换到 `simulated` 环境）。
- 升级迁移：启动时 `_run_migrations` 自动为 `mrp_runs`/`alerts`/`reports` 增加 `data_env`、回填历史模拟报告环境、为旧预警 `alert_key` 补 `simulated:` 前缀，并将旧业务事实表唯一约束升级为包含 `is_simulated`。升级前建议先用第 4 节方式备份数据库。

## 7. 性能与限制

- 数据规模定位为中小企业单机分析：SQLite + 应用层聚合，适合数万至数十万行导入；超大文件建议先拆分或提升 `APP_MAX_UPLOAD_MB` 并评估内存。
- 上传预览默认限制行数，避免大文件一次性渲染。
- 后台并发任务数固定为 2；大量并发导入/报表任务会排队执行。
- 外部公开数据抓取依赖外网，失败会记录并支持重试；不会阻塞/影响内部核心功能。
- 数据环境切换/演示数据重载：仅操作当前环境或模拟环境数据；手动上传数据（`is_simulated=0`）不会被演示数据重载删除；外部环境仅展示外部行业指标，内部业务读取为空。
- 外部采集边界：当前仅接入 World Bank WDI 宏观行业指标，不包含可映射到内部业务事实的供应链外部数据源；如需扩展，需新增数据源与实体映射/同步/质量规则（详见 README 第 8 节）。
