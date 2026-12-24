import React from 'react'
import {
  ResponsiveContainer, BarChart, Bar, LineChart, Line, XAxis, YAxis, CartesianGrid,
  Tooltip, Legend, ComposedChart, AreaChart, Area,
} from 'recharts'
import { fmtNum, fmtPct } from '../format'

const tooltipStyle = {
  background: '#fffdf8', border: '1px solid #d8d0c0', borderRadius: 10,
  boxShadow: '0 10px 30px rgba(15, 23, 42, .12)', fontSize: 12, padding: '8px 10px',
}

function fmtCell(v, kind) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return 'N/A'
  if (kind === 'pct') return fmtPct(v)
  return fmtNum(v)
}

export function TrendChart({ data, xKey = 'bucket', series, height = 240, leftAxisPct = false, dualAxis = false }) {
  if (!data || !data.length) return <div className="chart-empty">暂无趋势数据</div>
  const hasAny = series.some((s) => data.some((d) => d[s.key] !== null && d[s.key] !== undefined))
  if (!hasAny) return <div className="chart-empty">当前筛选条件下趋势指标不可用（多单位无法汇总或数据缺失）</div>
  const chartData = data.map((d) => {
    const o = { ...d }
    series.forEach((s) => { if (o[s.key] === null || o[s.key] === undefined) o[s.key] = null })
    return o
  })
  return (
    <div style={{ width: '100%', height }}>
      <ResponsiveContainer>
        <ComposedChart data={chartData} margin={{ top: 8, right: 14, bottom: 0, left: -8 }}>
          <defs>
            {series.map((s, i) => (
              <linearGradient key={i} id={`grad-${i}-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={s.color} stopOpacity={0.55} />
                <stop offset="100%" stopColor={s.color} stopOpacity={0.05} />
              </linearGradient>
            ))}
          </defs>
          <CartesianGrid strokeDasharray="3 4" vertical={false} stroke="#e4ddcf" />
          <XAxis dataKey={xKey} tick={{ fontSize: 11, fill: '#6b6255' }} tickLine={false} axisLine={{ stroke: '#d8d0c0' }} minTickGap={12} />
          <YAxis yAxisId="left" tick={{ fontSize: 11, fill: '#6b6255' }} tickLine={false} axisLine={false} tickFormatter={(v) => (v >= 1000 ? `${(v / 1000).toFixed(0)}k` : v)} />
          {(dualAxis || leftAxisPct) && (
            <YAxis yAxisId="right" orientation="right" tick={{ fontSize: 11, fill: '#6b6255' }} tickLine={false} axisLine={false} tickFormatter={(v) => `${Math.round(v * 100)}%`} domain={[0, 1]} />
          )}
          <Tooltip contentStyle={tooltipStyle} formatter={(v, name) => [fmtCell(v, series.find((s) => s.name === name)?.kind), name]} />
          <Legend wrapperStyle={{ fontSize: 12 }} iconType="circle" iconSize={8} />
          {series.map((s, i) => {
            const yId = s.axis === 'right' ? 'right' : 'left'
            if (s.type === 'line') {
              return (
                <Line key={s.key} yAxisId={yId} type="monotone" dataKey={s.key} name={s.name} stroke={s.color} strokeWidth={2.4}
                  dot={{ r: 3, strokeWidth: 0, fill: s.color }} activeDot={{ r: 5 }} connectNulls={false} />
              )
            }
            if (s.type === 'area') {
              return (
                <Area key={s.key} yAxisId={yId} type="monotone" dataKey={s.key} name={s.name} stroke={s.color} strokeWidth={2}
                  fill={`url(#grad-${i}-${s.key})`} connectNulls={false} />
              )
            }
            return (
              <Bar key={s.key} yAxisId={yId} dataKey={s.key} name={s.name} fill={s.color} radius={[4, 4, 0, 0]} maxBarSize={26}
                fillOpacity={0.88} />
            )
          })}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  )
}

export function GroupBars({ groups, unitLabel = '' }) {
  if (!groups || !groups.length) return <div className="chart-empty">暂无数据</div>
  const max = Math.max(...groups.map((g) => Number(g.value) || 0), 1)
  const colors = ['#0f766e', '#d97706', '#7c3aed', '#0e7490', '#b45309']
  return (
    <div className="group-bars">
      {groups.map((g, i) => (
        <div className="group-bar-row" key={g.unit || i}>
          <span className="group-bar-label">{g.unit || '未标单位'}</span>
          <div className="group-bar-track">
            <div className="group-bar-fill" style={{ width: `${Math.max(4, (Number(g.value) / max) * 100)}%`, background: colors[i % colors.length] }} />
          </div>
          <span className="group-bar-val">{fmtNum(g.value)} {g.unit || ''}</span>
        </div>
      ))}
    </div>
  )
}

export function MiniSpark({ values, color = '#0f766e' }) {
  const clean = (values || []).map((v) => (v === null || v === undefined ? 0 : Number(v)))
  if (!clean.length) return null
  const max = Math.max(...clean, 1)
  const pts = clean.map((v, i) => `${(i / Math.max(1, clean.length - 1)) * 100},${30 - (v / max) * 26}`).join(' ')
  return (
    <svg viewBox="0 0 100 32" preserveAspectRatio="none" className="spark">
      <polyline points={pts} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

export function StatusDonut({ data, totalLabel = '总计' }) {
  const total = data.reduce((s, d) => s + d.value, 0)
  if (!total) return <div className="chart-empty">暂无数据</div>
  let acc = 0
  const r = 44
  const c = 2 * Math.PI * r
  return (
    <div className="donut-wrap">
      <svg viewBox="0 0 120 120" className="donut">
        <circle cx="60" cy="60" r={r} fill="none" stroke="#eee8db" strokeWidth="16" />
        {data.map((d) => {
          const frac = d.value / total
          const dash = frac * c
          const el = (
            <circle key={d.label} cx="60" cy="60" r={r} fill="none" stroke={d.color} strokeWidth="16"
              strokeDasharray={`${dash} ${c - dash}`} strokeDashoffset={-acc} transform="rotate(-90 60 60)" />
          )
          acc += dash
          return el
        })}
        <text x="60" y="56" textAnchor="middle" className="donut-total">{total}</text>
        <text x="60" y="72" textAnchor="middle" className="donut-sub">{totalLabel}</text>
      </svg>
      <div className="donut-legend">
        {data.map((d) => (
          <div key={d.label} className="donut-legend-item">
            <i style={{ background: d.color }} />
            <span>{d.label}</span>
            <b>{d.value}</b>
            <small>{total ? `${((d.value / total) * 100).toFixed(0)}%` : ''}</small>
          </div>
        ))}
      </div>
    </div>
  )
}
