export function fmtNum(v, digits = 2) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return 'N/A'
  const n = Number(v)
  if (Number.isInteger(n)) return n.toLocaleString('zh-CN')
  return n.toLocaleString('zh-CN', { maximumFractionDigits: digits })
}

export function fmtPct(v, digits = 1) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return 'N/A'
  return `${(Number(v) * 100).toFixed(digits)}%`
}

export function fmtBytes(n) {
  if (n === null || n === undefined) return 'N/A'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let x = Number(n)
  let i = 0
  while (x >= 1024 && i < units.length - 1) { x /= 1024; i += 1 }
  return `${x.toFixed(i === 0 ? 0 : 1)} ${units[i]}`
}

export function fmtDate(s) {
  if (!s) return 'N/A'
  return String(s).slice(0, 10)
}

export function fmtDateTime(s) {
  if (!s) return 'N/A'
  return String(s).replace('T', ' ').slice(0, 19)
}

export function fmtAgg(agg) {
  if (!agg) return { kind: 'na', text: 'N/A', reason: '' }
  if (agg.value !== null && agg.value !== undefined) {
    return { kind: 'single', text: `${fmtNum(agg.value)} ${agg.unit || ''}`.trim(), reason: '' }
  }
  if (agg.groups && agg.groups.length) {
    return { kind: 'groups', text: agg.groups.map((g) => `${fmtNum(g.value)} ${g.unit || ''}`.trim()).join(' / '), groups: agg.groups, reason: agg.unavailable_reason || '' }
  }
  return { kind: 'na', text: 'N/A', reason: agg.unavailable_reason || (agg.missing_count ? `缺失 ${agg.missing_count} 条` : '') }
}

export function fmtValue(v) {
  if (v === null || v === undefined || v === '') return 'N/A'
  return String(v)
}
