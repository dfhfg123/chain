import React from 'react'
import { X, AlertTriangle, Loader2, Inbox, ChevronLeft, ChevronRight } from 'lucide-react'
import { fmtAgg } from '../format'

export function cx(...xs) { return xs.filter(Boolean).join(' ') }

export function Card({ title, subtitle, actions, children, className = '', pad = true }) {
  return (
    <section className={cx('card', className)}>
      {(title || actions) && (
        <div className="card-head">
          <div>
            {title && <h3 className="card-title">{title}</h3>}
            {subtitle && <div className="card-sub">{subtitle}</div>}
          </div>
          {actions && <div className="card-actions">{actions}</div>}
        </div>
      )}
      <div className={pad ? 'card-body' : ''}>{children}</div>
    </section>
  )
}

export function Badge({ tone = 'neutral', children, dot = false, title }) {
  return (
    <span className={cx('badge', `badge-${tone}`)} title={title}>
      {dot && <i className="dot" />}
      {children}
    </span>
  )
}

export function Button({ variant = 'default', size = 'md', icon: Icon, children, className = '', ...rest }) {
  return (
    <button className={cx('btn', `btn-${variant}`, `btn-${size}`, className)} {...rest}>
      {Icon && <Icon size={size === 'sm' ? 14 : 16} className={rest.disabled ? '' : ''} />}
      {children !== undefined && <span>{children}</span>}
    </button>
  )
}

export function IconButton({ icon: Icon, title, className = '', ...rest }) {
  return (
    <button className={cx('icon-btn', className)} title={title} {...rest}>
      <Icon size={16} />
    </button>
  )
}

export function AggValue({ agg, className = '' }) {
  const r = fmtAgg(agg)
  if (r.kind === 'single') return <span className={cx('agg-single', className)}>{r.text}</span>
  if (r.kind === 'groups') {
    return (
      <span className={cx('agg-groups', className)} title={r.reason}>
        {r.groups.map((g) => (
          <span className="agg-chip" key={g.unit || Math.random()}>
            <b>{g.value !== null && g.value !== undefined ? Number(g.value).toLocaleString('zh-CN', { maximumFractionDigits: 2 }) : 'N/A'}</b>
            <small>{g.unit || ''}</small>
          </span>
        ))}
        {r.reason && <span className="agg-note">按单位分组</span>}
      </span>
    )
  }
  return (
    <span className={cx('agg-na', className)} title={r.reason}>
      N/A{agg?.unavailable_reason ? <small>（{agg.unavailable_reason}）</small> : null}
    </span>
  )
}

export function RateValue({ value, reason, className = '' }) {
  if (value === null || value === undefined) {
    return <span className={cx('agg-na', className)} title={reason || '无可计算数据'}>N/A{reason ? <small>（{reason}）</small> : null}</span>
  }
  return <span className={cx('agg-single', className)}>{(Number(value) * 100).toFixed(1)}%</span>
}

export function Kpi({ label, value, sub, tone = 'default', icon: Icon, hint }) {
  return (
    <div className={cx('kpi', `kpi-${tone}`)} title={hint}>
      <div className="kpi-top">
        <span className="kpi-label">{label}</span>
        {Icon && <span className="kpi-icon"><Icon size={16} /></span>}
      </div>
      <div className="kpi-value">{value}</div>
      {sub && <div className="kpi-sub">{sub}</div>}
    </div>
  )
}

export function SectionTitle({ eyebrow, title, desc, actions }) {
  return (
    <div className="section-title">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h2>{title}</h2>
        {desc && <p>{desc}</p>}
      </div>
      {actions && <div className="section-actions">{actions}</div>}
    </div>
  )
}

export function Segmented({ options, value, onChange }) {
  return (
    <div className="segmented">
      {options.map((o) => (
        <button key={o.value} className={cx('seg-item', value === o.value && 'active')} onClick={() => onChange(o.value)} type="button">
          {o.label}
          {o.count !== undefined && <span className="seg-count">{o.count}</span>}
        </button>
      ))}
    </div>
  )
}

export function Spinner({ label = '加载中…' }) {
  return <div className="spinner-wrap"><Loader2 className="spin" size={18} /><span>{label}</span></div>
}

export function Empty({ title = '暂无数据', desc = '' }) {
  return (
    <div className="empty">
      <Inbox size={26} />
      <b>{title}</b>
      {desc && <span>{desc}</span>}
    </div>
  )
}

export function ErrorBox({ error, onRetry }) {
  if (!error) return null
  return (
    <div className="error-box">
      <AlertTriangle size={18} />
      <div>
        <b>发生错误</b>
        <p>{String(error.message || error)}</p>
      </div>
      {onRetry && <Button size="sm" onClick={onRetry}>重试</Button>}
    </div>
  )
}

export function Notice({ tone = 'info', children, icon: Icon = AlertTriangle }) {
  return (
    <div className={cx('notice', `notice-${tone}`)}>
      <Icon size={16} />
      <div>{children}</div>
    </div>
  )
}

export function Warnings({ items }) {
  if (!items || !items.length) return null
  return (
    <div className="warn-list">
      {items.map((w, i) => (
        <div className="warn-line" key={i}><AlertTriangle size={13} /><span>{w}</span></div>
      ))}
    </div>
  )
}

export function Modal({ open, title, subtitle, onClose, children, footer, width = 640 }) {
  if (!open) return null
  return (
    <div className="modal-mask" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose?.() }}>
      <div className="modal" style={{ maxWidth: width }}>
        <div className="modal-head">
          <div>
            <h3>{title}</h3>
            {subtitle && <p>{subtitle}</p>}
          </div>
          <IconButton icon={X} title="关闭" onClick={onClose} />
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  )
}

export function DataTable({ columns, rows, rowKey, empty = '暂无数据', dense = false, maxHeight, onRowClick }) {
  if (!rows || !rows.length) return <Empty title={empty} />
  return (
    <div className={cx('table-wrap', dense && 'dense')} style={maxHeight ? { maxHeight, overflowY: 'auto' } : undefined}>
      <table className="data-table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} style={{ width: c.width, textAlign: c.align || 'left' }}>{c.title}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, idx) => (
            <tr key={rowKey ? rowKey(r, idx) : idx} onClick={onRowClick ? () => onRowClick(r) : undefined} className={onRowClick ? 'clickable' : ''}>
              {columns.map((c) => (
                <td key={c.key} style={{ textAlign: c.align || 'left' }}>{c.render ? c.render(r, idx) : (r[c.key] ?? 'N/A')}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function Pagination({ page, pageSize, total, onChange }) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  return (
    <div className="pagination">
      <span>共 {total} 条 · 第 {page} / {pages} 页</span>
      <div className="pager-btns">
        <IconButton icon={ChevronLeft} title="上一页" disabled={page <= 1} onClick={() => onChange(page - 1)} />
        <IconButton icon={ChevronRight} title="下一页" disabled={page >= pages} onClick={() => onChange(page + 1)} />
      </div>
    </div>
  )
}

export function Field({ label, hint, children, className = '' }) {
  return (
    <label className={cx('field', className)}>
      <span className="field-label">{label}{hint && <em>{hint}</em>}</span>
      {children}
    </label>
  )
}

export function Toggle({ checked, onChange, label, desc }) {
  return (
    <label className="toggle-row">
      <button type="button" className={cx('toggle', checked && 'on')} onClick={() => onChange(!checked)} aria-pressed={checked}>
        <span />
      </button>
      <div>
        <b>{label}</b>
        {desc && <small>{desc}</small>}
      </div>
    </label>
  )
}

export const ALERT_TYPE_LABELS = {
  low_stock: '库存低位',
  mrp_shortage: 'MRP 短缺',
  purchase_delay: '采购延迟',
  order_overdue: '订单逾期',
}
export const ALERT_STATUS_LABELS = {
  open: '待处理',
  handled: '已确认',
  resolved: '已解决',
}
export const SEVERITY_LABELS = { critical: '严重', warning: '警告', info: '提示' }
export const REPORT_TYPE_LABELS = { daily: '日报', weekly: '周报', monthly: '月报' }
export const JOB_TYPE_LABELS = { report_generate: '生成报表', report_email: '生成并发送报表邮件', external_fetch: '抓取外部行业数据' }

export function severityTone(s) { return s === 'critical' ? 'danger' : s === 'warning' ? 'amber' : 'teal' }
export function alertTone(t) { return t === 'mrp_shortage' ? 'amber' : t === 'low_stock' ? 'teal' : t === 'purchase_delay' ? 'violet' : 'danger' }
