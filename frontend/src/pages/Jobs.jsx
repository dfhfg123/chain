import React, { useEffect, useState } from 'react'
import { CalendarClock, Clock, Edit3, Play, Plus, RefreshCw, RotateCw, Trash2, XCircle } from 'lucide-react'
import { api, pollTask } from '../api'
import Select from '../components/Select'
import { fmtDateTime } from '../format'
import { useLoad } from '../hooks'
import {
  Badge, Button, Card, DataTable, Empty, ErrorBox, Field, Modal, Notice, SectionTitle, Spinner,
  Toggle, JOB_TYPE_LABELS, REPORT_TYPE_LABELS, cx,
} from '../components/Ui'

const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const SCHED_LABEL = { daily: '每天', weekly: '每周', monthly: '每月' }

const emptyForm = {
  name: '', job_type: 'report_generate', report_type: 'daily', schedule_type: 'daily', time_of_day: '08:00',
  day_of_week: 0, day_of_month: 1, enabled: true, allow_real_send: false, confirm_real_send: false,
  recipients: '', cc: '', filters: { factory: '', warehouse: '', product: '', material: '' },
  subject_template: '', body_template: '',
}

function splitList(s) {
  return String(s || '').split(/[\n,，;；]+/).map((x) => x.trim()).filter(Boolean)
}

export default function Jobs({ options, refreshTick, notify }) {
  const res = useLoad(() => api('/jobs'), [refreshTick])
  const [modal, setModal] = useState(null)
  const [form, setForm] = useState(emptyForm)
  const [saving, setSaving] = useState(false)
  const [busyId, setBusyId] = useState(null)
  const jobs = res.data?.jobs || []
  const sched = res.data?.scheduler

  function openCreate() {
    setForm({ ...emptyForm, filters: { ...emptyForm.filters } })
    setModal({ mode: 'create' })
  }
  function openEdit(j) {
    setForm({
      name: j.name, job_type: j.job_type, report_type: j.report_type || 'daily', schedule_type: j.schedule_type,
      time_of_day: j.time_of_day, day_of_week: j.day_of_week ?? 0, day_of_month: j.day_of_month ?? 1,
      enabled: !!j.enabled, allow_real_send: !!j.allow_real_send, confirm_real_send: !!j.confirm_real_send,
      recipients: (j.recipients || []).join(', '), cc: (j.cc || []).join(', '),
      filters: { factory: '', warehouse: '', product: '', material: '', ...(j.filters || {}) },
      subject_template: j.subject_template || '', body_template: j.body_template || '',
    })
    setModal({ mode: 'edit', job: j })
  }
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))
  const setFilter = (k, v) => setForm((f) => ({ ...f, filters: { ...f.filters, [k]: v } }))
  const isReportJob = form.job_type !== 'external_fetch'
  const isEmailJob = form.job_type === 'report_email'

  async function save() {
    setSaving(true)
    try {
      const payload = {
        name: form.name, job_type: form.job_type, report_type: isReportJob ? form.report_type : null,
        schedule_type: form.schedule_type, time_of_day: form.time_of_day, day_of_week: Number(form.day_of_week),
        day_of_month: Number(form.day_of_month),
        enabled: form.enabled, allow_real_send: isEmailJob ? form.allow_real_send : false,
        confirm_real_send: isEmailJob ? form.confirm_real_send : false,
        recipients: isEmailJob ? splitList(form.recipients) : [], cc: isEmailJob ? splitList(form.cc) : [],
        filters: Object.fromEntries(Object.entries(form.filters).filter(([, v]) => v)),
        subject_template: form.subject_template || '', body_template: form.body_template || '',
      }
      if (modal.mode === 'create') await api('/jobs', { method: 'POST', body: payload })
      else await api(`/jobs/${modal.job.id}`, { method: 'PUT', body: payload })
      notify(modal.mode === 'create' ? '定时任务已创建' : '定时任务已更新')
      setModal(null)
      await res.reload(true)
    } catch (e) { notify(e.message, 'error') } finally { setSaving(false) }
  }

  async function toggle(j) {
    try {
      await api(`/jobs/${j.id}`, { method: 'PUT', body: { enabled: !j.enabled } })
      notify(!j.enabled ? '任务已启用' : '任务已停用')
      await res.reload(true)
    } catch (e) { notify(e.message, 'error') }
  }

  async function runNow(j) {
    setBusyId(j.id)
    try {
      const r = await api(`/jobs/${j.id}/run`, { method: 'POST' })
      const t = await new Promise((resolve) => pollTask(r.task.id, resolve))
      if (t.status !== 'success') throw new Error(t.error || '任务执行失败')
      notify(`任务「${j.name}」已执行成功`)
      await res.reload(true)
    } catch (e) { notify(e.message, 'error') } finally { setBusyId(null) }
  }

  async function remove(j) {
    if (!window.confirm(`确认删除定时任务「${j.name}」？`)) return
    try { await api(`/jobs/${j.id}`, { method: 'DELETE' }); notify('定时任务已删除'); await res.reload(true) }
    catch (e) { notify(e.message, 'error') }
  }

  return (
    <div className="page">
      <SectionTitle eyebrow="AUTOMATION SCHEDULER" title="定时任务"
        desc="按日 / 周 / 月定时生成报表、发送报表邮件或抓取外部行业数据；任务槽位通过原子抢占防重复，报表邮件在真实发送条件不满足时自动降级 dry-run。"
        actions={<>
          <Button icon={RefreshCw} onClick={() => res.reload(true)}>刷新</Button>
          <Button variant="primary" icon={Plus} onClick={openCreate}>新建定时任务</Button>
        </>} />
      {sched && (
        <div className="scheduler-strip">
          <span className={cx('sched-dot', sched.running ? 'on' : 'off')} />
          <b>调度器{sched.running ? '运行中' : '未运行'}</b>
          <span>时区 {sched.timezone}</span>
          <span>每 {sched.tick_seconds} 秒检查一次</span>
          <span>启动于 {fmtDateTime(sched.started_at)}</span>
        </div>
      )}
      <ErrorBox error={res.error} onRetry={() => res.reload()} />
      {res.loading && !res.data ? <Spinner /> : (
        <Card title="任务列表" subtitle={`共 ${jobs.length} 个定时任务；启用的任务将按 next_run_at 自动执行`}>
          {jobs.length === 0 ? (
            <Empty title="还没有定时任务" desc="创建任务后，系统将在设定时间自动生成日报/周报/月报、发送邮件或抓取外部指标。" />
          ) : (
            <DataTable columns={[
              { key: 'name', title: '任务名称 / 类型', render: (j) => <span><b>{j.name}</b><small className="cell-sub">{JOB_TYPE_LABELS[j.job_type] || j.job_type}{j.report_type ? ` · ${REPORT_TYPE_LABELS[j.report_type]}` : ''}</small></span> },
              { key: 'schedule', title: '调度周期', render: (j) => (
                <span><b>{SCHED_LABEL[j.schedule_type] || j.schedule_type} {j.time_of_day}</b><small className="cell-sub">{j.schedule_type === 'weekly' ? `每${WEEKDAYS[j.day_of_week] || ''}` : j.schedule_type === 'monthly' ? `每月 ${j.day_of_month} 日` : '每日执行'}</small></span>
              ) },
              { key: 'enabled', title: '启用', render: (j) => (
                <button type="button" className={cx('toggle small', j.enabled && 'on')} onClick={() => toggle(j)} aria-pressed={j.enabled} title={j.enabled ? '点击停用' : '点击启用'}><span /></button>
              ) },
              { key: 'next', title: '下次执行 / 上次执行', render: (j) => (
                <span className="mono small-text">{j.enabled ? fmtDateTime(j.next_run_at) : '已停用'}<small className="cell-sub">上次 {j.last_run_at ? fmtDateTime(j.last_run_at) : '—'}</small></span>
              ) },
              { key: 'last', title: '最近结果', render: (j) => (
                <span>
                  {j.last_status ? <Badge tone={j.last_status === 'success' ? 'teal' : j.last_status === 'failed' ? 'danger' : 'amber'}>{j.last_status === 'success' ? '成功' : j.last_status === 'failed' ? '失败' : j.last_status}</Badge> : <span className="muted">未执行</span>}
                  {j.last_error && <small className="cell-sub text-danger" title={j.last_error}>{String(j.last_error).slice(0, 30)}</small>}
                </span>
              ) },
              { key: 'email', title: '邮件安全', render: (j) => j.job_type === 'report_email' ? (
                <span className="flag-line">
                  {(j.recipients || []).length > 0 ? <Badge tone="neutral">{j.recipients.length} 收件人</Badge> : <Badge tone="amber">默认收件人</Badge>}
                  {j.allow_real_send && j.confirm_real_send ? <Badge tone="teal">允许真实发送</Badge> : <Badge tone="violet">dry-run</Badge>}
                </span>
              ) : '—' },
              { key: 'actions', title: '操作', render: (j) => (
                <div className="row-actions">
                  <Button size="sm" icon={Play} onClick={() => runNow(j)} disabled={busyId === j.id}>{busyId === j.id ? '执行中…' : '立即执行'}</Button>
                  <Button size="sm" variant="ghost" icon={Edit3} onClick={() => openEdit(j)}>编辑</Button>
                  <Button size="sm" variant="ghost" icon={Trash2} onClick={() => remove(j)}>删除</Button>
                </div>
              ) },
            ]} rows={jobs} rowKey={(j) => j.id} />
          )}
        </Card>
      )}
      <Modal open={!!modal} onClose={() => setModal(null)} width={760}
        title={modal?.mode === 'create' ? '新建定时任务' : `编辑定时任务 #${modal?.job?.id}`}
        subtitle="时间均按 Asia/Shanghai 时区计算；修改后重新计算下次执行时间"
        footer={<>
          <Button onClick={() => setModal(null)} disabled={saving}>取消</Button>
          <Button variant="primary" onClick={save} disabled={saving}>{saving ? '保存中…' : '保存任务'}</Button>
        </>}>
        <div className="form-grid two">
          <Field label="任务名称" className="span-2"><input value={form.name} onChange={(e) => set('name', e.target.value)} placeholder="例如：每日供应链运营日报" /></Field>
          <Field label="任务类型">
            <Select
              value={form.job_type}
              onChange={(v) => set('job_type', v)}
              options={Object.entries(JOB_TYPE_LABELS).map(([k, v]) => ({ value: k, label: v }))}
              ariaLabel="任务类型"
            />
          </Field>
          {isReportJob ? (
            <Field label="报告类型">
              <Select
                value={form.report_type}
                onChange={(v) => set('report_type', v)}
                options={Object.entries(REPORT_TYPE_LABELS).map(([k, v]) => ({ value: k, label: v }))}
                ariaLabel="报告类型"
              />
            </Field>
          ) : <Field label="说明"><div className="readonly-note">抓取世界银行公开行业指标并更新外部数据看板</div></Field>}
          <Field label="调度周期">
            <Select
              value={form.schedule_type}
              onChange={(v) => set('schedule_type', v)}
              options={[{ value: 'daily', label: '每天' }, { value: 'weekly', label: '每周' }, { value: 'monthly', label: '每月' }]}
              ariaLabel="调度周期"
            />
          </Field>
          <Field label="执行时间 (HH:MM)"><input type="time" value={form.time_of_day} onChange={(e) => set('time_of_day', e.target.value)} /></Field>
          {form.schedule_type === 'weekly' && (
            <Field label="星期"><Select value={form.day_of_week} onChange={(v) => set('day_of_week', v)} options={WEEKDAYS.map((w, i) => ({ value: i, label: w }))} ariaLabel="星期" /></Field>
          )}
          {form.schedule_type === 'monthly' && (
            <Field label="每月日期" hint="建议 1-28，避免月末缺失"><input type="number" min="1" max="28" value={form.day_of_month} onChange={(e) => set('day_of_month', e.target.value)} /></Field>
          )}
          {isReportJob && (
            <>
              <Field label="筛选 · 工厂"><Select value={form.filters.factory} onChange={(v) => setFilter('factory', v)} options={[{ value: '', label: '全部' }, ...(options?.factories || []).map((x) => ({ value: x.code, label: `${x.code} · ${x.name}` }))]} ariaLabel="筛选工厂" /></Field>
              <Field label="筛选 · 仓库"><Select value={form.filters.warehouse} onChange={(v) => setFilter('warehouse', v)} options={[{ value: '', label: '全部' }, ...(options?.warehouses || []).map((x) => ({ value: x.code, label: `${x.code} · ${x.name}` }))]} ariaLabel="筛选仓库" /></Field>
              <Field label="筛选 · 产品"><Select value={form.filters.product} onChange={(v) => setFilter('product', v)} options={[{ value: '', label: '全部' }, ...(options?.products || []).map((x) => ({ value: x.code, label: `${x.code} · ${x.name}` }))]} ariaLabel="筛选产品" /></Field>
              <Field label="筛选 · 物料"><Select value={form.filters.material} onChange={(v) => setFilter('material', v)} options={[{ value: '', label: '全部' }, ...(options?.materials || []).map((x) => ({ value: x.code, label: `${x.code} · ${x.name}` }))]} ariaLabel="筛选物料" /></Field>
            </>
          )}
          {isEmailJob && (
            <>
              <Field label="收件人" hint="多个邮箱逗号分隔；留空则使用邮箱配置默认收件人" className="span-2"><input value={form.recipients} onChange={(e) => set('recipients', e.target.value)} placeholder="ops@example.com" /></Field>
              <Field label="抄送 CC" className="span-2"><input value={form.cc} onChange={(e) => set('cc', e.target.value)} /></Field>
              <div className="span-2 toggle-stack">
                <Toggle checked={form.allow_real_send} onChange={(v) => set('allow_real_send', v)} label="允许真实发送" desc="定时任务必须同时勾选允许真实发送与确认真实发送，且邮箱真实发送条件全部满足，否则自动降级 dry-run" />
                <Toggle checked={form.confirm_real_send} onChange={(v) => set('confirm_real_send', v)} label="二次确认真实发送" desc="对定时任务的真实发送进行预先确认（每次发送仍受邮箱配置与白名单约束）" />
              </div>
            </>
          )}
          <div className="span-2"><Toggle checked={form.enabled} onChange={(v) => set('enabled', v)} label="启用任务" desc="停用后不再自动执行，仍可点击「立即执行」" /></div>
          {isEmailJob && (
            <>
              <Field label="主题模板（可选）" className="span-2"><input value={form.subject_template} onChange={(e) => set('subject_template', e.target.value)} placeholder="留空使用邮箱配置模板" /></Field>
              <Field label="正文模板（可选）" className="span-2"><textarea rows={4} value={form.body_template} onChange={(e) => set('body_template', e.target.value)} placeholder="留空使用邮箱配置模板" /></Field>
            </>
          )}
        </div>
        {isEmailJob && <Notice tone="amber">提示：定时任务无法进行人工逐次确认，因此仅当同时勾选「允许真实发送」与「二次确认真实发送」且邮箱能力满足时才真实发送；否则仅生成 dry-run 记录。</Notice>}
      </Modal>
    </div>
  )

}
