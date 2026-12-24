import React, { useState } from 'react'
import { BellRing, CheckCheck, CircleAlert, RefreshCw, ShieldAlert, Sparkles } from 'lucide-react'
import { api } from '../api'
import { fmtDateTime } from '../format'
import { useLoad } from '../hooks'
import { Badge, Button, Card, DataTable, Empty, ErrorBox, Kpi, SectionTitle, Segmented, Spinner, alertTone, ALERT_STATUS_LABELS, ALERT_TYPE_LABELS, SEVERITY_LABELS, cx } from '../components/Ui'

export default function Alerts({ refreshTick, notify, navigate }) {
  const [type, setType] = useState('all')
  const [status, setStatus] = useState('all')
  const [busy, setBusy] = useState(false)
  const params = {}
  if (type !== 'all') params.alert_type = type
  if (status !== 'all') params.status = status
  const res = useLoad(() => api('/alerts', { params }), [type, status, refreshTick])
  const all = useLoad(() => api('/alerts'), [refreshTick])
  const d = res.data
  const totalCounts = all.data?.counts_by_type || {}

  async function refresh() {
    setBusy(true)
    try {
      const r = await api('/alerts/refresh', { method: 'POST', body: {} })
      notify(`预警已重新计算，当前命中 ${r.total} 条`)
      await Promise.all([res.reload(true), all.reload(true)])
    } catch (e) { notify(e.message, 'error') } finally { setBusy(false) }
  }

  async function setAlertStatus(id, next) {
    try {
      await api(`/alerts/${id}`, { method: 'PATCH', body: { status: next } })
      notify(`预警状态已更新为「${ALERT_STATUS_LABELS[next]}」`)
      await Promise.all([res.reload(true), all.reload(true)])
    } catch (e) { notify(e.message, 'error') }
  }

  const typeOptions = [
    { value: 'all', label: '全部类型', count: all.data?.total || 0 },
    { value: 'low_stock', label: '库存低位', count: totalCounts.low_stock || 0 },
    { value: 'mrp_shortage', label: 'MRP 短缺', count: totalCounts.mrp_shortage || 0 },
    { value: 'purchase_delay', label: '采购延迟', count: totalCounts.purchase_delay || 0 },
    { value: 'order_overdue', label: '订单逾期', count: totalCounts.order_overdue || 0 },
  ]
  const statusOptions = [
    { value: 'all', label: '全部状态' },
    { value: 'open', label: '待处理' },
    { value: 'handled', label: '已确认' },
    { value: 'resolved', label: '已解决' },
  ]

  return (
    <div className="page">
      <SectionTitle eyebrow="EXCEPTION ALERTS" title="异常预警"
        desc="自动识别库存低于安全库存、MRP 净需求短缺、采购逾期未交与订单逾期四类异常；预警按条件自动重新打开或自动解决，可人工确认与标记解决。"
        actions={<Button variant="primary" icon={RefreshCw} onClick={refresh} disabled={busy}>{busy ? '重新计算中…' : '重新计算预警'}</Button>} />
      <div className="kpi-grid kpi-grid-5">
        <Kpi label="预警总数" icon={BellRing} tone="amber" value={all.data?.total ?? '—'} sub="当前全部命中条件" />
        {Object.entries(ALERT_TYPE_LABELS).map(([k, label]) => (
          <Kpi key={k} label={label} icon={k === 'mrp_shortage' ? ShieldAlert : CircleAlert} tone={k === 'mrp_shortage' ? 'amber' : k === 'low_stock' ? 'teal' : k === 'purchase_delay' ? 'violet' : 'danger'}
            value={totalCounts[k] ?? 0} sub="点击下方类型筛选查看" />
        ))}
      </div>
      <Card>
        <div className="alert-toolbar">
          <Segmented options={typeOptions} value={type} onChange={setType} />
          <Segmented options={statusOptions} value={status} onChange={setStatus} />
        </div>
        <div className="alert-hint"><Sparkles size={14} /> 当前筛选：{type === 'all' ? '全部类型' : ALERT_TYPE_LABELS[type]} · {status === 'all' ? '全部状态' : ALERT_STATUS_LABELS[status]}；共 {d?.total ?? 0} 条</div>
        <ErrorBox error={res.error || all.error} onRetry={() => res.reload()} />
        {res.loading && !d ? <Spinner /> : null}
        {d && d.alerts.length === 0 && <Empty title="没有符合条件的预警" desc="可切换类型或状态筛选，或点击「重新计算预警」。" />}
        {d && d.alerts.length > 0 && (
          <div className="alert-list">
            {d.alerts.map((a) => (
              <div key={a.id} className={cx('alert-card', `sev-${a.severity}`)}>
                <div className="alert-card-head">
                  <div className="alert-tags">
                    <Badge tone={alertTone(a.alert_type)} dot>{ALERT_TYPE_LABELS[a.alert_type] || a.alert_type}</Badge>
                    <Badge tone={a.severity === 'critical' ? 'danger' : a.severity === 'warning' ? 'amber' : 'teal'}>{SEVERITY_LABELS[a.severity] || a.severity}</Badge>
                    <Badge tone={a.status === 'open' ? 'neutral' : a.status === 'resolved' ? 'teal' : 'violet'}>{ALERT_STATUS_LABELS[a.status] || a.status}</Badge>
                  </div>
                  <span className="alert-time">最近识别 {fmtDateTime(a.last_detected_at)}</span>
                </div>
                <h4>{a.title}</h4>
                <p>{a.description}</p>
                <div className="alert-card-foot">
                  <div className="alert-entity">
                    {a.entity && Object.entries(a.entity).slice(0, 5).map(([k, v]) => (
                      <span key={k}><em>{k}</em> {String(v)}</span>
                    ))}
                  </div>
                  <div className="alert-actions">
                    {a.status !== 'handled' && a.status !== 'resolved' && <Button size="sm" onClick={() => setAlertStatus(a.id, 'handled')}>确认</Button>}
                    {a.status !== 'resolved' && <Button size="sm" variant="primary" icon={CheckCheck} onClick={() => setAlertStatus(a.id, 'resolved')}>标记解决</Button>}
                    {a.status === 'resolved' && <Button size="sm" variant="ghost" onClick={() => setAlertStatus(a.id, 'open')}>重新打开</Button>}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  )
}

