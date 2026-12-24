import React from 'react'
import { CheckCircle2, Clock4, PackageCheck, RefreshCw, ShoppingCart, Timer, TriangleAlert, Truck } from 'lucide-react'
import { api } from '../api'
import { fmtNum } from '../format'
import { useLoad } from '../hooks'
import FilterBar from '../components/FilterBar'
import { TrendChart } from '../components/Charts'
import { AggValue, Badge, Button, Card, DataTable, ErrorBox, Kpi, RateValue, SectionTitle, Spinner, Warnings } from '../components/Ui'

export default function Purchase({ options, filters, setFilters, refreshTick }) {
  const res = useLoad(() => api('/purchase/analysis', { params: filters }), [JSON.stringify(filters), refreshTick])
  const d = res.data
  const k = d?.kpis
  return (
    <div className="page">
      <SectionTitle eyebrow="PROCUREMENT & SUPPLIER PERFORMANCE" title="采购与供应商"
        desc="采购到货率按合格收货量/订购量计算；准时率仅统计已完成且可判断的采购行；未关闭逾期与延期完成分别标识，已取消行排除并提示。"
        actions={<Button icon={RefreshCw} onClick={() => res.reload(true)} disabled={res.loading}>刷新</Button>} />
      <FilterBar options={options} filters={filters} onChange={setFilters} onReset={() => setFilters({})} />
      <ErrorBox error={res.error} onRetry={() => res.reload()} />
      {res.loading && !d ? <Spinner /> : null}
      {d && (
        <>
          <div className="kpi-grid kpi-grid-4">
            <Kpi label="采购到货率" icon={PackageCheck} tone="teal"
              value={<RateValue value={k.received_rate.value} reason={k.received_rate.unavailable_reason} />}
              sub="合格收货数量 / 订购数量" />
            <Kpi label="采购准时率" icon={CheckCircle2} tone="teal"
              value={<RateValue value={k.on_time_rate.value} reason={k.on_time_rate.unavailable_reason} />}
              sub={`可判断 ${k.judgeable_lines} 行 · 准时 ${k.on_time_lines} 行 · 延期完成 ${k.late_completed_lines} 行`} />
            <Kpi label="未关闭逾期行" icon={Clock4} tone={k.open_overdue_lines > 0 ? 'danger' : 'teal'}
              value={k.open_overdue_lines}
              sub={`未到期未完成 ${k.open_and_not_due_lines} 行 · 已取消排除 ${k.cancelled_lines} 行`} />
            <Kpi label="平均延迟天数" icon={Timer} tone="amber"
              value={k.avg_delay_days !== null ? `${k.avg_delay_days} 天` : 'N/A'}
              sub={k.avg_delay_days_reason || '仅已完成且可判断行；负数表示提前'} />
          </div>
          <div className="kpi-grid kpi-grid-4">
            <Kpi label="采购行数" icon={ShoppingCart} value={k.po_lines} sub={`已完成 ${k.completed_lines} 行`} />
            <Kpi label="订购数量" icon={Truck} value={<AggValue agg={k.ordered_qty} />} sub="按单位分组展示" />
            <Kpi label="合格收货" icon={PackageCheck} value={<AggValue agg={k.received_qty} />} sub={<span>拒收 <AggValue agg={k.rejected_qty} /></span>} />
            <Kpi label="未交数量" icon={TriangleAlert} tone="amber" value={<AggValue agg={k.outstanding_qty} />} sub={`单位异常 ${k.invalid_unit_lines} 行`} />
          </div>
          <Warnings items={d.warnings} />
          <Card title="采购到货趋势" subtitle="按下单日期分桶；订购与合格收货数量">
            <TrendChart height={260} data={d.trend}
              series={[
                { key: 'ordered_qty', name: '订购数量', color: '#7c3aed', type: 'bar' },
                { key: 'received_qty', name: '合格收货数量', color: '#0f766e', type: 'bar' },
              ]} />
          </Card>
          <Card title="供应商绩效" subtitle="综合准时率、延迟天数、未关闭逾期与质量合格情况">
            <DataTable columns={[
              { key: 'sup', title: '供应商', render: (r) => <span><b>{r.supplier_code}</b><small className="cell-sub">{r.supplier_name}</small></span> },
              { key: 'po_lines', title: '采购行 / 已完成', align: 'right', render: (r) => `${r.po_lines} / ${r.completed_lines}` },
              { key: 'judge', title: '可判断 / 准时', align: 'right', render: (r) => `${r.judgeable_lines} / ${r.on_time_lines}` },
              { key: 'on_time', title: '准时率', align: 'right', render: (r) => <RateValue value={r.on_time_rate} reason={r.on_time_rate_reason} /> },
              { key: 'delay', title: '平均延迟天数', align: 'right', render: (r) => r.avg_delay_days !== null ? r.avg_delay_days : <span className="agg-na">N/A</span> },
              { key: 'late', title: '延期完成', align: 'right', render: (r) => r.late_lines > 0 ? <Badge tone="amber">{r.late_lines}</Badge> : '0' },
              { key: 'overdue', title: '未关闭逾期', align: 'right', render: (r) => r.open_overdue_lines > 0 ? <Badge tone="danger">{r.open_overdue_lines}</Badge> : '0' },
              { key: 'qual', title: '数量合格率', align: 'right', render: (r) => <AggValue agg={r.qualified_rate} /> },
              { key: 'qline', title: '无拒收行占比', align: 'right', render: (r) => <RateValue value={r.qualified_line_rate} /> },
            ]} rows={d.suppliers} rowKey={(r) => r.supplier_code} />
          </Card>
          <div className="grid-2">
            <Card title="按物料未交数量" subtitle="仅统计有效采购行">
              <DataTable dense columns={[
                { key: 'mat', title: '物料', render: (r) => <span><b>{r.material_code}</b><small className="cell-sub">{r.material_name}</small></span> },
                { key: 'unit', title: '单位' },
                { key: 'out', title: '未交数量', align: 'right', render: (r) => <AggValue agg={{ value: r.outstanding_qty, groups: r.outstanding_groups }} /> },
                { key: 'lines', title: '采购行', align: 'right', render: (r) => r.po_lines },
                { key: 'overdue', title: '未关闭逾期', align: 'right', render: (r) => r.open_overdue_lines > 0 ? <Badge tone="danger">{r.open_overdue_lines}</Badge> : '0' },
              ]} rows={d.by_material} rowKey={(r) => r.material_code} />
            </Card>
            <Card title="未关闭逾期采购行" subtitle="承诺到货日早于 as_of 且尚未完成">
              <DataTable dense empty="没有未关闭的逾期采购行" columns={[
                { key: 'po', title: '采购单', render: (r) => <span className="mono"><b>{r.po_no}</b> #{r.line_no}</span> },
                { key: 'sup', title: '供应商', render: (r) => r.supplier_name },
                { key: 'mat', title: '物料', render: (r) => r.material_code },
                { key: 'promised', title: '承诺到货', render: (r) => <span className="mono">{r.promised_date}</span> },
                { key: 'out', title: '未交', align: 'right', render: (r) => `${fmtNum(r.outstanding_qty)} ${r.unit || r.base_unit || ''}` },
                { key: 'late', title: '逾期天数', align: 'right', render: (r) => <b className="text-danger">{r.delay_days ?? '—'} 天</b> },
              ]} rows={d.details.filter((r) => r.is_open_overdue)} rowKey={(r) => `${r.po_no}-${r.line_no}`} />
            </Card>
          </div>
          <Card title="采购明细" subtitle={`共 ${d.details.length} 条有效采购行（已排除取消行）`}>
            <DataTable columns={[
              { key: 'po', title: '采购单 / 行', render: (r) => <span className="mono"><b>{r.po_no}</b> #{r.line_no}</span> },
              { key: 'supplier', title: '供应商', render: (r) => <span><b>{r.supplier_code}</b><small className="cell-sub">{r.supplier_name}</small></span> },
              { key: 'factory', title: '工厂' },
              { key: 'material', title: '物料', render: (r) => <span><b>{r.material_code}</b><small className="cell-sub">{r.material_name}</small></span> },
              { key: 'order_date', title: '下单日期', render: (r) => <span className="mono">{r.order_date}</span> },
              { key: 'promised', title: '承诺到货', render: (r) => <span className="mono">{r.promised_date}</span> },
              { key: 'qty', title: '订购 / 合格 / 拒收 / 未交', align: 'right', render: (r) => `${fmtNum(r.ordered_qty)} / ${fmtNum(r.received_qty)} / ${fmtNum(r.rejected_qty)} / ${fmtNum(r.outstanding_qty)} ${r.unit || r.base_unit || ''}` },
              { key: 'receipt', title: '收货日期', render: (r) => <span className="mono">{r.receipt_date || '—'}</span> },
              { key: 'state', title: '状态', render: (r) => <Badge tone={r.is_open_overdue || r.is_late_completed ? 'danger' : r.is_completed ? (r.is_judgeable ? 'teal' : 'neutral') : 'amber'}>{r.is_open_overdue ? '逾期未交' : r.is_late_completed ? '延期完成' : r.is_completed ? (r.is_judgeable ? '准时完成' : '已完成·日期缺失') : '未到期'}</Badge> },
              { key: 'delay', title: '延迟', align: 'right', render: (r) => r.delay_days !== null && r.delay_days !== undefined ? (r.delay_days > 0 ? <span className="text-danger">+{r.delay_days} 天</span> : <span className="text-ok">{r.delay_days} 天</span>) : '—' },
            ]} rows={d.details} rowKey={(r) => `${r.po_no}-${r.line_no}`} />
          </Card>
        </>
      )}
    </div>
  )
}
