import React, { useEffect, useMemo, useState } from 'react'
import {
  CheckCircle2, CloudDownload, FileSpreadsheet, Link2, Mail, MailCheck, PlayCircle,
  RefreshCw, RotateCw, Send, Settings2, ShieldAlert, Unplug, XCircle,
} from 'lucide-react'
import { api, downloadFile, pollTask } from '../api'
import Select from '../components/Select'
import { fmtBytes, fmtDateTime } from '../format'
import { useLoad } from '../hooks'
import {
  Badge, Button, Card, DataTable, Empty, ErrorBox, Field, Modal, Notice, SectionTitle,
  Segmented, Spinner, Toggle, REPORT_TYPE_LABELS, cx,
} from '../components/Ui'

function splitList(s) {
  return String(s || '').split(/[\n,，;；]+/).map((x) => x.trim()).filter(Boolean)
}

export default function ReportsEmail({ meta, refreshTick, notify, initialTab }) {
  const [tab, setTab] = useState(initialTab || 'reports')
  const cfgRes = useLoad(() => api('/email/config'), [refreshTick])
  const reportsRes = useLoad(() => api('/reports'), [refreshTick])
  const logsRes = useLoad(() => api('/email/logs'), [refreshTick])
  const [selectedReportId, setSelectedReportId] = useState('')
  useEffect(() => {
    if (initialTab) setTab(initialTab)
  }, [initialTab])

  return (
    <div className="page">
      <SectionTitle eyebrow="REPORTING & DISTRIBUTION" title="报表与邮件"
        desc="自动生成日报 / 周报 / 月报多 Sheet Excel（含口径与数据质量说明）；支持 Microsoft Graph 或 SMTP 邮箱分发，默认 dry-run 演练，真实发送需显式开关、授权/配置与二次确认。"
        actions={<Button icon={RefreshCw} onClick={() => { reportsRes.reload(true); cfgRes.reload(true); logsRes.reload(true) }}>刷新</Button>} />
      <div className="page-tabs">
        <Segmented value={tab} onChange={setTab} options={[
          { value: 'reports', label: '管理报表', count: reportsRes.data?.reports?.length },
          { value: 'compose', label: '邮件分发' },
          { value: 'settings', label: '邮箱配置' },
          { value: 'logs', label: '发送记录', count: logsRes.data?.logs?.length },
        ]} />
      </div>
      {tab === 'reports' && <ReportsTab meta={meta} reportsRes={reportsRes} notify={notify} onCompose={(id) => { setSelectedReportId(String(id)); setTab('compose') }} />}
      {tab === 'compose' && <ComposeTab reportsRes={reportsRes} cfg={cfgRes.data} logsRes={logsRes} notify={notify} selectedReportId={selectedReportId} setSelectedReportId={setSelectedReportId} />}
      {tab === 'settings' && <SettingsTab cfgRes={cfgRes} notify={notify} />}
      {tab === 'logs' && <LogsTab logsRes={logsRes} notify={notify} />}
    </div>
  )
}

function ReportsTab({ meta, reportsRes, notify, onCompose }) {
  const today = meta?.today || new Date().toISOString().slice(0, 10)
  const [reportType, setReportType] = useState('daily')
  const [anchor, setAnchor] = useState(today)
  const [creating, setCreating] = useState(false)
  const [busyId, setBusyId] = useState(null)
  const [detail, setDetail] = useState(null)
  const d = reportsRes.data

  async function createReport() {
    setCreating(true)
    try {
      const res = await api('/reports', { method: 'POST', body: { report_type: reportType, anchor_date: anchor, idempotency_key: crypto.randomUUID() } })
      const t = await new Promise((resolve) => pollTask(res.task.id, resolve))
      if (t.status !== 'success') throw new Error(t.error || '报表生成失败')
      notify(`${REPORT_TYPE_LABELS[reportType]}已生成，可下载 Excel 或发送邮件`)
      await reportsRes.reload(true)
    } catch (e) { notify(e.message, 'error') } finally { setCreating(false) }
  }

  async function retry(r) {
    setBusyId(r.id)
    try {
      const res = await api(`/reports/${r.id}/retry`, { method: 'POST' })
      const t = await new Promise((resolve) => pollTask(res.task.id, resolve))
      if (t.status !== 'success') throw new Error(t.error || '重新生成失败')
      notify('报表已重新生成')
      await reportsRes.reload(true)
    } catch (e) { notify(e.message, 'error') } finally { setBusyId(null) }
  }

  async function download(r) {
    try {
      await downloadFile(`/reports/${r.id}/download`, r.file_name || `report-${r.id}.xlsx`)
      notify('已开始下载报表文件')
    } catch (e) { notify(e.message, 'error') }
  }

  const statusTone = (s) => (s === 'success' ? 'teal' : s === 'failed' ? 'danger' : 'amber')
  return (
    <>
      <Card title="生成新报表" subtitle="按日 / 周 / 月生成 7 个 Sheet 的 Excel 报告（摘要、订单、生产、库存与 MRP、采购与供应商、异常预警、外部指标、口径说明）">
        <div className="report-create">
          <div className="segmented">
            {Object.entries(REPORT_TYPE_LABELS).map(([k, label]) => (
              <button key={k} type="button" className={cx('seg-item', reportType === k && 'active')} onClick={() => setReportType(k)}>{label}</button>
            ))}
          </div>
          <Field label="基准日期" hint="日报取当日，周报取所在自然周，月报取所在自然月">
            <input type="date" value={anchor} onChange={(e) => setAnchor(e.target.value)} />
          </Field>
          <Button variant="primary" icon={FileSpreadsheet} onClick={createReport} disabled={creating}>{creating ? '正在生成…' : '生成报表'}</Button>
        </div>
        <Notice tone="info">报表使用当前平台已接入数据生成，不包含未接入的外部 ERP/MES/WMS 数据；若包含模拟数据会在文件内显式标注。</Notice>
      </Card>
      <ErrorBox error={reportsRes.error || reportsRes.data?.error} onRetry={() => reportsRes.reload()} />
      <Card title="报表历史" subtitle={`共 ${d?.reports?.length || 0} 份报表`}>
        {reportsRes.loading && !d ? <Spinner /> : (
          <DataTable empty="还没有生成过报表" onRowClick={async (r) => { try { const full = await api(`/reports/${r.id}`); setDetail(full) } catch { setDetail(r) } }}
            columns={[
              { key: 'id', title: '#', render: (r) => <b>#{r.id}</b>, width: 56 },
              { key: 'type', title: '类型', render: (r) => <Badge tone="neutral">{REPORT_TYPE_LABELS[r.report_type] || r.report_type}</Badge> },
              { key: 'title', title: '报表标题', render: (r) => <span><b>{r.title || '—'}</b><small className="cell-sub">{r.period_start} ~ {r.period_end}</small></span> },
              { key: 'status', title: '状态', render: (r) => (
                <span className="flag-line">
                  <Badge tone={statusTone(r.status)}>{r.status === 'success' ? '已生成' : r.status === 'failed' ? '失败' : r.status === 'generating' ? '生成中' : '排队中'}</Badge>
                  {r.has_simulated ? <Badge tone="amber">含模拟数据</Badge> : null}
                </span>
              ) },
              { key: 'size', title: '大小', align: 'right', render: (r) => r.file_size ? fmtBytes(r.file_size) : '—' },
              { key: 'updated', title: '更新时间', render: (r) => <span className="mono">{fmtDateTime(r.updated_at)}</span> },
              { key: 'actions', title: '操作', render: (r) => (
                <div className="row-actions">
                  {r.status === 'success' && <Button size="sm" icon={CloudDownload} onClick={(e) => { e.stopPropagation(); download(r) }}>下载</Button>}
                  {r.status === 'failed' && <Button size="sm" icon={RotateCw} onClick={(e) => { e.stopPropagation(); retry(r) }} disabled={busyId === r.id}>{busyId === r.id ? '重试中…' : '重试'}</Button>}
                  {r.status === 'success' && <Button size="sm" variant="ghost" icon={Send} onClick={(e) => { e.stopPropagation(); onCompose(r.id) }}>发送邮件</Button>}
                  {r.status === 'failed' && <span className="text-danger" title={r.error}>{String(r.error || '').slice(0, 24)}</span>}
                </div>
              ) },
            ]} rows={d?.reports || []} rowKey={(r) => r.id} />
        )}
      </Card>
      <Modal open={!!detail} onClose={() => setDetail(null)} width={760} title={detail?.title || '报表摘要'} subtitle={detail ? `${detail.period_start} ~ ${detail.period_end} · ${detail.file_name || ''}` : ''}>
        {detail && (
          <div className="report-detail">
            <div className="trace-grid">
              <div><span>状态</span><b>{detail.status}</b></div>
              <div><span>文件大小</span><b>{detail.file_size ? fmtBytes(detail.file_size) : '—'}</b></div>
              <div><span>数据更新时间</span><b className="mono">{fmtDateTime(detail.data_updated_at)}</b></div>
              <div><span>模拟数据</span><b>{detail.has_simulated ? '包含' : '不包含'}</b></div>
            </div>
            {detail.summary?.summary_lines?.map((l, i) => <div className="summary-line" key={i}>{l}</div>)}
            {detail.error && <Notice tone="danger">{detail.error}</Notice>}
            {detail.status === 'success' && (
              <div className="center-actions">
                <Button icon={CloudDownload} variant="primary" onClick={() => download(detail)}>下载 Excel</Button>
                <Button icon={Send} onClick={() => { const id = detail.id; setDetail(null); onCompose(id) }}>发送邮件</Button>
              </div>
            )}
          </div>
        )}
      </Modal>
    </>
  )
}

function ComposeTab({ reportsRes, cfg, logsRes, notify, selectedReportId, setSelectedReportId }) {
  const reports = (reportsRes.data?.reports || []).filter((r) => r.status === 'success')
  const [reportId, setReportId] = useState(selectedReportId || '')
  const [recipients, setRecipients] = useState('')
  const [cc, setCc] = useState('')
  const [isTest, setIsTest] = useState(false)
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [confirmReal, setConfirmReal] = useState(false)
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')

  useEffect(() => {
    if (selectedReportId) { setReportId(selectedReportId); setPreview(null) }
  }, [selectedReportId])
  useEffect(() => {
    if (cfg?.config) {
      setRecipients((r) => r || (cfg.config.default_recipients || []).join(', '))
      setCc((c) => c || (cfg.config.default_cc || []).join(', '))
    }
  }, [cfg])

  async function doPreview() {
    if (!reportId) { notify('请选择要发送的报告', 'error'); return }
    setBusy('preview')
    try {
      const res = await api('/email/preview', {
        method: 'POST',
        body: { report_id: Number(reportId), recipients: splitList(recipients), cc: splitList(cc), is_test: isTest, subject_template: subject || undefined, body_template: body || undefined },
      })
      setPreview(res)
      setSubject(res.subject)
      setBody(res.body)
    } catch (e) { notify(e.message, 'error') } finally { setBusy('') }
  }

  function openConfirm() {
    if (!reportId) { notify('请选择要发送的报告', 'error'); return }
    if (!splitList(recipients).length) { notify('请填写收件人邮箱', 'error'); return }
    const realIntent = !preview?.dry_run && cfg?.config?.real_send_enabled
    setConfirmReal(false)
    setConfirm(true)
  }

  async function doSend() {
    const realIntent = preview ? !preview.dry_run : !cfg?.config?.dry_run && cfg?.config?.real_send_enabled
    if (realIntent && !confirmReal) { notify('真实发送必须勾选二次确认', 'error'); return }
    setBusy('send')
    try {
      const res = await api('/email/send', {
        method: 'POST',
        body: {
          report_id: Number(reportId), recipients: splitList(recipients), cc: splitList(cc), is_test: isTest,
          confirm_real_send: realIntent ? confirmReal : false, idempotency_key: crypto.randomUUID(),
        },
      })
      const t = res.task ? await new Promise((resolve) => pollTask(res.task.id, resolve)) : null
      if (t && t.status !== 'success') throw new Error(t.error || '发送任务失败')
      const mode = res.email_log?.mode
      notify(mode === 'real' ? '邮件已真实发送' : 'dry-run 演练完成（未实际发出邮件）')
      setConfirm(false)
      await Promise.all([logsRes.reload(true), reportsRes.reload(true)])
    } catch (e) { notify(e.message, 'error') } finally { setBusy('') }
  }

  const caps = cfg?.capabilities
  const blockers = caps?.real_send_blockers || []
  const isSmtpMode = caps?.provider === 'smtp'
  const providerLabel = isSmtpMode ? 'SMTP 邮箱' : 'Microsoft Graph'
  const sendVia = isSmtpMode
    ? `通过 SMTP 邮箱 ${caps?.account_email || cfg?.config?.smtp_username || ''} 发送。`
    : `通过已授权 Outlook 账号 ${caps?.account_email || ''} 经 Microsoft Graph 发送。`
  return (
    <>
      {caps && (
        <div className={cx('mode-banner', caps.can_real_send ? 'real' : 'dry')}>
          <div className="mode-banner-icon">{caps.can_real_send ? <MailCheck size={20} /> : <ShieldAlert size={20} />}</div>
          <div>
            <b>{caps.can_real_send ? '真实发送已就绪' : '当前为 dry-run 演练模式'}</b>
            <p>{caps.can_real_send ? `将${sendVia}` : `邮件将完成渲染、白名单校验与记录，但不会实际发出。${blockers.length ? ' 解锁真实发送还需：' + blockers.join('；') : ''}`}</p>
          </div>
          <Badge tone={caps.can_real_send ? 'teal' : 'amber'}>{caps.mode}</Badge>
        </div>
      )}
      <div className="grid-1-2">
        <Card title="选择报告与收件人" subtitle="收件人需符合白名单（若配置）">
          <Field label="报告（仅已生成成功的报告）">
            <Select
              value={reportId}
              onChange={(v) => { setReportId(v); setPreview(null) }}
              options={[
                { value: '', label: '请选择报告…' },
                ...reports.map((r) => ({ value: r.id, label: `#${r.id} ${r.title}（${r.period_start} ~ ${r.period_end}）` })),
              ]}
              ariaLabel="报告"
            />
          </Field>
          <Field label="收件人" hint="多个邮箱用逗号分隔；留空使用默认收件人">
            <input value={recipients} onChange={(e) => setRecipients(e.target.value)} placeholder="ops@example.com, manager@example.com" />
          </Field>
          <Field label="抄送 CC" hint="可选">
            <input value={cc} onChange={(e) => setCc(e.target.value)} placeholder="cc@example.com" />
          </Field>
          <Toggle checked={isTest} onChange={setIsTest} label="测试发送" desc="主题加 [测试] 前缀；优先使用配置中的测试收件人" />
          <details className="adv-box">
            <summary>高级：覆盖主题/正文模板（可选）</summary>
            <Field label="主题模板"><input value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="留空使用邮箱配置中的模板" /></Field>
            <Field label="正文模板"><textarea rows={6} value={body} onChange={(e) => setBody(e.target.value)} placeholder="留空使用邮箱配置中的模板" /></Field>
          </details>
          <div className="form-actions">
            <Button icon={RefreshCw} onClick={doPreview} disabled={busy === 'preview'}>{busy === 'preview' ? '渲染中…' : '预览邮件'}</Button>
            <Button variant="primary" icon={Send} onClick={openConfirm} disabled={busy === 'send'}>发送邮件</Button>
          </div>
        </Card>
        <Card title="邮件预览" subtitle="基于报告摘要与模板实时渲染">
          {!preview ? <Empty title="尚未预览" desc="选择报告并点击「预览邮件」，此处展示主题、正文与附件信息。" /> : (
            <div className="mail-preview">
              <div className="mail-head">
                <div><span>主题</span><b>{preview.subject}</b></div>
                <div><span>模式</span><Badge tone={preview.dry_run ? 'amber' : 'teal'}>{preview.mode}</Badge></div>
                <div><span>收件人</span><b>{preview.recipients?.join(', ') || '未填写'}</b></div>
                <div><span>抄送</span><b>{preview.cc?.join(', ') || '—'}</b></div>
                <div><span>附件</span><b>{preview.attachment?.file_name || '—'}（{preview.attachment?.file_size ? fmtBytes(preview.attachment.file_size) : '—'}）</b></div>
              </div>
              {preview.is_simulated && <Notice tone="amber">该报告包含模拟演示数据，邮件正文与附件会保留模拟数据说明。</Notice>}
              {preview.warnings?.length > 0 && <Notice tone="amber">{preview.warnings.join('；')}</Notice>}
              <pre className="mail-body">{preview.body}</pre>
            </div>
          )}
        </Card>
      </div>
      <Modal open={confirm} onClose={() => setConfirm(false)} width={560} title="确认发送邮件" subtitle={preview ? `模式：${preview.mode}` : ''}
        footer={<>
          <Button onClick={() => setConfirm(false)} disabled={busy === 'send'}>取消</Button>
          <Button variant="primary" icon={Send} onClick={doSend} disabled={busy === 'send' || ((preview ? !preview.dry_run : !cfg?.config?.dry_run) && !confirmReal)}>{busy === 'send' ? '发送中…' : (preview?.dry_run ? '确认发送（dry-run）' : '确认真实发送')}</Button>
        </>}>
        <div className="confirm-box">
          <p>报告：<b>#{reportId}</b></p>
          <p>收件人：<b>{splitList(recipients).join(', ') || '（默认）'}</b></p>
          <p>抄送：<b>{splitList(cc).join(', ') || '—'}</b></p>
          <p>主题：<b>{preview?.subject || '请先预览'}</b></p>
          {preview?.dry_run ? (
            <Notice tone="amber">当前为 dry-run 演练模式：不会实际发出邮件，仅生成演练记录。</Notice>
          ) : (
            <>
              <Notice tone="danger" icon={ShieldAlert}>真实发送将立即通过 {providerLabel} 向上述收件人发出邮件及 Excel 附件，无法撤回。</Notice>
              <label className="check-line strong"><input type="checkbox" checked={confirmReal} onChange={(e) => setConfirmReal(e.target.checked)} /> 我已核对收件人与附件，确认执行真实发送</label>
            </>
          )}
        </div>
      </Modal>
    </>
  )
}

function configToForm(c) {
  const provider = c.provider || 'graph'
  return {
    provider,
    dry_run: c.dry_run, real_send_enabled: c.real_send_enabled, sender_email: c.sender_email || '',
    sender_name: c.sender_name || '', tenant_id: c.tenant_id || '', client_id: c.client_id || '',
    redirect_uri: c.redirect_uri || '',
    smtp_host: c.smtp_host || (provider === 'smtp' ? 'smtp.qq.com' : ''),
    smtp_port: c.smtp_port || 465,
    smtp_security: c.smtp_security || 'ssl', smtp_username: c.smtp_username || '',
    allowed_recipients: (c.allowed_recipients || []).join('\n'),
    default_recipients: (c.default_recipients || []).join('\n'), default_cc: (c.default_cc || []).join('\n'),
    subject_template: c.subject_template || '', body_template: c.body_template || '', test_recipient: c.test_recipient || '',
  }
}

function SettingsTab({ cfgRes, notify }) {
  const cfg = cfgRes.data
  const [form, setForm] = useState(null)
  const [secret, setSecret] = useState('')
  const [smtpPassword, setSmtpPassword] = useState('')
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    if (cfg?.config && !form) setForm(configToForm(cfg.config))
  }, [cfg, form])

  if (cfgRes.error) return <ErrorBox error={cfgRes.error} onRetry={() => cfgRes.reload()} />
  if (!form) return <Spinner label="加载邮箱配置…" />
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))
  const changeProvider = (v) => setForm((f) => ({
    ...f,
    provider: v,
    ...(v === 'smtp' && !String(f.smtp_host || '').trim()
      ? { smtp_host: 'smtp.qq.com', smtp_port: 465, smtp_security: 'ssl' }
      : {}),
  }))
  const caps = cfg.capabilities
  const isSmtp = (caps?.provider || 'graph') === 'smtp'

  async function save() {
    setSaving(true)
    try {
      if (form.provider === 'smtp') {
        const missing = []
        if (!String(form.smtp_host || '').trim()) missing.push('SMTP 服务器（QQ 邮箱为 smtp.qq.com）')
        if (!String(form.smtp_username || '').trim()) missing.push('SMTP 账号')
        if (!cfg.config.smtp_password_set && !String(smtpPassword || '').trim()) missing.push('SMTP 授权码')
        if (missing.length) throw new Error(`请先填写：${missing.join('、')}`)
        const port = Number(form.smtp_port)
        if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('SMTP 端口必须是 1-65535 的整数')
      }
      const payload = {
        ...form,
        smtp_port: Number(form.smtp_port) || 465,
        allowed_recipients: splitList(form.allowed_recipients),
        default_recipients: splitList(form.default_recipients),
        default_cc: splitList(form.default_cc),
      }
      if (secret) payload.client_secret = secret
      if (smtpPassword) payload.smtp_password = smtpPassword
      const res = await api('/email/config', { method: 'PUT', body: payload })
      cfgRes.setData(res)
      setForm(configToForm(res.config))
      setSecret('')
      setSmtpPassword('')
      notify('邮箱配置已保存')
      await cfgRes.reload(true)
    } catch (e) { notify(e.message, 'error') } finally { setSaving(false) }
  }

  async function connect() {
    try {
      const res = await api('/email/auth/url', { method: 'POST' })
      window.open(res.auth_url, '_blank', 'noopener,noreferrer')
      notify('已打开 Microsoft 授权页面，请在浏览器中完成登录授权')
    } catch (e) { notify(e.message, 'error') }
  }
  async function disconnect() {
    try { await api('/email/disconnect', { method: 'POST' }); notify('已断开 Outlook 授权并恢复 dry-run'); await cfgRes.reload(true) }
    catch (e) { notify(e.message, 'error') }
  }
  async function testConn() {
    try {
      const r = await api('/email/test-connection', { method: 'POST' })
      notify(`${r.provider === 'smtp' ? 'SMTP 连接成功' : '连接成功'}：${r.account_email || '账号已连通'}`)
    } catch (e) { notify(e.message, 'error') }
  }

  return (
    <div className="grid-1-2">
      <div>
        <Card title="发送安全状态" subtitle="当前已保存配置的生效状态；真实发送需同时满足全部条件，否则自动降级 dry-run">
          <div className="cap-list">
            <div className="cap-row ok"><CheckCircle2 size={16} /><span>发送方式</span><b>{caps.provider_label || (isSmtp ? 'SMTP 邮箱' : 'Microsoft Graph')}</b></div>
            {isSmtp ? (
              <div className={cx('cap-row', caps.configured && 'ok')}><CheckCircle2 size={16} /><span>SMTP 配置（服务器/账号/授权码）</span><b>{caps.configured ? '已配置' : '未配置'}</b></div>
            ) : (
              <>
                <div className={cx('cap-row', caps.configured && 'ok')}><CheckCircle2 size={16} /><span>应用凭据（租户/客户端/密钥）</span><b>{caps.configured ? '已配置' : '未配置'}</b></div>
                <div className={cx('cap-row', caps.connected && 'ok')}><CheckCircle2 size={16} /><span>Outlook OAuth 授权</span><b>{caps.connected ? caps.account_email || '已连接' : '未连接'}</b></div>
              </>
            )}
            <div className={cx('cap-row', !caps.dry_run && 'ok')}><CheckCircle2 size={16} /><span>关闭 dry-run 演练</span><b>{caps.dry_run ? '开启中' : '已关闭'}</b></div>
            <div className={cx('cap-row', caps.real_send_enabled && 'ok')}><CheckCircle2 size={16} /><span>真实发送开关</span><b>{caps.real_send_enabled ? '已开启' : '未开启'}</b></div>
            <div className={cx('cap-row', !!(caps.sender_email || cfg.config.sender_email || cfg.config.smtp_username) && 'ok')}><CheckCircle2 size={16} /><span>发件邮箱</span><b>{caps.sender_email || cfg.config.sender_email || cfg.config.smtp_username || '未填写'}</b></div>
          </div>
          {caps.real_send_blockers?.length > 0 && (
            <Notice tone="amber" icon={ShieldAlert}><b>真实发送阻塞项：</b><ul>{caps.real_send_blockers.map((b) => <li key={b}>{b}</li>)}</ul></Notice>
          )}
          <div className="form-actions wrap">
            {isSmtp ? (
              <Button icon={Link2} onClick={testConn} disabled={!caps.configured}>测试连接</Button>
            ) : (
              <>
                <Button icon={Link2} onClick={connect}>连接 Outlook</Button>
                <Button icon={Link2} onClick={testConn} disabled={!caps.connected}>测试连接</Button>
                <Button icon={Unplug} variant="ghost" onClick={disconnect} disabled={!cfg.token?.connected_at && !caps.connected}>断开授权</Button>
              </>
            )}
          </div>
          <div className="steps">
            {isSmtp ? (
              <>
                <b>SMTP 配置步骤</b>
                <ol>
                  <li>以 QQ 邮箱为例：电脑浏览器登录 <code>mail.qq.com</code> → 设置 → 账户，找到「POP3/IMAP/SMTP/Exchange/CardDAV/CalDAV 服务」。</li>
                  <li>开启「IMAP/SMTP 服务」并完成短信验证，生成「授权码」；授权码不是 QQ 登录密码。</li>
                  <li>在右侧发送方式选择「SMTP 邮箱」，QQ 邮箱推荐：<code>smtp.qq.com</code>、端口 <code>465</code>、加密方式 <code>SSL</code>。</li>
                  <li>填写 SMTP 账号（完整邮箱地址）与授权码，保存后点击「测试连接」。</li>
                  <li>确认收件人白名单、关闭 dry-run 并开启真实发送开关；发送时仍需逐次二次确认。</li>
                </ol>
              </>
            ) : (
              <>
                <b>配置步骤</b>
                <ol>
                  <li>在 Azure Portal 注册应用，记录租户 ID、客户端 ID 与客户端密钥（client secret）。</li>
                  <li>在应用「身份验证」中添加重定向 URI：<code>{cfg.config.redirect_uri}</code>（需与下方配置一致）。</li>
                  <li>添加 Microsoft Graph 委派权限：<code>User.Read</code>、<code>Mail.Send</code>、<code>offline_access</code>。</li>
                  <li>下方填写配置并保存后，点击「连接 Outlook」完成授权。</li>
                  <li>确认收件人白名单、关闭 dry-run 并开启真实发送开关；发送时仍需逐次二次确认。</li>
                </ol>
              </>
            )}
          </div>
        </Card>
        <Card title={isSmtp ? 'SMTP 连接信息' : '授权令牌状态'} subtitle={isSmtp ? 'SMTP 授权码经 Fernet 加密存储' : '访问令牌与刷新令牌经 Fernet 加密存储'}>
          {isSmtp ? (
            <div className="kv-list">
              <div><span>SMTP 账号</span><b>{cfg.config.smtp_username || 'N/A'}</b></div>
              <div><span>SMTP 服务器</span><b className="mono">{cfg.config.smtp_host || 'N/A'}:{cfg.config.smtp_port || 465}</b></div>
              <div><span>加密方式</span><b>{(cfg.config.smtp_security || 'ssl').toUpperCase()}</b></div>
              <div><span>SMTP 授权码</span><b>{cfg.config.smtp_password_set ? '已加密保存' : '未配置'}</b></div>
              <div><span>状态</span><b>{caps.configured ? '配置完成，可测试连接' : '未配置'}</b></div>
              <div><span>最近更新</span><b className="mono">{fmtDateTime(cfg.config.updated_at)}</b></div>
            </div>
          ) : (
            <div className="kv-list">
              <div><span>账号</span><b>{cfg.config.account_email || cfg.token?.account_email || 'N/A'}</b></div>
              <div><span>状态</span><b>{cfg.token?.status || 'not_configured'}</b></div>
              <div><span>连接时间</span><b className="mono">{fmtDateTime(cfg.token?.connected_at)}</b></div>
              <div><span>令牌过期</span><b className="mono">{fmtDateTime(cfg.token?.expires_at)}</b></div>
              <div><span>权限范围</span><b className="small-text">{cfg.token?.scope || '—'}</b></div>
              {cfg.config.client_secret_set && <div><span>客户端密钥</span><b>已加密保存</b></div>}
            </div>
          )}
        </Card>
      </div>
      <Card title={form.provider === 'smtp' ? 'SMTP 邮箱配置' : '邮箱与 Graph 应用配置'} subtitle="凭据仅保存在本地 SQLite，敏感信息加密存储">
        <div className="form-grid">
          <Field label="发送方式" hint="Microsoft Graph 用于 Outlook / Microsoft 365；SMTP 支持 QQ、163、企业邮箱等">
            <Select
              value={form.provider}
              onChange={changeProvider}
              options={[
                { value: 'graph', label: 'Microsoft Graph（Outlook / Microsoft 365）' },
                { value: 'smtp', label: 'SMTP 邮箱（QQ / 163 / 企业邮箱）' },
              ]}
              ariaLabel="发送方式"
            />
          </Field>
          <Field label="发送模式"><div className="toggle-stack">
            <Toggle checked={form.dry_run} onChange={(v) => set('dry_run', v)} label="dry-run 演练模式" desc="开启后所有发送仅渲染与记录，不真正发出（推荐默认开启）" />
            <Toggle checked={form.real_send_enabled} onChange={(v) => set('real_send_enabled', v)} label="允许真实发送开关" desc="关闭 dry-run 且开启本开关后仍需逐次二次确认" />
          </div></Field>
          <Field label="发件邮箱" hint={form.provider === 'smtp' ? '留空时默认使用 SMTP 账号' : ''}>
            <input value={form.sender_email} onChange={(e) => set('sender_email', e.target.value)} placeholder={form.provider === 'smtp' ? '123456@qq.com（可留空）' : 'supply-chain@yourcompany.com'} />
          </Field>
          <Field label="发件人显示名"><input value={form.sender_name} onChange={(e) => set('sender_name', e.target.value)} placeholder="供应链运营中心" /></Field>
          {form.provider === 'smtp' ? (
            <>
              <Field label="SMTP 服务器" hint="QQ 邮箱：smtp.qq.com"><input value={form.smtp_host} onChange={(e) => set('smtp_host', e.target.value)} placeholder="smtp.qq.com" /></Field>
              <Field label="SMTP 端口" hint="QQ 邮箱 SSL 推荐 465；STARTTLS 常用 587">
                <input type="number" min="1" max="65535" value={form.smtp_port} onChange={(e) => set('smtp_port', e.target.value)} />
              </Field>
              <Field label="加密方式" hint="QQ 邮箱使用 SSL 465">
                <Select
                  value={form.smtp_security}
                  onChange={(v) => set('smtp_security', v)}
                  options={[
                    { value: 'ssl', label: 'SSL（推荐，常用端口 465）' },
                    { value: 'starttls', label: 'STARTTLS（常用端口 587）' },
                    { value: 'none', label: '不加密（不推荐）' },
                  ]}
                  ariaLabel="SMTP 加密方式"
                />
              </Field>
              <Field label="SMTP 账号" hint="完整邮箱地址"><input value={form.smtp_username} onChange={(e) => set('smtp_username', e.target.value)} placeholder="123456@qq.com" /></Field>
              <Field label="SMTP 授权码" hint={cfg.config.smtp_password_set ? '已保存，留空表示不修改' : 'QQ 邮箱生成的授权码，不是 QQ 登录密码'}>
                <input type="password" value={smtpPassword} onChange={(e) => setSmtpPassword(e.target.value)} placeholder={cfg.config.smtp_password_set ? '••••••••（留空保持不变）' : '输入 SMTP 授权码'} autoComplete="new-password" />
              </Field>
            </>
          ) : (
            <>
              <Field label="Azure 租户 ID (tenant_id)"><input value={form.tenant_id} onChange={(e) => set('tenant_id', e.target.value)} placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" /></Field>
              <Field label="客户端 ID (client_id)"><input value={form.client_id} onChange={(e) => set('client_id', e.target.value)} placeholder="应用注册客户端 ID" /></Field>
              <Field label="客户端密钥 (client secret)" hint={cfg.config.client_secret_set ? '已保存，留空表示不修改' : '尚未配置'}>
                <input type="password" value={secret} onChange={(e) => setSecret(e.target.value)} placeholder={cfg.config.client_secret_set ? '••••••••（留空保持不变）' : '输入 client secret'} autoComplete="new-password" />
              </Field>
              <Field label="重定向 URI (redirect_uri)"><input value={form.redirect_uri} onChange={(e) => set('redirect_uri', e.target.value)} /></Field>
            </>
          )}
          <Field label="收件人白名单" hint="每行一个或逗号分隔；为空表示不限制（不推荐）"><textarea rows={3} value={form.allowed_recipients} onChange={(e) => set('allowed_recipients', e.target.value)} /></Field>
          <Field label="默认收件人"><textarea rows={2} value={form.default_recipients} onChange={(e) => set('default_recipients', e.target.value)} /></Field>
          <Field label="默认抄送 CC"><textarea rows={2} value={form.default_cc} onChange={(e) => set('default_cc', e.target.value)} /></Field>
          <Field label="测试收件人"><input value={form.test_recipient} onChange={(e) => set('test_recipient', e.target.value)} placeholder="test@example.com" /></Field>
          <Field label="主题模板" hint="支持变量：{report_type} {period_label} {report_title} {generated_at} {company}">
            <input value={form.subject_template} onChange={(e) => set('subject_template', e.target.value)} />
          </Field>
          <Field label="正文模板" hint="支持变量：{summary} {report_title} {period_label} {generated_at} {company}">
            <textarea rows={8} value={form.body_template} onChange={(e) => set('body_template', e.target.value)} />
          </Field>
        </div>
        <div className="form-actions"><Button variant="primary" onClick={save} disabled={saving}>{saving ? '保存中…' : '保存邮箱配置'}</Button></div>
      </Card>
    </div>
  )
}

const LOG_STATUS = { pending: '排队中', sending: '发送中', dry_run: '演练完成', sent: '已发送', failed: '发送失败' }
const LOG_TONE = { pending: 'neutral', sending: 'amber', dry_run: 'violet', sent: 'teal', failed: 'danger' }

function LogsTab({ logsRes, notify }) {
  const [detail, setDetail] = useState(null)
  const [busyId, setBusyId] = useState(null)
  const logs = logsRes.data?.logs || []
  async function retry(l) {
    setBusyId(l.id)
    try {
      const res = await api(`/email/logs/${l.id}/retry`, { method: 'POST' })
      const t = res.task ? await new Promise((resolve) => pollTask(res.task.id, resolve)) : null
      if (t && t.status !== 'success') throw new Error(t.error || '重试失败')
      notify('邮件重试完成')
      await logsRes.reload(true)
    } catch (e) { notify(e.message, 'error') } finally { setBusyId(null) }
  }
  return (
    <>
      <ErrorBox error={logsRes.error} onRetry={() => logsRes.reload()} />
      <Card title="邮件发送记录" subtitle="dry-run 演练与真实发送均留痕；点击行查看正文与发送请求信息">
        {logsRes.loading && !logsRes.data ? <Spinner /> : (
          <DataTable empty="还没有发送记录" onRowClick={setDetail} columns={[
            { key: 'id', title: '#', render: (r) => <b>#{r.id}</b>, width: 54 },
            { key: 'subject', title: '主题 / 报告', render: (r) => <span><b>{r.subject}</b><small className="cell-sub">{r.report_title || `报告 #${r.report_id}`}</small></span> },
            { key: 'mode', title: '模式', render: (r) => <Badge tone={r.mode === 'real' ? 'teal' : 'violet'}>{r.mode === 'real' ? '真实发送' : 'dry-run'}</Badge> },
            { key: 'status', title: '状态', render: (r) => <Badge tone={LOG_TONE[r.status] || 'neutral'}>{LOG_STATUS[r.status] || r.status}</Badge> },
            { key: 'recipients', title: '收件人', render: (r) => <span className="small-text">{(r.recipients || []).join(', ')}</span> },
            { key: 'test', title: '测试', render: (r) => r.is_test ? '是' : '否' },
            { key: 'created', title: '创建时间', render: (r) => <span className="mono">{fmtDateTime(r.created_at)}</span> },
            { key: 'actions', title: '操作', render: (r) => ['failed', 'dry_run', 'pending'].includes(r.status) ? (
              <Button size="sm" icon={RotateCw} onClick={(e) => { e.stopPropagation(); retry(r) }} disabled={busyId === r.id}>{busyId === r.id ? '重试中…' : '重试'}</Button>
            ) : (r.graph_request_id ? <span className="mono small-text">{r.graph_request_id}</span> : '—') },
          ]} rows={logs} rowKey={(r) => r.id} />
        )}
      </Card>
      <Modal open={!!detail} onClose={() => setDetail(null)} width={780} title={detail ? `邮件记录 #${detail.id}` : ''} subtitle={detail?.subject}>
        {detail && (
          <div className="mail-detail">
            <div className="kv-list">
              <div><span>模式 / 状态</span><b>{detail.mode} / {LOG_STATUS[detail.status] || detail.status}</b></div>
              <div><span>收件人</span><b>{(detail.recipients || []).join(', ')}</b></div>
              <div><span>抄送</span><b>{(detail.cc || []).join(', ') || '—'}</b></div>
              <div><span>二次确认</span><b>{detail.confirmed ? '已确认' : '未确认'}</b></div>
              <div><span>附件</span><b>{detail.attachment_name || '—'}</b></div>
              <div><span>请求 ID / Message-ID</span><b className="mono">{detail.graph_request_id || '—'}</b></div>
              <div><span>错误信息</span><b className={detail.error ? 'text-danger' : ''}>{detail.error || '无'}</b></div>
            </div>
            <pre className="mail-body">{detail.body}</pre>
          </div>
        )}
      </Modal>
    </>
  )
}

