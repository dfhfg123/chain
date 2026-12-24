import React from 'react'
import { RotateCcw, SlidersHorizontal } from 'lucide-react'
import { Button, cx } from './Ui'
import Select from './Select'

export const EMPTY_FILTERS = {
  date_from: '', date_to: '', as_of: '', factory: '', warehouse: '', product: '',
  material: '', customer: '', supplier: '', horizon_weeks: '',
}

export default function FilterBar({ options, filters, onChange, onReset, showDate = true, showAsOf = true, showHorizon = false, compact = false }) {
  const o = options || {}
  const set = (k, v) => onChange({ ...filters, [k]: v })
  const activeCount = Object.entries(filters).filter(([k, v]) => v && !['horizon_weeks'].includes(k)).length
  return (
    <div className={cx('filter-bar', compact && 'compact')}>
      <div className="filter-head">
        <span className="filter-title"><SlidersHorizontal size={15} /> 筛选条件 {activeCount > 0 && <em>{activeCount} 项生效</em>}</span>
        <Button size="sm" variant="ghost" icon={RotateCcw} onClick={onReset}>重置</Button>
      </div>
      <div className="filter-grid">
        {showDate && (
          <>
            <label className="filter-field">
              <span>开始日期</span>
              <input type="date" value={filters.date_from || ''} onChange={(e) => set('date_from', e.target.value)} />
            </label>
            <label className="filter-field">
              <span>结束日期</span>
              <input type="date" value={filters.date_to || ''} onChange={(e) => set('date_to', e.target.value)} />
            </label>
          </>
        )}
        {showAsOf && (
          <label className="filter-field">
            <span>数据截至日 as_of</span>
            <input type="date" value={filters.as_of || ''} onChange={(e) => set('as_of', e.target.value)} title="留空默认取今天" />
          </label>
        )}
        {showHorizon && (
          <label className="filter-field">
            <span>MRP 计划周数</span>
            <Select
              value={filters.horizon_weeks || ''}
              onChange={(v) => set('horizon_weeks', v)}
              options={[{ value: '', label: '默认 8 周' }, ...[4, 6, 8, 12, 16, 26].map((n) => ({ value: String(n), label: `${n} 周` }))]}
              ariaLabel="MRP 计划周数"
            />
          </label>
        )}
        <label className="filter-field">
          <span>工厂</span>
          <Select
            value={filters.factory || ''}
            onChange={(v) => set('factory', v)}
            options={[{ value: '', label: '全部工厂' }, ...(o.factories || []).map((x) => ({ value: x.code, label: `${x.code} · ${x.name}` }))]}
            ariaLabel="工厂"
          />
        </label>
        <label className="filter-field">
          <span>仓库</span>
          <Select
            value={filters.warehouse || ''}
            onChange={(v) => set('warehouse', v)}
            options={[{ value: '', label: '全部仓库' }, ...(o.warehouses || []).map((x) => ({ value: x.code, label: `${x.code} · ${x.name}${x.shareable ? '' : '（非共享）'}` }))]}
            ariaLabel="仓库"
          />
        </label>
        <label className="filter-field">
          <span>产品</span>
          <Select
            value={filters.product || ''}
            onChange={(v) => set('product', v)}
            options={[{ value: '', label: '全部产品' }, ...(o.products || []).map((x) => ({ value: x.code, label: `${x.code} · ${x.name}` }))]}
            ariaLabel="产品"
          />
        </label>
        <label className="filter-field">
          <span>物料</span>
          <Select
            value={filters.material || ''}
            onChange={(v) => set('material', v)}
            options={[{ value: '', label: '全部物料' }, ...(o.materials || []).map((x) => ({ value: x.code, label: `${x.code} · ${x.name}` }))]}
            ariaLabel="物料"
          />
        </label>
        <label className="filter-field">
          <span>客户</span>
          <Select
            value={filters.customer || ''}
            onChange={(v) => set('customer', v)}
            options={[{ value: '', label: '全部客户' }, ...(o.customers || []).map((x) => ({ value: x.code, label: `${x.code} · ${x.name}` }))]}
            ariaLabel="客户"
          />
        </label>
        <label className="filter-field">
          <span>供应商</span>
          <Select
            value={filters.supplier || ''}
            onChange={(v) => set('supplier', v)}
            options={[{ value: '', label: '全部供应商' }, ...(o.suppliers || []).map((x) => ({ value: x.code, label: `${x.code} · ${x.name}` }))]}
            ariaLabel="供应商"
          />
        </label>
      </div>
    </div>
  )
}
