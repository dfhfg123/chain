import React, { useState } from 'react'
import {
  Activity, AlertTriangle, ArrowUpRight, BellRing, Boxes, CalendarRange, CheckCircle2,
  ClipboardList, Factory, PlayCircle, RefreshCw, ShoppingCart, Truck, Warehouse,
} from 'lucide-react'
import { api, pollTask } from '../api'
import { fmtNum, fmtPct } from '../format'
import { useLoad } from '../hooks'
import FilterBar from '../components/FilterBar'
import { TrendChart, GroupBars, StatusDonut } from '../components/Charts'
import {
  AggValue, Badge, Button, Card, DataTable, Empty, ErrorBox, Kpi, RateValue,
  SectionTitle, Spinner, Warnings, alertTone, ALERT_TYPE_LABELS, SEVERITY_LABELS,
} from '../components/Ui'

const ALERT_COLORS = { low_stock: '#0f766e', mrp_shortage: '#d97706', purchase_delay: '#7c3aed', order_overdue: '#b42318' }

export default function Dashboard({ options, filters, setFilters, refreshTick, notify, navigate }) {
  const [busy, setBusy] = useState('')
  const params = { ...filters }
  const ov = useLoad(() => api('/dashboard/overview', { params }), [JSON.stringify(filters), refreshTick])
  const d = ov.data

  async function runMrp() {
    setBusy('mrp')
    try {
      const res = await api('/mrp/run', {
        method: 'POST',
        body: { as_of: filters.as_of || undefined, horizon_weeks: Number(filters.horizon_weeks || 8), factory: filters.factory || undefined, material: filters.material || undefined },
      })
      await new Promise((resolve) => pollTask(res.task.id, resolve))
      notify('MRP 已重新计算，可在「库存与 MRP」查看滚动计划')
      await ov.reload(true)
    } catch (e) { notify(e.message, 'error') } finally { setBusy('') }
  }

  async function refreshAlerts() {
    setBusy('alerts')
    try {
      const res = await api('/alerts/refresh', { method: 'POST', body: { as_of: filters.as_of || undefined } })
      notify(`预警已刷新，当前共 ${res.total} 条`)
      await ov.reload(true)
    } catch (e) { notify(e.message, 'error') } finally { setBusy('') }
  }

  const hasData = d && (d.orders.kpis.order_lines > 0 || d.production.kpis.plan_rows > 0 || d.inventory.kpis.item_count > 0)

  return (
    <div className="page">
      <SectionTitle
        eyebrow="OPERATIONS OVERVIEW"
        title="运营总览"
        desc="聚合订单履约、生产达成、库存健康、采购执行、MRP 短缺与异常预警，一屏掌握当前供应链运行态势。"
        actions={(
          <>
            <Button icon={RefreshCw} onClick={() => ov.reload(true)} disabled={ov.loading}>刷新</Button>
            <Button icon={BellRing} onClick={refreshAlerts} disabled={busy === 'alerts'}>{busy === 'alerts' ? '计算中…' : '刷新预警'}</Button>
            <Button icon={PlayCircle} variant="primary" onClick={runMrp} disabled={busy === 'mrp'}>{busy === 'mrp' ? 'MRP 计算中…' : '运行 MRP'}</Button>
          </>
        )}
      />
      <FilterBar options={options} filters={filters} onChange={setFilters} onReset={() => setFilters({})} showHorizon />
      <ErrorBox error={ov.error} onRetry={() => ov.reload()} />
      {ov.loading && !d ? <Spinner label="正在计算运营总览…" /> : null}
      {d && !hasData && (
        <Card>
          <Empty title="尚未接入业务数据" desc="你可以先加载内置模拟演示数据验证完整流程，或前往「数据接入」上传 CSV / XLSX。" />
          <div className="center-actions">
            <Button variant="primary" onClick={() => navigate('import')}>前往数据接入</Button>
            <Button onClick={() => navigate('system')}>系统与演示数据</Button>
          </div>
        </Card>
      )}
      {d && hasData && (
        <>
          <div className="kpi-grid">
            <Kpi label="订单履约率" icon={ClipboardList} tone="teal"
              value={<RateValue value={d.orders.kpis.fulfillment_rate.value} reason={d.orders.kpis.fulfillment_rate.unavailable_reason} />}
              sub={`${d.orders.kpis.order_lines} 订单行 · 逾期 ${d.orders.kpis.overdue_lines} 行`} />
            <Kpi label="订单准时率" icon={CheckCircle2} tone="teal"
              value={<RateValue value={d.orders.kpis.on_time_rate.value} reason={d.orders.kpis.on_time_rate.unavailable_reason} />}
              sub={`可判断 ${d.orders.kpis.judgeable_lines} 行 · 准时 ${d.orders.kpis.on_time_lines} 行`} />
            <Kpi label="生产计划达成率" icon={Factory} tone="amber"
              value={<RateValue value={d.production.kpis.achievement_rate.value} reason={d.production.kpis.achievement_rate.unavailable_reason} />}
              sub={`${d.production.kpis.plan_rows} 计划行 · 缺实际产量 ${d.production.kpis.missing_actual_rows} 行`} />
            <Kpi label="低库存物料" icon={Warehouse} tone={d.inventory.kpis.low_stock_count > 0 ? 'danger' : 'teal'}
              value={d.inventory.kpis.low_stock_count ?? 'N/A'}
              sub={`可用库存 ${d.inventory.kpis.available_qty.value ?? ''}`} />
            <Kpi label="采购准时率" icon={Truck} tone="violet"
              value={<RateValue value={d.purchase.kpis.on_time_rate.value} reason={d.purchase.kpis.on_time_rate.unavailable_reason} />}
              sub={`${d.purchase.kpis.po_lines} 采购行 · 未关闭逾期 ${d.purchase.kpis.open_overdue_lines}`} />
            <Kpi label="MRP 短缺物料" icon={Boxes} tone={d.mrp.summary.shortage_material_count > 0 ? 'danger' : 'teal'}
              value={d.mrp.summary.shortage_material_count ?? 'N/A'}
              sub={`未来 ${d.mrp.summary.horizon_weeks} 周 · 需加急 ${d.mrp.summary.expedite_row_count} 行`} />
            <Kpi label="异常预警" icon={AlertTriangle} tone={d.alerts.total > 0 ? 'amber' : 'teal'}
              value={d.alerts.total}
              sub={`库存低位 ${d.alerts.by_type.low_stock || 0} · 采购延迟 ${d.alerts.by_type.purchase_delay || 0} · 订单逾期 ${d.alerts.by_type.order_overdue || 0}`} />
            <Kpi label="库存可用数量" icon={Activity} tone="default"
              value={<AggValue agg={d.inventory.kpis.available_qty} />}
              sub={d.inventory.kpis.avg_coverage_days !== null ? `平均覆盖 ${d.inventory.kpis.avg_coverage_days} 天` : '平均覆盖天数 N/A'} />
          </div>

          <div className="grid-2-1">
            <Card title="订单履约趋势" subtitle="按统计周期内订单日期分桶（日/周/月）"
              actions={<Button size="sm" variant="ghost" icon={ArrowUpRight} onClick={() => navigate('orders')}>查看明细</Button>}>
              <TrendChart height={260} data={d.orders.trend}
                series={[
                  { key: 'order_qty', name: '订购数量', color: '#0f766e', type: 'bar' },
                  { key: 'delivered_qty', name: '交付数量', color: '#d97706', type: 'bar' },
                  { key: 'fulfillment_rate', name: '履约率', color: '#0e7490', type: 'line', kind: 'pct', axis: 'right' },
                ]} dualAxis />
              <Warnings items={d.orders.warnings} />
            </Card>
            <Card title="预警构成" subtitle="按预警类型统计当前命中项">
              <StatusDonut totalLabel="条预警" data={Object.entries(d.alerts.by_type).map(([k, v]) => ({ label: ALERT_TYPE_LABELS[k] || k, value: v, color: ALERT_COLORS[k] || '#888' }))} />
              <div className="alert-mini-list">
                {d.alerts.items.slice(0, 4).map((a) => (
                  <div className="alert-mini" key={a.id}>
                    <Badge tone={alertTone(a.alert_type)}>{ALERT_TYPE_LABELS[a.alert_type] || a.alert_type}</Badge>
                    <span>{a.title}</span>
                  </div>
                ))}
              </div>
              <Button size="sm" variant="ghost" onClick={() => navigate('alerts')}>查看全部预警 →</Button>
            </Card>
          </div>

          <div className="grid-2">
            <Card title="生产达成趋势" subtitle="仅统计 confirmed / approved 计划"
              actions={<Button size="sm" variant="ghost" icon={ArrowUpRight} onClick={() => navigate('production')}>查看明细</Button>}>
              <TrendChart height={230} data={d.production.trend}
                series={[
                  { key: 'planned_qty', name: '计划数量', color: '#94a3b8', type: 'bar' },
                  { key: 'actual_qty', name: '实际合格产量', color: '#0f766e', type: 'bar' },
                  { key: 'achievement_rate', name: '达成率', color: '#d97706', type: 'line', kind: 'pct', axis: 'right' },
                ]} dualAxis />
              <Warnings items={d.production.warnings} />
            </Card>
            <Card title="库存单位分组" subtitle="不同计量单位不可换算时按单位分组展示，不直接汇总">
              <GroupBars groups={d.inventory.kpis.available_qty.groups || []} />
              <div className="mini-metrics">
                <div><span>在库</span><AggValue agg={d.inventory.kpis.on_hand_qty} /></div>
                <div><span>预留</span><AggValue agg={d.inventory.kpis.reserved_qty} /></div>
                <div><span>冻结</span><AggValue agg={d.inventory.kpis.frozen_qty} /></div>
              </div>
              <div className="low-stock-mini">
                {d.inventory.low_stock.slice(0, 3).map((x, i) => (
                  <div key={i} className="low-stock-line">
                    <Badge tone="danger">{x.factory_code}/{x.warehouse_code}</Badge>
                    <span>{x.item_code} {x.item_name}</span>
                    <b>缺口 {fmtNum(x.gap)} {x.unit}</b>
                  </div>
                ))}
              </div>
            </Card>
          </div>

          <Card title="MRP 近期短缺" subtitle={`窗口 ${d.mrp.summary.window_start} ~ ${d.mrp.summary.window_end}（${d.mrp.summary.horizon_weeks} 周）· 仅展示前 10 条`}
            actions={<Button size="sm" variant="ghost" icon={ArrowUpRight} onClick={() => navigate('inventory')}>进入 MRP 工作台</Button>}>
            <DataTable
              empty="当前窗口无 MRP 短缺"
              columns={[
                { key: 'factory', title: '工厂', render: (r) => <b>{r.factory_code}</b> },
                { key: 'material', title: '物料', render: (r) => <span>{r.material_code} · {r.material_name}</span> },
                { key: 'week', title: '短缺周', render: (r) => <span className="mono">{r.week_start} ~ {r.week_end}</span> },
                { key: 'gross', title: '毛需求', align: 'right', render: (r) => `${fmtNum(r.gross_demand)} ${r.unit}` },
                { key: 'opening', title: '期初库存', align: 'right', render: (r) => `${fmtNum(r.opening_inventory)} ${r.unit}` },
                { key: 'net', title: '净需求', align: 'right', render: (r) => <b className="text-danger">{fmtNum(r.net_demand)} {r.unit}</b> },
                { key: 'order', title: '建议下单日', render: (r) => r.suggested_order_date ? <span className="mono">{r.suggested_order_date}</span> : 'N/A' },
                { key: 'status', title: '状态', render: (r) => <Badge tone={r.suggested_order_status === 'expedite' ? 'danger' : 'amber'}>{r.suggested_order_status === 'expedite' ? '需加急' : '正常建议'}</Badge> },
              ]}
              rows={d.mrp.shortages}
            />
          </Card>

          <div className="grid-2">
            <Card title="采购到货趋势" subtitle="按采购下单日期分桶，仅统计有效采购行">
              <TrendChart height={230} data={d.purchase.trend}
                series={[
                  { key: 'ordered_qty', name: '订购数量', color: '#7c3aed', type: 'bar' },
                  { key: 'received_qty', name: '合格收货数量', color: '#0f766e', type: 'bar' },
                ]} />
              <Warnings items={d.purchase.warnings} />
            </Card>
            <Card title="供应商表现速览" subtitle="准时率仅统计已完成且可判断行"
              actions={<Button size="sm" variant="ghost" onClick={() => navigate('purchase')}>全部供应商 →</Button>}>
              <DataTable dense
                columns={[
                  { key: 'supplier', title: '供应商', render: (r) => <span><b>{r.supplier_code}</b> {r.supplier_name}</span> },
                  { key: 'lines', title: '采购行', align: 'right', render: (r) => r.po_lines },
                  { key: 'ontime', title: '准时率', align: 'right', render: (r) => <RateValue value={r.on_time_rate} reason={r.on_time_rate_reason} /> },
                  { key: 'overdue', title: '逾期未交', align: 'right', render: (r) => r.open_overdue_lines > 0 ? <Badge tone="danger">{r.open_overdue_lines}</Badge> : '0' },
                ]}
                rows={d.purchase.suppliers.slice(0, 5)}
              />
            </Card>
          </div>
        </>
      )}
    </div>
  )
}

