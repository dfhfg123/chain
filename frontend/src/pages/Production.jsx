import React from 'react'
import { Factory, Gauge, Layers3, RefreshCw, TriangleAlert } from 'lucide-react'
import { api } from '../api'
import { fmtNum } from '../format'
import { useLoad } from '../hooks'
import FilterBar from '../components/FilterBar'
import { TrendChart } from '../components/Charts'
import { AggValue, Badge, Button, Card, DataTable, ErrorBox, Kpi, RateValue, SectionTitle, Spinner, Warnings } from '../components/Ui'

const ROW_STATUS = { ok: '有效', missing_actual: '缺实际产量', invalid_unit: '单位无法换算' }
const ROW_TONE = { ok: 'teal', missing_actual: 'amber', invalid_unit: 'violet' }

export default function Production({ options, filters, setFilters, refreshTick }) {
  const res = useLoad(() => api('/production/analysis', { params: filters }), [JSON.stringify(filters), refreshTick])
  const d = res.data
  const k = d?.kpis
  return (
    <div className="page">
      <SectionTitle eyebrow="PRODUCTION ATTAINMENT" title="生产达成分析"
        desc="仅统计 confirmed / approved 状态计划；实际合格产量缺失的计划不计入达成率分母并单独标记。"
        actions={<Button icon={RefreshCw} onClick={() => res.reload(true)} disabled={res.loading}>刷新</Button>} />
      <FilterBar options={options} filters={filters} onChange={setFilters} onReset={() => setFilters({})} />
      <ErrorBox error={res.error} onRetry={() => res.reload()} />
      {res.loading && !d ? <Spinner /> : null}
      {d && (
        <>
          <div className="kpi-grid kpi-grid-4">
            <Kpi label="计划产量" icon={Layers3} value={<AggValue agg={k.planned_qty} />} sub={`${k.plan_rows} 条计划行`} />
            <Kpi label="实际合格产量" icon={Factory} tone="teal" value={<AggValue agg={k.actual_qty} />} sub={`缺失实际产量 ${k.missing_actual_rows} 行`} />
            <Kpi label="生产计划达成率" icon={Gauge} tone="amber" value={<RateValue value={k.achievement_rate.value} reason={k.achievement_rate.unavailable_reason} />}
              sub="实际/计划（仅有效配对行）" />
            <Kpi label="数据排除提示" icon={TriangleAlert} tone={k.missing_actual_rows + k.excluded_rows > 0 ? 'amber' : 'teal'}
              value={`${k.excluded_rows} 行排除`} sub={`草稿/取消计划 · 单位异常 ${k.invalid_unit_rows} 行`} />
          </div>
          <Warnings items={d.warnings} />
          <Card title="生产达成趋势" subtitle="计划量、实际合格产量与达成率">
            <TrendChart height={280} data={d.trend}
              series={[
                { key: 'planned_qty', name: '计划数量', color: '#94a3b8', type: 'bar' },
                { key: 'actual_qty', name: '实际产量', color: '#0f766e', type: 'bar' },
                { key: 'achievement_rate', name: '达成率', color: '#d97706', type: 'line', kind: 'pct', axis: 'right' },
              ]} dualAxis />
          </Card>
          <div className="grid-2">
            <Card title="按工厂达成" subtitle="计划与实际按工厂拆分">
              <DataTable dense columns={[
                { key: 'factory', title: '工厂', render: (r) => <span><b>{r.factory_code}</b> <small className="cell-sub">{r.factory_name}</small></span> },
                { key: 'rows', title: '计划行', align: 'right', render: (r) => r.plan_rows },
                { key: 'planned', title: '计划产量', align: 'right', render: (r) => <AggValue agg={{ value: r.planned_qty, groups: r.planned_groups }} /> },
                { key: 'actual', title: '实际产量', align: 'right', render: (r) => <AggValue agg={{ value: r.actual_qty, groups: r.actual_groups }} /> },
                { key: 'rate', title: '达成率', align: 'right', render: (r) => <RateValue value={r.achievement_rate} /> },
                { key: 'missing', title: '缺实际', align: 'right', render: (r) => r.missing_actual > 0 ? <Badge tone="amber">{r.missing_actual}</Badge> : '0' },
              ]} rows={d.by_factory} />
            </Card>
            <Card title="按产品达成" subtitle="计划与实际按产品拆分">
              <DataTable dense columns={[
                { key: 'product', title: '产品', render: (r) => <span><b>{r.product_code}</b> <small className="cell-sub">{r.product_name}</small></span> },
                { key: 'rows', title: '计划行', align: 'right', render: (r) => r.plan_rows },
                { key: 'planned', title: '计划产量', align: 'right', render: (r) => <AggValue agg={{ value: r.planned_qty, groups: r.planned_groups }} /> },
                { key: 'actual', title: '实际产量', align: 'right', render: (r) => <AggValue agg={{ value: r.actual_qty, groups: r.actual_groups }} /> },
                { key: 'rate', title: '达成率', align: 'right', render: (r) => <RateValue value={r.achievement_rate} /> },
                { key: 'missing', title: '缺实际', align: 'right', render: (r) => r.missing_actual > 0 ? <Badge tone="amber">{r.missing_actual}</Badge> : '0' },
              ]} rows={d.by_product} />
            </Card>
          </div>
          <Card title="生产计划明细" subtitle={`共 ${d.details.length} 条 confirmed/approved 计划`}>
            <DataTable columns={[
              { key: 'plan_no', title: '计划号', render: (r) => <span className="mono">{r.plan_no}</span> },
              { key: 'factory_code', title: '工厂' },
              { key: 'product_code', title: '产品', render: (r) => <span><b>{r.product_code}</b> <small className="cell-sub">{r.product_name}</small></span> },
              { key: 'plan_date', title: '计划日期', render: (r) => <span className="mono">{r.plan_date}</span> },
              { key: 'planned', title: '计划数量', align: 'right', render: (r) => `${fmtNum(r.planned_qty)} ${r.unit || ''}` },
              { key: 'actual', title: '实际产量', align: 'right', render: (r) => r.actual_qty === null || r.actual_qty === undefined ? <span className="agg-na">N/A（未填报）</span> : `${fmtNum(r.actual_qty)} ${r.unit || ''}` },
              { key: 'rate', title: '达成率', align: 'right', render: (r) => <RateValue value={r.achievement_rate} reason={r.actual_qty === null ? '缺少实际产量' : null} /> },
              { key: 'status', title: '状态', render: (r) => <Badge tone={ROW_TONE[r.row_status] || 'neutral'}>{ROW_STATUS[r.row_status] || r.row_status}</Badge> },
            ]} rows={d.details} rowKey={(r, i) => `${r.plan_no}-${i}`} />
          </Card>
        </>
      )}
    </div>
  )
}
