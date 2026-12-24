import React, { useMemo, useState } from 'react'
import {
  AlertOctagon, Boxes, CalendarClock, CheckCircle2, ChevronRight, CircleDollarSign, Clock4,
  Database, History, PlayCircle, RefreshCw, Search, ShieldAlert, Timer, Warehouse, XCircle,
} from 'lucide-react'
import { api, pollTask } from '../api'
import { fmtNum } from '../format'
import { useLoad } from '../hooks'
import FilterBar from '../components/FilterBar'
import { GroupBars } from '../components/Charts'
import {
  AggValue, Badge, Button, Card, DataTable, Empty, ErrorBox, Kpi, Modal, Notice, RateValue,
  SectionTitle, Segmented, Spinner, Warnings, cx,
} from '../components/Ui'

const FLAG_LABEL = {
  SHORTAGE: '短缺', EXPEDITE: '需加急', SAFETY_STOCK_MISSING: '缺安全库存', LEAD_TIME_MISSING: '缺提前期',
  NO_INVENTORY_SNAPSHOT: '无库存快照', SAFETY_STOCK_TARGET_USED: '安全库存已用',
}
const ISSUE_LABEL = {
  BOM_MISSING: 'BOM 缺失', BOM_EXPIRED: 'BOM 过期', UNIT_INCOMPATIBLE: '单位无法换算',
  MISSING_DATE: '日期缺失', INVALID_PLAN_QTY: '计划数量异常',
}

export default function InventoryMrp({ options, filters, setFilters, refreshTick, notify }) {
  const [tab, setTab] = useState('mrp')
  const inv = useLoad(() => api('/inventory/analysis', { params: filters }), [JSON.stringify(filters), refreshTick], { enabled: tab === 'inventory' })
  const latest = useLoad(() => api('/mrp/latest'), [refreshTick])
  const runs = useLoad(() => api('/mrp/runs', { params: { limit: 10 } }), [refreshTick])
  const [busy, setBusy] = useState(false)
  const [viewed, setViewed] = useState(null)
  const [traceRow, setTraceRow] = useState(null)
  const [onlyShortage, setOnlyShortage] = useState(true)
  const [search, setSearch] = useState('')

  const activeRun = viewed || latest.data?.run || null
  const result = activeRun?.result || null
  const summary = activeRun?.summary || null

  async function runMrp() {
    setBusy(true)
    try {
      const res = await api('/mrp/run', {
        method: 'POST',
        body: {
          as_of: filters.as_of || undefined,
          horizon_weeks: Number(filters.horizon_weeks || 8),
          factory: filters.factory || undefined,
          material: filters.material || undefined,
        },
      })
      const t = await new Promise((resolve) => pollTask(res.task.id, resolve))
      if (t.status !== 'success') throw new Error(t.error || 'MRP 计算失败')
      notify('MRP 滚动计划计算完成')
      setViewed(null)
      await Promise.all([latest.reload(true), runs.reload(true)])
    } catch (e) { notify(e.message, 'error') } finally { setBusy(false) }
  }

  async function openRun(id) {
    try {
      const r = await api(`/mrp/runs/${id}`)
      if (r.status !== 'success') { notify('该 MRP 运行尚未成功完成', 'error'); return }
      setViewed(r)
    } catch (e) { notify(e.message, 'error') }
  }

  const filteredRows = useMemo(() => {
    if (!result?.rows) return []
    return result.rows.filter((r) => {
      if (onlyShortage && !(r.net_demand > 0)) return false
      if (search) {
        const q = search.toLowerCase()
        if (!`${r.material_code} ${r.material_name} ${r.factory_code} ${r.factory_name || ''}`.toLowerCase().includes(q)) return false
      }
      return true
    })
  }, [result, onlyShortage, search])

  const invD = inv.data
  const ik = invD?.kpis

  return (
    <div className="page">
      <SectionTitle eyebrow="INVENTORY & MATERIAL PLANNING" title="库存与 MRP 计划"
        desc="库存按 as_of 最新快照计算可用量（在库-预留-冻结）；MRP 基于单层 BOM 展开、共享仓库可用库存与在途采购，滚动测算未来若干周净需求与建议补货。"
        actions={<Button icon={RefreshCw} onClick={() => { latest.reload(true); runs.reload(true); inv.reload(true) }}>刷新</Button>} />
      <div className="page-tabs">
        <Segmented value={tab} onChange={setTab} options={[
          { value: 'inventory', label: '库存健康' },
          { value: 'mrp', label: 'MRP 计划工作台' },
        ]} />
      </div>
      <FilterBar options={options} filters={filters} onChange={(f) => { setFilters(f); setViewed(null) }} onReset={() => { setFilters({}); setViewed(null) }} showHorizon />

      {tab === 'inventory' && (
        <>
          <ErrorBox error={inv.error} onRetry={() => inv.reload()} />
          {inv.loading && !invD ? <Spinner label="正在计算库存指标…" /> : null}
          {invD && (
            <>
              <div className="kpi-grid kpi-grid-4">
                <Kpi label="可用库存" icon={Warehouse} tone="teal" value={<AggValue agg={ik.available_qty} />}
                  sub={`快照日期 ${ik.snapshot_date || 'N/A'} · 在库 ${ik.on_hand_qty.value ?? '按单位分组'}`} />
                <Kpi label="低库存物料" icon={AlertOctagon} tone={ik.low_stock_count > 0 ? 'danger' : 'teal'}
                  value={ik.low_stock_count} sub={`未评估 ${ik.not_evaluated_low_stock} 项 · 低于安全库存`} />
                <Kpi label="平均覆盖天数" icon={Timer} tone="amber"
                  value={ik.avg_coverage_days !== null ? `${ik.avg_coverage_days} 天` : 'N/A'}
                  sub={ik.avg_coverage_days_reason || `窗口内日均耗用 · ${ik.days_in_window} 天`} />
                <Kpi label="统计期库存周转" icon={CircleDollarSign} value={<RateValue value={ik.turnover.value} reason={ik.turnover.unavailable_reason} />}
                  sub={ik.turnover.groups?.length > 1 ? '多单位分组，不直接汇总' : '耗用量 / 平均库存'} />
              </div>
              <Warnings items={invD.warnings} />
              <div className="grid-2">
                <Card title="可用库存单位分组" subtitle="不同计量单位不可换算时按单位分组展示">
                  <GroupBars groups={ik.available_qty.groups || []} />
                  <div className="mini-metrics">
                    <div><span>在库</span><AggValue agg={ik.on_hand_qty} /></div>
                    <div><span>预留</span><AggValue agg={ik.reserved_qty} /></div>
                    <div><span>冻结</span><AggValue agg={ik.frozen_qty} /></div>
                  </div>
                  {ik.turnover.groups?.length > 1 && (
                    <div className="mini-metrics">
                      {ik.turnover.groups.map((g) => <div key={g.unit}><span>周转 · {g.unit}</span><b>{g.value}</b></div>)}
                    </div>
                  )}
                </Card>
                <Card title="低库存明细" subtitle="可用库存低于安全库存；非共享仓库同样参与库存健康评估">
                  <DataTable dense maxHeight={300} empty="没有低于安全库存的物料"
                    columns={[
                      { key: 'loc', title: '工厂/仓库', render: (r) => <span><b>{r.factory_code}</b><small className="cell-sub">{r.warehouse_code}{r.shareable ? '' : ' · 非共享'}</small></span> },
                      { key: 'item', title: '物料', render: (r) => <span><b>{r.item_code}</b> <small className="cell-sub">{r.item_name}</small></span> },
                      { key: 'avail', title: '可用', align: 'right', render: (r) => `${fmtNum(r.available_qty)} ${r.unit}` },
                      { key: 'ss', title: '安全库存', align: 'right', render: (r) => fmtNum(r.safety_stock) },
                      { key: 'gap', title: '缺口', align: 'right', render: (r) => <b className="text-danger">{fmtNum(r.gap)}</b> },
                    ]} rows={invD.low_stock} />
                </Card>
              </div>
              <Card title="库存明细" subtitle={`共 ${invD.items.length} 个工厂-物料/产品组合`}>
                <DataTable columns={[
                  { key: 'factory', title: '工厂 / 类型', render: (r) => <span><b>{r.factory_code}</b><small className="cell-sub">{r.item_type === 'material' ? '物料' : '产品'}</small></span> },
                  { key: 'item', title: '编码 / 名称', render: (r) => <span><b>{r.item_code}</b><small className="cell-sub">{r.item_name}</small></span> },
                  { key: 'unit', title: '单位' },
                  { key: 'on_hand', title: '在库', align: 'right', render: (r) => fmtNum(r.on_hand_qty) },
                  { key: 'reserved', title: '预留', align: 'right', render: (r) => fmtNum(r.reserved_qty) },
                  { key: 'frozen', title: '冻结', align: 'right', render: (r) => fmtNum(r.frozen_qty) },
                  { key: 'available', title: '可用', align: 'right', render: (r) => <b>{fmtNum(r.available_qty)}</b> },
                  { key: 'safety', title: '安全库存', align: 'right', render: (r) => r.safety_stock === null || r.safety_stock === undefined ? <span className="agg-na">N/A</span> : fmtNum(r.safety_stock) },
                  { key: 'below', title: '低库存', render: (r) => r.below_safety === null || r.below_safety === undefined ? <span className="muted">不适用</span> : r.below_safety ? <Badge tone="danger">低于安全库存</Badge> : <Badge tone="teal">正常</Badge> },
                  { key: 'coverage', title: '覆盖天数', align: 'right', render: (r) => r.coverage_days !== null ? `${r.coverage_days} 天` : <span className="agg-na" title={r.coverage_reason}>N/A</span> },
                  { key: 'turnover', title: '周转率', align: 'right', render: (r) => r.turnover !== null ? r.turnover : <span className="agg-na" title={r.turnover_reason}>N/A</span> },
                  { key: 'warehouses', title: '仓库', render: (r) => (r.warehouses || []).join('、') || '—' },
                ]} rows={invD.items} rowKey={(r) => `${r.factory_code}-${r.item_type}-${r.item_code}`} />
              </Card>
            </>
          )}
        </>
      )}

      {tab === 'mrp' && (
        <>
          <div className="mrp-toolbar card">
            <div className="mrp-toolbar-info">
              <div className="mrp-toolbar-icon"><Boxes size={20} /></div>
              <div>
                <b>滚动 MRP 测算</b>
                <p>按 as_of 所在周起滚动 {filters.horizon_weeks || 8} 周；单层 BOM、含损耗率、安全库存、共享仓可用库存与在途扣减；建议补货仅作计划参考，不自动创建采购订单。</p>
              </div>
            </div>
            <Button variant="primary" icon={PlayCircle} onClick={runMrp} disabled={busy}>{busy ? '正在计算 MRP…' : '运行 MRP'}</Button>
          </div>
          <ErrorBox error={latest.error} onRetry={() => latest.reload()} />
          {latest.loading && !latest.data ? <Spinner label="加载 MRP 结果…" /> : null}
          {latest.data && latest.data.latest_run && latest.data.latest_run.status === 'failed' && (
            <Notice tone="danger" icon={XCircle}>最近一次 MRP 运行失败（#{latest.data.latest_run.id}）：{latest.data.latest_run.error || '未知错误'}</Notice>
          )}
          {latest.data && latest.data.latest_run && ['pending', 'running'].includes(latest.data.latest_run.status) && (
            <Notice tone="info" icon={Clock4}>MRP 后台计算中（#{latest.data.latest_run.id}），稍后刷新查看结果。</Notice>
          )}
          {latest.data && !activeRun && (
            <Card>
              <Empty title="还没有成功的 MRP 运行记录" desc="点击上方「运行 MRP」，按当前筛选条件生成滚动物料需求计划。" />
              <div className="center-actions"><Button variant="primary" icon={PlayCircle} onClick={runMrp} disabled={busy}>运行 MRP</Button></div>
            </Card>
          )}
          {activeRun && result && summary && (
            <>
              <div className="run-banner">
                <div>
                  <Badge tone="teal" dot>MRP 成功</Badge>
                  <span>运行 #{activeRun.id}</span>
                  <span>as_of <b className="mono">{activeRun.as_of}</b></span>
                  <span>窗口 <b className="mono">{result.window.start} ~ {result.window.end}</b>（{result.buckets.length} 周）</span>
                  {viewed && viewed.id !== latest.data?.run?.id && <Badge tone="amber">正在查看历史版本</Badge>}
                </div>
                <div className="run-banner-right">
                  {activeRun.created_at && <span>生成于 {activeRun.created_at}</span>}
                  {viewed && <Button size="sm" variant="ghost" onClick={() => setViewed(null)}>返回最新</Button>}
                </div>
              </div>
              <div className="kpi-grid kpi-grid-4">
                <Kpi label="短缺物料 / 行" icon={AlertOctagon} tone={summary.shortage_material_count > 0 ? 'danger' : 'teal'}
                  value={`${summary.shortage_material_count} 项 / ${summary.shortage_row_count} 行`}
                  sub={`首次短缺 ${summary.first_shortage_date || '无'} · 需加急 ${summary.expedite_row_count} 行`} />
                <Kpi label="短缺总量" icon={ShieldAlert} tone="danger" value={<AggValue agg={summary.total_shortage} />} sub="按单位分组，不强行汇总" />
                <Kpi label="建议补货总量" icon={CalendarClock} tone="amber" value={<AggValue agg={summary.total_planned_receipt} />} sub={`参数缺失 ${summary.missing_parameter_row_count} 行`} />
                <Kpi label="计划问题" icon={Database} tone={summary.bom_missing_count + summary.unit_incompatible_count > 0 ? 'amber' : 'teal'}
                  value={`BOM 缺失 ${summary.bom_missing_count} · 单位异常 ${summary.unit_incompatible_count}`}
                  sub={`覆盖 ${summary.material_factory_count} 个工厂-物料组合`} />
              </div>
              {result.issues?.length > 0 && (
                <Card title="数据与计划问题清单" subtitle="模型无法自动处理的问题会被跳过或降级测算，并在此明示">
                  <DataTable dense columns={[
                    { key: 'type', title: '类型', render: (r) => <Badge tone="amber">{ISSUE_LABEL[r.type] || r.type}</Badge> },
                    { key: 'severity', title: '级别', render: (r) => r.severity === 'error' ? <Badge tone="danger">错误</Badge> : <Badge tone="amber">警告</Badge> },
                    { key: 'factory', title: '工厂', render: (r) => r.factory_code || '—' },
                    { key: 'product', title: '产品', render: (r) => r.product_code || '—' },
                    { key: 'material', title: '物料', render: (r) => r.material_code || '—' },
                    { key: 'plan', title: '计划号', render: (r) => r.plan_no || '—' },
                    { key: 'msg', title: '说明', render: (r) => r.message },
                  ]} rows={result.issues} />
                </Card>
              )}
              <div className="grid-1-2">
                <Card title="MRP 物料汇总" subtitle="按工厂 + 物料汇总短缺与建议补货">
                  <DataTable dense maxHeight={430} columns={[
                    { key: 'mat', title: '工厂 / 物料', render: (r) => <span><b>{r.factory_code} · {r.material_code}</b><small className="cell-sub">{r.material_name}（{r.unit}）</small></span> },
                    { key: 'short', title: '短缺合计', align: 'right', render: (r) => <span className="text-danger">{fmtNum(r.total_shortage)}</span> },
                    { key: 'receipt', title: '建议补货', align: 'right', render: (r) => fmtNum(r.total_planned_receipt) },
                    { key: 'first', title: '首次短缺', render: (r) => <span className="mono">{r.first_shortage_date || '—'}</span> },
                    { key: 'flags', title: '参数', render: (r) => (
                      <span className="flag-line">
                        {r.safety_stock_missing && <Badge tone="amber" title="缺少安全库存，按 0 测算">缺安全库存</Badge>}
                        {r.lead_time_missing && <Badge tone="violet" title="缺少采购提前期，不生成建议下单日期">缺提前期</Badge>}
                      </span>
                    ) },
                  ]} rows={summary.by_material || []} rowKey={(r) => `${r.factory_code}-${r.material_code}`} />
                </Card>
                <Card title="MRP 周度计划明细" subtitle={`共 ${result.rows.length} 行；点击任意行查看需求量来源与在途供应溯源`}
                  actions={(
                    <div className="table-tools">
                      <div className="search-box"><Search size={14} /><input placeholder="搜索工厂/物料…" value={search} onChange={(e) => setSearch(e.target.value)} /></div>
                      <label className="check-line"><input type="checkbox" checked={onlyShortage} onChange={(e) => setOnlyShortage(e.target.checked)} /> 仅看有短缺的行</label>
                    </div>
                  )}>
                  <DataTable dense maxHeight={520} onRowClick={setTraceRow} empty="当前条件下没有 MRP 明细行"
                    columns={[
                      { key: 'week', title: '周区间', render: (r) => <span className="mono">{r.week_start}<small className="cell-sub">~ {r.week_end}</small></span> },
                      { key: 'mat', title: '工厂 / 物料', render: (r) => <span><b>{r.factory_code} · {r.material_code}</b><small className="cell-sub">{r.material_name}</small></span> },
                      { key: 'gross', title: `毛需求`, align: 'right', render: (r) => `${fmtNum(r.gross_demand)} ${r.unit}` },
                      { key: 'opening', title: '期初库存', align: 'right', render: (r) => fmtNum(r.opening_inventory) },
                      { key: 'arrivals', title: '在途到货', align: 'right', render: (r) => fmtNum(r.arrivals) },
                      { key: 'ss', title: '安全库存', align: 'right', render: (r) => fmtNum(r.safety_stock) },
                      { key: 'net', title: '净需求', align: 'right', render: (r) => r.net_demand > 0 ? <b className="text-danger">{fmtNum(r.net_demand)}</b> : fmtNum(r.net_demand) },
                      { key: 'receipt', title: '建议补货', align: 'right', render: (r) => fmtNum(r.planned_receipt) },
                      { key: 'order', title: '建议下单日', render: (r) => r.suggested_order_date ? <span className="mono">{r.suggested_order_date}</span> : <span className="agg-na" title="缺少提前期或无需补货">N/A</span> },
                      { key: 'status', title: '标记', render: (r) => (
                        <span className="flag-line">
                          {(r.flags || []).map((f) => <Badge key={f} tone={f === 'SHORTAGE' ? 'danger' : f === 'EXPEDITE' ? 'amber' : 'violet'}>{FLAG_LABEL[f] || f}</Badge>)}
                        </span>
                      ) },
                      { key: 'go', title: '', render: () => <ChevronRight size={14} className="muted" /> },
                    ]} rows={filteredRows} rowKey={(r) => `${r.factory_code}-${r.material_code}-${r.bucket_index}`} />
                </Card>
              </div>
              <Card title={viewed ? '历史 MRP 运行记录' : '最近 MRP 运行记录'} subtitle="点击成功的运行可切换查看其计算结果"
                actions={<Button size="sm" variant="ghost" icon={History} onClick={() => runs.reload(true)}>刷新记录</Button>}>
                <DataTable dense empty="暂无运行记录" columns={[
                  { key: 'id', title: '运行', render: (r) => <b>#{r.id}</b> },
                  { key: 'as_of', title: 'as_of', render: (r) => <span className="mono">{r.as_of}</span> },
                  { key: 'horizon', title: '周数', align: 'right', render: (r) => `${r.horizon_weeks} 周` },
                  { key: 'filters', title: '筛选', render: (r) => [r.filters?.factory && `工厂 ${r.filters.factory}`, r.filters?.material && `物料 ${r.filters.material}`].filter(Boolean).join(' / ') || '全部' },
                  { key: 'status', title: '状态', render: (r) => <Badge tone={r.status === 'success' ? 'teal' : r.status === 'failed' ? 'danger' : 'amber'}>{r.status}</Badge> },
                  { key: 'short', title: '短缺物料', align: 'right', render: (r) => r.summary?.shortage_material_count ?? '—' },
                  { key: 'created', title: '创建时间', render: (r) => <span className="mono">{r.created_at}</span> },
                  { key: 'op', title: '', render: (r) => r.status === 'success' ? (
                    <Button size="sm" variant="ghost" onClick={(e) => { e.stopPropagation(); openRun(r.id) }}>{activeRun?.id === r.id ? '当前查看' : '查看'}</Button>
                  ) : '—' },
                ]} rows={runs.data?.runs || []} onRowClick={(r) => r.status === 'success' && openRun(r.id)} />
              </Card>
            </>
          )}
        </>
      )}

      <Modal open={!!traceRow} onClose={() => setTraceRow(null)} width={860}
        title={traceRow ? `MRP 溯源 · ${traceRow.factory_code} / ${traceRow.material_code}` : ''}
        subtitle={traceRow ? `${traceRow.week_start} ~ ${traceRow.week_end} · 点击行查看需求来源与在途供应` : ''}>
        {traceRow && (
          <div className="trace">
            <div className="trace-grid">
              <div><span>毛需求</span><b>{fmtNum(traceRow.gross_demand)} {traceRow.unit}</b></div>
              <div><span>期初库存</span><b>{fmtNum(traceRow.opening_inventory)}</b></div>
              <div><span>在途到货</span><b>{fmtNum(traceRow.arrivals)}</b></div>
              <div><span>安全库存目标</span><b>{fmtNum(traceRow.safety_stock_target_used)}</b></div>
              <div><span>净需求</span><b className="text-danger">{fmtNum(traceRow.net_demand)}</b></div>
              <div><span>建议补货</span><b>{fmtNum(traceRow.planned_receipt)}</b></div>
              <div><span>期末预计</span><b>{fmtNum(traceRow.ending_inventory)}</b></div>
              <div><span>建议下单日</span><b className="mono">{traceRow.suggested_order_date || 'N/A'}</b></div>
            </div>
            {(traceRow.flags || []).length > 0 && (
              <div className="flag-line" style={{ marginBottom: 12 }}>
                {traceRow.flags.map((f) => <Badge key={f} tone={f === 'SHORTAGE' ? 'danger' : f === 'EXPEDITE' ? 'amber' : 'violet'}>{FLAG_LABEL[f] || f}</Badge>)}
              </div>
            )}
            {traceRow.notes?.length > 0 && <Notice tone="info">{(Array.isArray(traceRow.notes) ? traceRow.notes.join('；') : traceRow.notes)}</Notice>}
            <h4 className="trace-title">需求来源（单层 BOM 展开）</h4>
            <DataTable dense empty="该周无生产计划需求" columns={[
              { key: 'plan_no', title: '生产计划', render: (r) => <span className="mono">{r.plan_no}</span> },
              { key: 'product', title: '产品', render: (r) => <span><b>{r.product_code}</b> {r.product_name || ''}</span> },
              { key: 'plan_date', title: '计划日期', render: (r) => <span className="mono">{r.plan_date}</span> },
              { key: 'planned_qty', title: '计划数量', align: 'right', render: (r) => fmtNum(r.planned_qty) },
              { key: 'bom', title: '单位用量 / 损耗', align: 'right', render: (r) => `${fmtNum(r.bom_qty_per_base ?? r.bom_qty_per)} ${r.bom_unit || traceRow.unit}${r.scrap_rate ? ` · 损耗 ${(r.scrap_rate * 100).toFixed(1)}%` : ''}` },
              { key: 'qty', title: '需求数量', align: 'right', render: (r) => <b>{fmtNum(r.contribution ?? r.required_qty ?? r.gross_qty ?? r.qty)} {traceRow.unit}</b> },
            ]} rows={traceRow.demand_sources || []} />
            <h4 className="trace-title">在途供应来源</h4>
            <DataTable dense empty="该周无在途到货" columns={[
              { key: 'po_no', title: '采购单', render: (r) => <span className="mono">{r.po_no}</span> },
              { key: 'supplier', title: '供应商', render: (r) => r.supplier_name || r.supplier_code || '—' },
              { key: 'promised', title: '承诺到货日', render: (r) => <span className="mono">{r.promised_date || '—'}</span> },
              { key: 'remaining', title: '剩余在途', align: 'right', render: (r) => `${fmtNum(r.remaining_qty ?? r.qty)} ${traceRow.unit}` },
            ]} rows={traceRow.supply_sources || []} />
          </div>
        )}
      </Modal>
    </div>
  )
}
