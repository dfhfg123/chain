import React, { useState } from 'react'
import { CheckCircle2, ClipboardList, Clock3, RefreshCw, Search, TriangleAlert } from 'lucide-react'
import { api } from '../api'
import { fmtNum } from '../format'
import { useLoad } from '../hooks'
import FilterBar from '../components/FilterBar'
import { TrendChart, StatusDonut } from '../components/Charts'
import {
  AggValue, Badge, Button, Card, DataTable, ErrorBox, Kpi, Pagination, RateValue,
  SectionTitle, Spinner, Warnings, cx,
} from '../components/Ui'

const STATUS_LABEL = { completed: '已完成', overdue: '已逾期', partial: '部分交付', open: '未交付', invalid_unit: '单位异常' }
const STATUS_TONE = { completed: 'teal', overdue: 'danger', partial: 'amber', open: 'neutral', invalid_unit: 'violet' }
const STATUS_COLOR = { completed: '#0f766e', overdue: '#b42318', partial: '#d97706', open: '#94a3b8', invalid_unit: '#7c3aed' }

export default function Orders({ options, filters, setFilters, refreshTick, notify }) {
  const [page, setPage] = useState(1)
  const [pageSize] = useState(15)
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState({ key: 'order_date', order: 'desc' })
  const a = useLoad(() => api('/orders/analysis', { params: filters }), [JSON.stringify(filters), refreshTick])
  const det = useLoad(
    () => api('/orders/details', { params: { ...filters, page, page_size: pageSize, search, sort: sort.key, order: sort.order } }),
    [JSON.stringify(filters), page, pageSize, search, sort.key, sort.order, refreshTick],
  )
  const d = a.data
  const k = d?.kpis

  function changeSort(key) {
    setSort((s) => ({ key, order: s.key === key && s.order === 'desc' ? 'asc' : 'desc' }))
    setPage(1)
  }
  const sortMark = (key) => (sort.key === key ? (sort.order === 'desc' ? ' ↓' : ' ↑') : '')

  const cols = [
    { key: 'order_no', title: '订单号 / 行', render: (r) => <span className="mono"><b>{r.order_no}</b> #{r.line_no}</span> },
    { key: 'customer_name', title: '客户', render: (r) => <span><b>{r.customer_code}</b><small className="cell-sub">{r.customer_name}</small></span> },
    { key: 'product_name', title: '产品', render: (r) => <span><b>{r.product_code}</b><small className="cell-sub">{r.product_name}</small></span> },
    { key: 'order_date', title: '订单日期' + sortMark('order_date'), render: (r) => <span className="mono">{r.order_date}</span> },
    { key: 'required_date', title: '要求交付' + sortMark('required_date'), render: (r) => <span className="mono">{r.required_date || 'N/A'}</span> },
    { key: 'delivery_date', title: '实际交付', render: (r) => <span className="mono">{r.delivery_date || '—'}</span> },
    { key: 'ordered_qty', title: '订购 / 交付 / 未交', align: 'right', render: (r) => (
      <span className="qty-stack">
        <b>{fmtNum(r.ordered_qty)}</b> / {fmtNum(r.delivered_qty)} / <em>{fmtNum(r.open_qty)}</em> {r.unit || r.base_unit || ''}
      </span>
    ) },
    { key: 'status', title: '状态', render: (r) => <Badge tone={STATUS_TONE[r.status] || 'neutral'}>{STATUS_LABEL[r.status] || r.status}</Badge> },
    { key: 'late_days', title: '逾期/延迟', align: 'right', render: (r) => r.late_days ? <span className="text-danger">{r.late_days} 天</span> : (r.is_on_time ? <span className="text-ok">准时</span> : '—') },
  ]

  return (
    <div className="page">
      <SectionTitle eyebrow="ORDER FULFILLMENT" title="订单履约分析"
        desc="按订单日期统计履约率、准时率、逾期情况与客户分布；未到期订单不计入准时率分母，缺失交付日期单独提示。"
        actions={<Button icon={RefreshCw} onClick={() => { a.reload(true); det.reload(true) }} disabled={a.loading || det.loading}>刷新</Button>} />
      <FilterBar options={options} filters={filters} onChange={(f) => { setFilters(f); setPage(1) }} onReset={() => { setFilters({}); setPage(1) }} />
      <ErrorBox error={a.error} onRetry={() => a.reload()} />
      {a.loading && !d ? <Spinner /> : null}
      {d && (
        <>
          <div className="kpi-grid kpi-grid-4">
            <Kpi label="订单履约率" icon={ClipboardList} tone="teal"
              value={<RateValue value={k.fulfillment_rate.value} reason={k.fulfillment_rate.unavailable_reason} />}
              sub={`${fmtNum(k.fulfillment_rate.groups?.[0]?.numerator)} / ${fmtNum(k.fulfillment_rate.groups?.[0]?.denominator)} ${k.fulfillment_rate.groups?.[0]?.unit || ''}`} />
            <Kpi label="订单准时率" icon={CheckCircle2} tone="teal"
              value={<RateValue value={k.on_time_rate.value} reason={k.on_time_rate.unavailable_reason} />}
              sub={`可判断 ${k.judgeable_lines} 行 · 准时 ${k.on_time_lines} 行 · 不可判断 ${k.not_judgeable_lines} 行`} />
            <Kpi label="逾期订单" icon={TriangleAlert} tone={k.overdue_lines > 0 ? 'danger' : 'teal'}
              value={`${k.overdue_lines} 行`}
              sub={`涉及 ${k.overdue_orders} 个订单 · 逾期数量 ${k.overdue_qty.value ?? '多单位分组'}`} />
            <Kpi label="订单总量 / 未交" icon={Clock3} tone="amber"
              value={<AggValue agg={k.ordered_qty} />}
              sub={<span>交付 <AggValue agg={k.delivered_qty} /> · 未交 <AggValue agg={k.open_qty} /></span>} />
          </div>
          <Warnings items={d.warnings} />
          <div className="grid-2-1">
            <Card title="履约趋势" subtitle="订购、交付与履约率随时间变化；多单位无法汇总时曲线中断表示 N/A">
              <TrendChart height={270} data={d.trend}
                series={[
                  { key: 'order_qty', name: '订购数量', color: '#0f766e', type: 'bar' },
                  { key: 'delivered_qty', name: '交付数量', color: '#d97706', type: 'bar' },
                  { key: 'fulfillment_rate', name: '履约率', color: '#0e7490', type: 'line', kind: 'pct', axis: 'right' },
                ]} dualAxis />
            </Card>
            <Card title="订单状态分布" subtitle={`共 ${k.order_lines} 条订单行`}>
              <StatusDonut totalLabel="订单行" data={Object.entries(d.status_breakdown).map(([s, v]) => ({ label: STATUS_LABEL[s] || s, value: v, color: STATUS_COLOR[s] || '#888' }))} />
              <div className="mini-metrics col">
                <div><span>无效单位行</span><b>{k.invalid_unit_lines}</b></div>
                <div><span>未到期订单行</span><b>{k.not_judgeable_lines - d.details.filter((r) => r.is_completed && !r.delivery_date).length}</b></div>
              </div>
            </Card>
          </div>
          <Card title="按客户汇总" subtitle="展示订单行数最多的前 15 个客户">
            <DataTable dense columns={[
              { key: 'customer', title: '客户', render: (r) => <span><b>{r.customer_code}</b> {r.customer_name}</span> },
              { key: 'lines', title: '订单行', align: 'right', render: (r) => r.order_lines },
              { key: 'overdue', title: '逾期行', align: 'right', render: (r) => r.overdue_lines > 0 ? <Badge tone="danger">{r.overdue_lines}</Badge> : '0' },
              { key: 'ordered', title: '订购数量', align: 'right', render: (r) => <AggValue agg={{ value: r.ordered, groups: r.ordered_groups }} /> },
              { key: 'delivered', title: '交付数量', align: 'right', render: (r) => <AggValue agg={{ value: r.delivered, groups: r.delivered_groups }} /> },
              { key: 'rate', title: '履约率', align: 'right', render: (r) => <RateValue value={r.fulfillment_rate} /> },
            ]} rows={d.by_customer} />
          </Card>
          <Card title="订单明细" subtitle={`共 ${det.data?.total ?? 0} 条，支持按订单号/客户/产品搜索与排序`}
            actions={(
              <div className="table-tools">
                <div className="search-box"><Search size={14} /><input placeholder="搜索订单号、客户、产品…" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1) }} /></div>
              </div>
            )}>
            <ErrorBox error={det.error} onRetry={() => det.reload()} />
            {det.loading && !det.data ? <Spinner /> : (
              <>
                <DataTable columns={cols.map((c) => ({ ...c, title: <span className="th-sort" onClick={() => ['order_date', 'required_date'].includes(c.key) && changeSort(c.key)}>{c.title}</span> }))} rows={det.data?.items || []} rowKey={(r) => `${r.order_no}-${r.line_no}`} />
                <Pagination page={page} pageSize={pageSize} total={det.data?.total || 0} onChange={setPage} />
              </>
            )}
          </Card>
        </>
      )}
    </div>
  )
}
