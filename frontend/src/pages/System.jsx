import React, { useEffect, useState } from 'react'
import {
  Activity, AlertTriangle, CheckCircle2, Clock, Database, ExternalLink, FileSpreadsheet,
  Globe2, HardDrive, History, Mail, PlayCircle, RefreshCw, RotateCw, Server, ShieldCheck,
  Sparkles, Trash2, XCircle, PlusCircle, Settings, UploadCloud,
} from 'lucide-react'
import { api, pollTask } from '../api'
import { fmtBytes, fmtDateTime, fmtNum } from '../format'
import { useLoad } from '../hooks'
import { TrendChart } from '../components/Charts'
import {
  Badge, Button, Card, DataTable, Empty, ErrorBox, Field, Kpi, Modal, Notice, SectionTitle,
  Segmented, Spinner, Toggle, REPORT_TYPE_LABELS, cx,
} from '../components/Ui'

const TASK_TYPE_LABELS = {
  etl_import: '数据导入', mrp_compute: 'MRP 计算', report_generate: '报表生成',
  email_send: '邮件发送', scheduled_job: '定时任务', external_fetch: '外部数据抓取', demo_seed: '演示数据加载',
}
const TASK_STATUS = { pending: '排队中', running: '执行中', success: '成功', failed: '失败', cancelled: '已取消', skipped: '已跳过' }
const TASK_TONE = { pending: 'neutral', running: 'amber', success: 'teal', failed: 'danger', cancelled: 'neutral', skipped: 'neutral' }

export default function System({ meta, env, refreshTick, notify, onDataChanged, onOpenEnv }) {
  const [tab, setTab] = useState('overview')
  const [initialTab] = useState('overview')
  const tasksRes = useLoad(() => api('/tasks', { params: { limit: 100 } }), [refreshTick])
  const sysRes = useLoad(() => api('/system/status'), [refreshTick, tab === 'overview'])
  return (
    <div className="page">
      <SectionTitle eyebrow="SYSTEM & DATA GOVERNANCE" title="系统管理"
        desc="监控系统运行状态、后台任务队列、数据源与演示数据；失败任务可重试，外部行业指标来自 World Bank 公开 API。"
        actions={<Button icon={RefreshCw} onClick={() => { sysRes.reload(true); tasksRes.reload(true) }}>刷新全部</Button>} />
      <div className="page-tabs">
        <Segmented value={tab} onChange={setTab} options={[
          { value: 'overview', label: '系统与演示数据' },
          { value: 'tasks', label: '任务与日志', count: tasksRes.data?.tasks?.length },
          { value: 'external', label: '外部行业数据' },
        ]} />
      </div>
      {tab === 'overview' && <OverviewTab sysRes={sysRes} meta={meta} env={env} notify={notify} onDataChanged={onDataChanged} navigateTab={setTab} onOpenEnv={onOpenEnv} />}
      {tab === 'tasks' && <TasksTab tasksRes={tasksRes} notify={notify} />}
      {tab === 'external' && <ExternalTab notify={notify} />}
    </div>
  )
}

function OverviewTab({ sysRes, meta, env, notify, onDataChanged, navigateTab, onOpenEnv }) {
  const s = sysRes.data
  const demoRes = useLoad(() => api('/demo/status'), [sysRes.data?.server_time])
  const [seedOpen, setSeedOpen] = useState(false)
  const [seedDate, setSeedDate] = useState(meta?.today || '')
  const [seedAck, setSeedAck] = useState(false)
  const [seeding, setSeeding] = useState(false)

  async function seed() {
    if (!seedAck) { notify('请确认将替换模拟演示数据并写入模拟数据', 'error'); return }
    setSeeding(true)
    try {
      const res = await api('/demo/seed', { method: 'POST', body: { as_of: seedDate || undefined, idempotency_key: crypto.randomUUID() } })
      const t = await new Promise((resolve) => pollTask(res.task.id, resolve))
      if (t.status !== 'success') throw new Error(t.error || '演示数据加载失败')
      notify('模拟演示数据已加载，分析看板已刷新')
      setSeedOpen(false)
      setSeedAck(false)
      await sysRes.reload(true)
      if (onDataChanged) onDataChanged()
    } catch (e) { notify(e.message, 'error') } finally { setSeeding(false) }
  }

  if (sysRes.error) return <ErrorBox error={sysRes.error} onRetry={() => sysRes.reload()} />
  if (!s) return <Spinner label="加载系统状态…" />

  const counts = s.counts
  const storageRows = [
    { label: 'SQLite 数据库', size: s.app.db_size_bytes + s.app.db_wal_size_bytes, extra: `WAL ${fmtBytes(s.app.db_wal_size_bytes)}`, total: null },
    { label: '上传文件', size: s.storage.uploads.size_bytes, extra: `${s.storage.uploads.files} 个文件`, total: null },
    { label: '报表文件', size: s.storage.reports.size_bytes, extra: `${s.storage.reports.files} 个文件`, total: null },
    { label: '磁盘可用', size: s.app.disk_free_bytes, extra: `共 ${fmtBytes(s.app.disk_total_bytes)}`, total: s.app.disk_total_bytes },
  ]

  const ENV_ICONS = { simulated: Sparkles, manual: UploadCloud, external: Globe2 }
  const envMode = env?.current || s.data_environment?.mode || 'simulated'
  const envLabel = env?.current_label || s.data_environment?.label || envMode

  return (
    <>
      <div className="kpi-grid kpi-grid-6">
        <Kpi label="服务版本" icon={Server} tone="teal" value={s.app.version} sub={s.app.server_time ? fmtDateTime(s.app.server_time) : s.app.timezone} />
        <Kpi label="数据更新时间" icon={Database} tone="default" value={<span className="mono small-kpi">{fmtDateTime(s.data_updated_at)}</span>} sub={`当前环境：${envLabel}`} />
        <Kpi label="订单行" icon={FileSpreadsheet} tone="teal" value={counts.sales_orders} sub={`生产计划 ${counts.production_plans} 行`} />
        <Kpi label="SKU / 物料" icon={Activity} tone="amber" value={`${counts.products} / ${counts.materials}`} sub={`BOM ${counts.bom_lines} 行`} />
        <Kpi label="异常预警" icon={AlertTriangle} tone={counts.open_alerts > 0 ? 'danger' : 'teal'} value={counts.open_alerts} sub={`全部记录 ${counts.alerts} 条`} />
        <Kpi label="运行中任务" icon={PlayCircle} tone={s.running_tasks > 0 ? 'amber' : 'default'} value={s.running_tasks} sub={`累计任务 ${counts.tasks}`} />
      </div>
      <Card title="数据环境（三类数据来源）" subtitle="模拟数据 / 手动上传数据 / 外部真实数据 相互隔离；切换只改变看板、MRP、预警与报表的读取范围"
        actions={<Button size="sm" icon={RefreshCw} onClick={onOpenEnv}>切换数据环境</Button>}>
        {env ? (
          <>
            <div className="env-cards compact">
              {env.modes.map((m) => {
                const Icon = ENV_ICONS[m.key] || Database
                const active = m.key === env.current
                return (
                  <div key={m.key} className={cx('env-card', active && 'active', `env-card-${m.key}`)}>
                    <div className="env-card-head">
                      <span className={cx('env-card-icon', `tone-${m.key === 'simulated' ? 'amber' : m.key === 'manual' ? 'teal' : 'violet'}`)}><Icon size={16} /></span>
                      <div className="env-card-title">
                        <b>{m.label}</b>
                        <small>{m.source}</small>
                      </div>
                      {active && <Badge tone={m.key === 'simulated' ? 'amber' : m.key === 'manual' ? 'teal' : 'violet'} dot>当前</Badge>}
                    </div>
                    <div className="env-card-meta">
                      <span>记录数 <b>{m.total_records}</b></span>
                      <span>{m.ready ? '已有数据' : '暂无数据'}</span>
                    </div>
                  </div>
                )
              })}
            </div>
            <div className="env-modal-note">{env.note}</div>
          </>
        ) : <Spinner label="加载数据环境…" />}
      </Card>
      <div className="grid-1-2">
        <Card title="应用与运行环境">
          <div className="kv-list">
            <div><span>应用名称</span><b>{s.app.name}</b></div>
            <div><span>时区</span><b>{s.app.timezone}</b></div>
            <div><span>Python</span><b>{s.app.python}</b></div>
            <div><span>运行平台</span><b className="small-text">{s.app.platform}</b></div>
            <div><span>数据目录</span><b className="mono small-text">{s.app.data_dir}</b></div>
            <div><span>数据库路径</span><b className="mono small-text">{s.app.db_path}</b></div>
            <div><span>最大上传</span><b>{s.max_upload_mb} MB</b></div>
          </div>
        </Card>
        <Card title="存储占用">
          <div className="storage-list">
            {storageRows.map((r) => {
              const pct = r.total ? Math.min(100, (r.size / r.total) * 100) : null
              return (
                <div className="storage-row" key={r.label}>
                  <div className="storage-head"><b><HardDrive size={14} /> {r.label}</b><span>{fmtBytes(r.size)}{r.extra ? ` · ${r.extra}` : ''}{pct !== null ? ` · 已用 ${pct.toFixed(1)}%` : ''}</span></div>
                  {pct !== null && <div className="storage-bar"><span style={{ width: `${pct}%` }} /></div>}
                </div>
              )
            })}
          </div>
          <div className="kv-list compact">
            <div><span>最近导入</span><b>{s.last_import ? `#${s.last_import.id} ${s.last_import.dataset_type} · ${s.last_import.status}` : 'N/A'}</b></div>
            <div><span>最近报表</span><b>{s.last_report ? `#${s.last_report.id} ${s.last_report.period_label || s.last_report.report_type} · ${s.last_report.status}` : 'N/A'}</b></div>
            <div><span>最近任务</span><b>{s.last_task ? `#${s.last_task.id} ${TASK_TYPE_LABELS[s.last_task.task_type] || s.last_task.task_type} · ${s.last_task.status}` : 'N/A'}</b></div>
          </div>
        </Card>
      </div>
      <div className="grid-2">
        <Card title="调度器与邮件能力"
          actions={<Button size="sm" variant="ghost" onClick={() => navigateTab('tasks')}>查看任务</Button>}>
          <div className="status-grid">
            <div className={cx('status-tile', s.scheduler?.running ? 'ok' : 'warn')}>
              <span>后台调度器</span><b>{s.scheduler?.running ? '运行中' : '未运行'}</b>
              <small>时区 {s.scheduler?.timezone || '—'} · 每 {s.scheduler?.tick_seconds || '—'} 秒检查</small>
            </div>
            <div className={cx('status-tile', s.email?.can_real_send ? 'ok' : 'info')}>
              <span>邮件发送模式</span><b>{s.email?.mode || '—'}</b>
              <small>{s.email?.can_real_send ? `真实发送已就绪 · ${s.email?.provider === 'smtp' ? 'SMTP' : 'Microsoft Graph'} · ${s.email?.account_email || ''}` : (s.email?.real_send_blockers?.[0] || 'dry-run 演练')}</small>
            </div>
            <div className={cx('status-tile', envMode === 'simulated' ? 'warn' : envMode === 'external' ? 'info' : 'ok')}>
              <span>数据环境</span><b>{envLabel}</b>
              <small>{envMode === 'simulated' ? ((s.demo_meta?.demo_loaded_at || s.demo_meta?.seeded_at) ? `模拟数据写入于 ${fmtDateTime(s.demo_meta.demo_loaded_at || s.demo_meta.seeded_at)}` : '尚未加载演示数据') : envMode === 'manual' ? '仅统计 CSV / XLSX 导入数据' : '仅展示外部公开行业指标'}</small>
            </div>
            <div className={cx('status-tile', s.scheduler?.enabled_jobs > 0 ? 'info' : 'ok')}>
              <span>定时任务</span><b>{counts.enabled_jobs} 启用 / {counts.scheduled_jobs} 个</b>
              <small>下次执行由 next_run_at 自动触发</small>
            </div>
          </div>
          <div className="table-wrap">
            <DataTable dense columns={[
              { key: 'code', title: '数据源', render: (r) => <b>{r.code}</b> },
              { key: 'status', title: '状态', render: (r) => <Badge tone={r.status === 'ready' ? 'teal' : r.status === 'error' ? 'danger' : 'neutral'}>{r.status}</Badge> },
              { key: 'last', title: '最近更新', render: (r) => <span className="mono small-text">{fmtDateTime(r.last_run_at)}</span> },
              { key: 'error', title: '错误', render: (r) => r.last_error ? <span className="text-danger small-text">{String(r.last_error).slice(0, 40)}</span> : '—' },
            ]} rows={s.data_sources || []} rowKey={(r) => r.code} />
          </div>
        </Card>
        <Card title="演示数据与业务数据重置"
          actions={<Button size="sm" variant="ghost" onClick={() => navigateTab('external')}>外部数据</Button>}>
          {demoRes.data && (
            <>
              <Notice tone={demoRes.data.is_simulated ? 'amber' : 'info'} icon={demoRes.data.is_simulated ? AlertTriangle : Sparkles}>
                {demoRes.data.note} 当前环境为「{envLabel}」。{demoRes.data.is_simulated ? `模拟数据写入时间：${(meta?.demo_meta?.demo_loaded_at || meta?.demo_meta?.seeded_at) ? fmtDateTime(meta?.demo_meta?.demo_loaded_at || meta?.demo_meta?.seeded_at) : '—'}。` : '展示的为模拟数据记录数（不影响手动上传数据）。'}
              </Notice>
              <div className="demo-grid">
                {Object.entries(demoRes.data.counts).map(([k, v]) => (
                  <div key={k} className="demo-count"><span>{k}</span><b>{v}</b></div>
                ))}
              </div>
            </>
          )}
          <div className="demo-actions">
            <div>
              <b>加载内置模拟演示数据</b>
              <p>仅替换 is_simulated=1 的模拟业务数据（订单/生产计划/BOM/库存快照/采购订单）与模拟环境的预警、MRP 运行记录和报表，并写入一套可复现的模拟数据；不会删除手动上传的业务数据，主数据按编码复用/补充。加载后自动切换到「模拟数据」环境。</p>
            </div>
            <Button variant="primary" icon={Database} onClick={() => { setSeedDate(meta?.today || new Date().toISOString().slice(0, 10)); setSeedAck(false); setSeedOpen(true) }}>加载演示数据</Button>
          </div>
        </Card>
      </div>
      <Modal open={seedOpen} onClose={() => { if (!seeding) setSeedOpen(false) }} width={580} title="确认加载模拟演示数据"
        subtitle="此操作会覆盖当前业务数据，请谨慎执行"
        footer={<>
          <Button onClick={() => setSeedOpen(false)} disabled={seeding}>取消</Button>
          <Button variant="primary" icon={Database} onClick={seed} disabled={seeding || !seedAck}>{seeding ? '正在写入…' : '确认加载'}</Button>
        </>}>
        <div className="confirm-box">
          <Field label="基准日期 (as_of)" hint="演示数据以该日期为基准生成近期待办、库存快照与采购计划">
            <input type="date" value={seedDate} onChange={(e) => setSeedDate(e.target.value)} />
          </Field>
          <Notice tone="danger" icon={AlertTriangle}>将替换 <b>模拟演示数据</b>（is_simulated = true）及其预警/报表/MRP 记录，并切换到模拟数据环境；手动上传的业务数据不受影响。此操作不可撤销。</Notice>
          <label className="check-line strong"><input type="checkbox" checked={seedAck} onChange={(e) => setSeedAck(e.target.checked)} /> 我已知晓将替换模拟数据，并确认加载模拟演示数据</label>
        </div>
      </Modal>
    </>
  )
}

function TasksTab({ tasksRes, notify }) {
  const [status, setStatus] = useState('all')
  const [detail, setDetail] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [busyId, setBusyId] = useState(null)
  const all = tasksRes.data?.tasks || []
  const rows = status === 'all' ? all : all.filter((t) => t.status === status)

  async function openDetail(t) {
    setDetailLoading(true)
    setDetail(t)
    try { const full = await api(`/tasks/${t.id}`); setDetail(full) } catch { /* fallback to list row */ } finally { setDetailLoading(false) }
  }
  async function retry(t) {
    setBusyId(t.id)
    try {
      const res = await api(`/tasks/${t.id}/retry`, { method: 'POST' })
      const next = res.task
      notify(`已提交重试任务 #${next.id}`)
      if (next.status === 'pending' || next.status === 'running') {
        const t2 = await new Promise((resolve) => pollTask(next.id, resolve))
        if (t2.status !== 'success') throw new Error(t2.error || '重试仍失败')
        notify(`重试任务 #${next.id} 执行成功`)
      }
      await tasksRes.reload(true)
    } catch (e) { notify(e.message, 'error') } finally { setBusyId(null) }
  }

  const statusOptions = [
    { value: 'all', label: '全部', count: all.length },
    { value: 'running', label: '执行中', count: all.filter((t) => t.status === 'running' || t.status === 'pending').length },
    { value: 'success', label: '成功', count: all.filter((t) => t.status === 'success').length },
    { value: 'failed', label: '失败', count: all.filter((t) => t.status === 'failed').length },
  ]
  return (
    <>
      <ErrorBox error={tasksRes.error} onRetry={() => tasksRes.reload()} />
      <Card title="后台任务队列" subtitle="ETL 导入、MRP 计算、报表生成、邮件发送、定时任务与外部抓取均在此留痕；失败任务可安全重试（幂等键复用）"
        actions={<Button size="sm" icon={RefreshCw} onClick={() => tasksRes.reload(true)}>刷新</Button>}>
        <div className="alert-toolbar"><Segmented options={statusOptions} value={status} onChange={setStatus} /></div>
        {tasksRes.loading && !tasksRes.data ? <Spinner /> : (
          <DataTable empty="当前筛选下没有任务" onRowClick={openDetail} columns={[
            { key: 'id', title: '#', render: (t) => <b>#{t.id}</b>, width: 56 },
            { key: 'type', title: '类型', render: (t) => <Badge tone="neutral">{TASK_TYPE_LABELS[t.task_type] || t.task_type}</Badge> },
            { key: 'title', title: '任务标题', render: (t) => <span><b>{t.title}</b>{t.retry_of ? <small className="cell-sub">重试自 #{t.retry_of} · 第 {t.attempt} 次尝试</small> : null}</span> },
            { key: 'status', title: '状态', render: (t) => <Badge tone={TASK_TONE[t.status] || 'neutral'}>{TASK_STATUS[t.status] || t.status}</Badge> },
            { key: 'created', title: '创建 / 结束', render: (t) => <span className="mono small-text">{fmtDateTime(t.created_at)}<small className="cell-sub">结束 {fmtDateTime(t.ended_at)}</small></span> },
            { key: 'error', title: '错误信息', render: (t) => t.error ? <span className="text-danger small-text" title={t.error}>{String(t.error).slice(0, 36)}</span> : <span className="muted">—</span> },
            { key: 'actions', title: '操作', render: (t) => (
              <div className="row-actions">
                <Button size="sm" variant="ghost" icon={History} onClick={(e) => { e.stopPropagation(); openDetail(t) }}>日志</Button>
                {t.status === 'failed' && t.retryable !== 0 && <Button size="sm" icon={RotateCw} onClick={(e) => { e.stopPropagation(); retry(t) }} disabled={busyId === t.id}>{busyId === t.id ? '重试中…' : '重试'}</Button>}
              </div>
            ) },
          ]} rows={rows} rowKey={(t) => t.id} />
        )}
      </Card>
      <Modal open={!!detail} onClose={() => setDetail(null)} width={760} title={detail ? `任务 #${detail.id} · ${detail.title}` : ''} subtitle={detail ? `${TASK_TYPE_LABELS[detail.task_type] || detail.task_type} · ${TASK_STATUS[detail.status] || detail.status}` : ''}>
        {detail && (
          <div className="task-detail">
            <div className="trace-grid">
              <div><span>任务类型</span><b>{detail.task_type}</b></div>
              <div><span>状态</span><b>{TASK_STATUS[detail.status] || detail.status}</b></div>
              <div><span>创建时间</span><b className="mono">{fmtDateTime(detail.created_at)}</b></div>
              <div><span>结束时间</span><b className="mono">{fmtDateTime(detail.ended_at)}</b></div>
              <div><span>尝试次数</span><b>{detail.attempt || 1}</b></div>
              <div><span>结果引用</span><b className="mono">{detail.result_ref || '—'}</b></div>
            </div>
            {detail.error && <Notice tone="danger"><b>错误：</b>{detail.error}</Notice>}
            <div className="task-section"><b>参数</b><pre className="json-box">{JSON.stringify(detail.params || {}, null, 2)}</pre></div>
            {detail.result && <div className="task-section"><b>执行结果</b><pre className="json-box">{JSON.stringify(detail.result, null, 2)}</pre></div>}
            <div className="task-section"><b>执行日志</b>
              {detailLoading ? <Spinner label="加载日志…" /> : (
                <div className="log-list">
                  {(detail.logs || []).map((l) => (
                    <div key={l.id} className={cx('log-row', `lvl-${l.level}`)}>
                      <span className="mono">{fmtDateTime(l.ts)}</span>
                      <Badge tone={l.level === 'error' ? 'danger' : l.level === 'warning' ? 'amber' : 'neutral'}>{l.level}</Badge>
                      <span>{l.message}</span>
                    </div>
                  ))}
                  {(!detail.logs || detail.logs.length === 0) && <div className="muted">暂无日志</div>}
                </div>
              )}
            </div>
          </div>
        )}
      </Modal>
    </>
  )
}

function ExternalTab({ notify }) {
  const extRes = useLoad(() => api('/external/data'), [])
  const srcRes = useLoad(() => api('/data-sources'), [])
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState(false)
  const [cfgForm, setCfgForm] = useState(null)
  const [savingCfg, setSavingCfg] = useState(false)
  const ext = extRes.data
  const src = srcRes.data?.sources || []

  async function refresh() {
    setBusy(true)
    try {
      const res = await api('/data-sources/world_bank/refresh', { method: 'POST' })
      const t = await new Promise((resolve) => pollTask(res.task.id, resolve))
      if (t.status !== 'success') throw new Error(t.error || '外部数据抓取失败')
      notify('世界银行行业指标已更新')
      await Promise.all([extRes.reload(true), srcRes.reload(true)])
    } catch (e) { notify(e.message, 'error') } finally { setBusy(false) }
  }

  function startEdit() {
    const s = src.find((x) => x.code === 'world_bank')
    const conf = s?.config || {}
    setCfgForm({
      enabled: s ? !!s.enabled : true,
      api_url: conf.api_url || 'https://api.worldbank.org/v2/country/WLD/indicator/',
      indicators: (conf.indicators || []).map((i) => ({ ...i })),
    })
    setEditing(true)
  }
  const setInd = (idx, k, v) => setCfgForm((f) => ({ ...f, indicators: f.indicators.map((x, i) => i === idx ? { ...x, [k]: v } : x) }))
  async function saveCfg() {
    setSavingCfg(true)
    try {
      await api('/data-sources/world_bank', { method: 'PUT', body: { enabled: cfgForm.enabled, config: { api_url: cfgForm.api_url, indicators: cfgForm.indicators } } })
      notify('World Bank 数据源配置已保存')
      setEditing(false)
      await Promise.all([extRes.reload(true), srcRes.reload(true)])
    } catch (e) { notify(e.message, 'error') } finally { setSavingCfg(false) }
  }
  async function toggleEnabled(s) {
    try {
      await api(`/data-sources/${s.code}`, { method: 'PUT', body: { enabled: !s.enabled } })
      notify(!s.enabled ? '数据源已启用' : '数据源已停用')
      await srcRes.reload(true)
    } catch (e) { notify(e.message, 'error') }
  }

  return (
    <>
      <ErrorBox error={extRes.error || srcRes.error} onRetry={() => { extRes.reload(); srcRes.reload() }} />
      <Card title="外部数据源" subtitle="外部公开指标仅作行业背景参考，不与企业内部运营数据混合汇总"
        actions={<>
          <Button size="sm" icon={Settings} onClick={startEdit}>编辑指标配置</Button>
          <Button size="sm" variant="primary" icon={Globe2} onClick={refresh} disabled={busy}>{busy ? '抓取中…' : '刷新外部数据'}</Button>
        </>}>
        {src.length === 0 && !srcRes.loading ? <Empty title="暂无数据源" /> : (
          <div className="source-cards">
            {src.map((s) => (
              <div key={s.code} className="source-card">
                <div className="source-head">
                  <div>
                    <b>{s.name} <Badge tone="neutral">{s.code}</Badge></b>
                    <small>{s.type === 'external_api' ? '外部公开 API（World Bank WDI）' : s.type} · 最近抓取 {fmtDateTime(s.last_run_at)}</small>
                  </div>
                  <div className="row-actions">
                    <Badge tone={s.status === 'ready' ? 'teal' : s.status === 'error' ? 'danger' : 'neutral'}>{s.status === 'ready' ? '已就绪' : s.status === 'error' ? '抓取异常' : s.status}</Badge>
                    <button type="button" className={cx('toggle small', s.enabled && 'on')} onClick={() => toggleEnabled(s)} title={s.enabled ? '点击停用' : '点击启用'}><span /></button>
                  </div>
                </div>
                {s.last_error && <Notice tone="danger">最近一次抓取错误：{s.last_error}</Notice>}
                <div className="kv-list compact">
                  <div><span>API 地址</span><b className="mono small-text">{s.config?.api_url || '—'}</b></div>
                  <div><span>最近结果</span><b>{s.last_result?.fetched_points !== undefined ? `抓取 ${s.last_result.fetched_points} 个数据点` : '—'}</b></div>
                  <div><span>配置指标</span><b className="small-text">{(s.config?.indicators || []).map((i) => `${i.name} (${i.code})`).join('；') || '—'}</b></div>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
      <Card title="外部行业指标" subtitle={ext ? `${ext.note} 共 ${ext.total_points} 个年度数据点` : '加载中'}>
        {extRes.loading && !ext ? <Spinner /> : !ext?.indicators?.length ? <Empty title="尚未抓取外部数据" desc="点击「刷新外部数据」从 World Bank WDI API 抓取指标；失败可在任务队列中重试。" /> : (
          <div className="external-grid">
            {ext.indicators.map((ind) => {
              const series = (ind.points || []).map((p) => ({ bucket: (p.observation_date || '').slice(0, 4), value: p.value }))
              return (
                <Card key={ind.code} className="external-card">
                  <div className="external-head">
                    <div>
                      <b>{ind.name || ind.code}</b>
                      <small className="mono">{ind.code} · 单位 {ind.unit || 'N/A'} · {ind.count} 年</small>
                    </div>
                    <div className="external-latest">
                      <span>最新值</span>
                      <b>{ind.latest ? fmtNum(ind.latest.value) : 'N/A'}</b>
                      <small>{ind.latest ? `${ind.latest.observation_date} 年` : '暂无数据点'}</small>
                    </div>
                  </div>
                  {!ind.configured && <Badge tone="amber">非当前配置指标（历史留存）</Badge>}
                  {series.length > 0 ? (
                    <TrendChart height={190} data={series} series={[{ key: 'value', name: ind.name || ind.code, color: '#0f766e', type: 'line' }]} />
                  ) : <Empty title="暂无数据" desc="World Bank 该指标可能尚未发布最新年度数据，请稍后重试。" />}
                  {ind.points?.length > 0 && (
                    <details className="ext-details">
                      <summary>查看年度数据表（{ind.points.length} 行）</summary>
                      <div className="table-scroll" style={{ maxHeight: 220 }}>
                        <table className="data-table dense">
                          <thead><tr><th>年度</th><th>数值</th><th>单位</th><th>抓取时间</th></tr></thead>
                          <tbody>
                            {[...ind.points].reverse().map((p) => (
                              <tr key={p.id || p.observation_date}><td>{p.observation_date}</td><td className="num">{fmtNum(p.value)}</td><td>{p.unit || ind.unit || 'N/A'}</td><td className="mono small-text">{fmtDateTime(p.fetched_at)}</td></tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </details>
                  )}
                  {ind.source_url && <a className="ext-link" href={ind.source_url} target="_blank" rel="noreferrer">数据来源 {ind.source_name || 'World Bank WDI'} <ExternalLink size={12} /></a>}
                </Card>
              )
            })}
          </div>
        )}
      </Card>
      <Modal open={editing} onClose={() => setEditing(false)} width={720} title="编辑 World Bank 数据源配置"
        subtitle="API 地址必须以 https://api.worldbank.org/ 开头；指标编码示例：NV.IND.MANF.KD"
        footer={<>
          <Button onClick={() => setEditing(false)} disabled={savingCfg}>取消</Button>
          <Button variant="primary" onClick={saveCfg} disabled={savingCfg}>{savingCfg ? '保存中…' : '保存配置'}</Button>
        </>}>
        {cfgForm && (
          <div className="form-grid">
            <div className="span-2"><Toggle checked={cfgForm.enabled} onChange={(v) => setCfgForm((f) => ({ ...f, enabled: v }))} label="启用该数据源" desc="停用后定时抓取将跳过；仍可手动刷新" /></div>
            <Field label="API 基础地址" className="span-2" hint="抓取时拼接 /{indicator_code}?format=json&per_page=60，按国家 WLD（世界）查询">
              <input value={cfgForm.api_url} onChange={(e) => setCfgForm((f) => ({ ...f, api_url: e.target.value }))} />
            </Field>
            <div className="span-2 indicator-editor">
              <div className="schema-head"><b>指标列表</b><Button size="sm" icon={PlusCircle} onClick={() => setCfgForm((f) => ({ ...f, indicators: [...f.indicators, { code: '', name: '', unit: '' }] }))}>添加指标</Button></div>
              {cfgForm.indicators.map((ind, i) => (
                <div key={i} className="ind-row">
                  <input placeholder="指标编码，如 NV.IND.MANF.KD" value={ind.code} onChange={(e) => setInd(i, 'code', e.target.value)} />
                  <input placeholder="中文名称" value={ind.name} onChange={(e) => setInd(i, 'name', e.target.value)} />
                  <input placeholder="单位，如 % of GDP" value={ind.unit} onChange={(e) => setInd(i, 'unit', e.target.value)} />
                  <Button size="sm" variant="ghost" icon={Trash2} onClick={() => setCfgForm((f) => ({ ...f, indicators: f.indicators.filter((_, j) => j !== i) }))} />
                </div>
              ))}
              {cfgForm.indicators.length === 0 && <div className="muted">至少保留一个指标</div>}
            </div>
          </div>
        )}
      </Modal>
    </>
  )
}

