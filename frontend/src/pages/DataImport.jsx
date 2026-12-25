import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  CheckCircle2, CloudUpload, Database, FileDown, FileSpreadsheet, Info, Play, RefreshCw,
  RotateCw, Table2, Trash2, XCircle,
} from 'lucide-react'
import { api, pollTask, uploadFile } from '../api'
import Select from '../components/Select'
import { fmtBytes, fmtDateTime } from '../format'
import { useLoad } from '../hooks'
import {
  Badge, Button, Card, DataTable, Empty, ErrorBox, Field, Notice, SectionTitle, Spinner, Warnings, cx,
} from '../components/Ui'

const STEPS = [
  { key: 1, label: '选择数据集与上传文件' },
  { key: 2, label: '选择工作表与预览' },
  { key: 3, label: '字段映射与校验' },
  { key: 4, label: '提交导入任务' },
]

// 数据集 → 工作簿中通常对应的表名关键字（用于切换数据集时自动选中工作表）
const SHEET_HINTS = {
  factories: ['工厂'], warehouses: ['仓库'], products: ['产品'], materials: ['物料'],
  suppliers: ['供应商'], customers: ['客户'], bom: ['BOM', 'bom'], sales_orders: ['销售订单'],
  production_plans: ['生产计划'], inventory: ['库存'], purchase_orders: ['采购订单'],
}

// 清除手动数据弹窗中展示的清单
const MANUAL_TABLES = [
  { key: 'sales_orders', label: '销售订单' },
  { key: 'production_plans', label: '生产计划' },
  { key: 'bom_lines', label: 'BOM' },
  { key: 'inventory_snapshots', label: '库存快照' },
  { key: 'purchase_orders', label: '采购订单' },
  { key: 'masters', label: '主数据合计' },
]

// 建议导入顺序：主数据先于业务数据
const DATASET_ORDER = [
  'factories', 'warehouses', 'products', 'materials', 'suppliers', 'customers',
  'bom', 'sales_orders', 'production_plans', 'inventory', 'purchase_orders',
]

function matchSheet(datasetKey, sheetNames, current) {
  const hints = SHEET_HINTS[datasetKey] || []
  const hit = (s) => hints.some((h) => String(s).includes(h))
  if (current && hit(current)) return current
  const found = (sheetNames || []).find(hit)
  return found || null
}

export default function DataImport({ datasets, refreshTick, notify, onDataChanged }) {
  const dsMeta = datasets || []
  const [datasetKey, setDatasetKey] = useState('sales_orders')
  const [file, setFile] = useState(null)
  const [uploaded, setUploaded] = useState(null)
  const [uploading, setUploading] = useState(false)
  const [sheets, setSheets] = useState([])
  const [sheet, setSheet] = useState('')
  const [preview, setPreview] = useState(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [mapping, setMapping] = useState({})
  const [validation, setValidation] = useState(null)
  const [validating, setValidating] = useState(false)
  const [committing, setCommitting] = useState(false)
  const [bulkRunning, setBulkRunning] = useState(false)
  const [bulkResults, setBulkResults] = useState([])
  const [lastBatch, setLastBatch] = useState(null)
  const [clearing, setClearing] = useState(false)
  const inputRef = useRef(null)
  const batchesRes = useLoad(() => api('/import/batches'), [refreshTick])
  const envRes = useLoad(() => api('/data-environment'), [refreshTick])
  const dataset = useMemo(() => dsMeta.find((d) => d.key === datasetKey), [dsMeta, datasetKey])

  useEffect(() => { setValidation(null) }, [mapping, datasetKey])

  async function handleUpload() {
    if (!file) { notifyErr('请先选择 CSV 或 XLSX 文件'); return }
    setUploading(true)
    setLastBatch(null)
    try {
      const up = await uploadFile(file)
      setUploaded(up)
      const sh = await api(`/import/files/${up.file_id}/sheets`)
      setSheets(sh.sheets || [])
      const first = up.ext === '.csv'
        ? 'CSV'
        : (matchSheet(datasetKey, sh.sheets || [], null) || (sh.sheets || [])[0] || '')
      setSheet(first)
      await loadPreview(up.file_id, first)
      toastNotify(`文件「${up.filename}」上传成功`)
      setFile(null)
      if (inputRef.current) inputRef.current.value = ''
    } catch (e) { notifyErr(e.message) } finally { setUploading(false) }
  }

  const notifyErr = (msg) => notify(msg, 'error')
  const toastNotify = (msg) => notify(msg, 'success')

  async function clearManualData() {
    const manualMode = (envRes.data?.modes || []).find((m) => m.key === 'manual')
    const total = manualMode?.total_records ?? 0
    const masters = manualMode?.counts?.masters ?? 0
    if (!window.confirm(`将永久删除所有手动上传的数据（业务事实 ${total} 行、主数据 ${masters} 行）、手动导入批次、手动环境的 MRP 结果 / 预警 / 报表，并切回「模拟数据」环境。内置模拟数据不受影响。\n\n确定要清除吗？此操作不可撤销。`)) return
    setClearing(true)
    try {
      const res = await api('/import/manual-data', { method: 'DELETE' })
      const d = res.deleted || {}
      setLastBatch(null); setBulkResults([]); setUploaded(null); setPreview(null); setSheets([]); setMapping({}); setValidation(null)
      toastNotify(`已清除手动上传数据：业务事实 ${d.total_facts ?? 0} 行、主数据 ${d.total_masters ?? 0} 行（已切回模拟数据环境）`)
      await batchesRes.reload(true)
      await envRes.reload(true)
      if (onDataChanged) onDataChanged()
    } catch (e) { notifyErr(e.message) } finally { setClearing(false) }
  }

  async function loadPreview(fileId, sheetName) {
    setPreviewLoading(true)
    setPreview(null)
    setMapping({})
    try {
      const p = await api(`/import/files/${fileId}/preview`, { params: { sheet_name: sheetName || undefined, sample_limit: 50 } })
      setPreview(p)
      const sug = await api('/import/suggest', { method: 'POST', body: { file_id: fileId, dataset_type: datasetKey, sheet_name: p.sheet_name } })
      setMapping(sug.suggested_mapping || {})
      setValidation(sug.validation || null)
    } catch (e) { notifyErr(e.message) } finally { setPreviewLoading(false) }
  }

  async function changeSheet(next) {
    setSheet(next)
    if (uploaded) await loadPreview(uploaded.file_id, next)
  }

  useEffect(() => {
    if (!uploaded || !preview) return
    // 切换数据集时，若当前工作表明显不属于该数据集，自动切到工作簿中对应的那张表
    const target = matchSheet(datasetKey, sheets, preview.sheet_name)
    if (target && target !== preview.sheet_name) { changeSheet(target); return }
    let cancelled = false
    ;(async () => {
      try {
        const sug = await api('/import/suggest', { method: 'POST', body: { file_id: uploaded.file_id, dataset_type: datasetKey, sheet_name: preview.sheet_name } })
        if (!cancelled) { setMapping(sug.suggested_mapping || {}); setValidation(sug.validation || null) }
      } catch (e) { /* keep existing mapping */ }
    })()
    return () => { cancelled = true }
  }, [datasetKey])

  async function validateNow() {
    if (!uploaded || !preview) return
    setValidating(true)
    try {
      const v = await api('/import/validate', { method: 'POST', body: { file_id: uploaded.file_id, dataset_type: datasetKey, sheet_name: preview.sheet_name, mapping } })
      setValidation(v)
      toastNotify(v.valid ? '字段映射校验通过' : '字段映射存在缺失或无效列，请调整')
    } catch (e) { notifyErr(e.message) } finally { setValidating(false) }
  }

  async function commit() {
    if (!uploaded || !preview) return
    setCommitting(true)
    try {
      const res = await api('/import/commit', {
        method: 'POST',
        body: { file_id: uploaded.file_id, dataset_type: datasetKey, sheet_name: preview.sheet_name, mapping, idempotency_key: crypto.randomUUID() },
      })
      const t = await new Promise((resolve) => pollTask(res.task.id, resolve))
      const batchId = res.batch?.id
      if (t.status !== 'success') throw new Error(t.error || '导入任务失败')
      const detail = batchId ? await api(`/import/batches/${batchId}`) : res.batch
      setLastBatch(detail)
      toastNotify(`导入完成：新增 ${detail?.inserted_rows ?? 0} 行，更新 ${detail?.updated_rows ?? 0} 行，跳过 ${detail?.skipped_rows ?? 0} 行`)
      await batchesRes.reload(true)
      if (onDataChanged) onDataChanged()
    } catch (e) { notifyErr(e.message) } finally { setCommitting(false) }
  }

  async function importAllSheets() {
    if (!uploaded || !sheets.length) return
    const targets = DATASET_ORDER
      .map((key) => ({ key, sheet: matchSheet(key, sheets, null), label: (dsMeta.find((d) => d.key === key) || {}).label || key }))
      .filter((t) => t.sheet)
    if (!targets.length) { notifyErr('没有识别到可导入的工作表'); return }
    if (!window.confirm(`将按「主数据 → 业务数据」顺序自动导入 ${targets.length} 张工作表（共 ${targets.length} 个数据集），是否继续？`)) return
    setBulkRunning(true)
    setBulkResults([])
    setLastBatch(null)
    let okCount = 0
    try {
      for (const t of targets) {
        setBulkResults((r) => [...r, { key: t.key, label: t.label, sheet: t.sheet, status: 'running' }])
        try {
          const sug = await api('/import/suggest', { method: 'POST', body: { file_id: uploaded.file_id, dataset_type: t.key, sheet_name: t.sheet } })
          const map = sug.suggested_mapping || {}
          if (!sug.validation?.valid) {
            setBulkResults((r) => r.map((x) => x.key === t.key ? { ...x, status: 'failed', message: `映射校验未通过：${(sug.validation?.missing || []).join('、') || '未知原因'}` } : x))
            continue
          }
          const res = await api('/import/commit', {
            method: 'POST',
            body: { file_id: uploaded.file_id, dataset_type: t.key, sheet_name: t.sheet, mapping: map, idempotency_key: crypto.randomUUID() },
          })
          const task = await new Promise((resolve) => pollTask(res.task.id, resolve))
          const batchId = res.batch?.id
          const detail = batchId ? await api(`/import/batches/${batchId}`) : res.batch
          if (task.status !== 'success') {
            setBulkResults((r) => r.map((x) => x.key === t.key ? { ...x, status: 'failed', message: task.error || '导入任务失败' } : x))
            continue
          }
          okCount += 1
          setBulkResults((r) => r.map((x) => x.key === t.key ? {
            ...x, status: 'done', batchId, inserted: detail?.inserted_rows ?? 0, updated: detail?.updated_rows ?? 0,
            skipped: detail?.skipped_rows ?? 0, warnings: detail?.warning_count ?? 0, errors: detail?.error_count ?? 0,
            firstError: (detail?.errors || [])[0] || '',
          } : x))
        } catch (e) {
          setBulkResults((r) => r.map((x) => x.key === t.key ? { ...x, status: 'failed', message: e.message } : x))
        }
      }
      await batchesRes.reload(true)
      if (onDataChanged) onDataChanged()
      toastNotify(`批量导入完成：成功 ${okCount} / ${targets.length} 张工作表`)
    } finally { setBulkRunning(false) }
  }

  function downloadTemplate() {
    if (!dataset) return
    const headers = dataset.fields.map((f) => f.label)
    const csv = '\ufeff' + headers.join(',') + '\n'
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${dataset.key}_template.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  const manualMode = (envRes.data?.modes || []).find((m) => m.key === 'manual') || {}
  const manualCounts = manualMode.counts || {}
  const manualTotal = manualMode.total_records ?? 0
  const manualMasters = manualCounts.masters ?? 0

  const step = lastBatch ? 4 : mapping && Object.keys(mapping).length ? 3 : preview ? 2 : uploaded ? 2 : 1
  const batches = batchesRes.data?.batches || []
  const columns = preview?.columns || []
  const sampleRows = preview?.sample_rows || []
  const mappedCount = dataset ? dataset.fields.filter((f) => mapping[f.key]).length : 0
  const expectedSheet = preview && dataset && sheets.length > 1 && mappedCount === 0
    ? matchSheet(datasetKey, sheets, null)
    : null

  return (
    <div className="page">
      <SectionTitle eyebrow="DATA INGESTION & ETL" title="数据导入"
        desc="支持 CSV / XLSX 上传，自动识别表头并建议字段映射；导入时完成日期/数值标准化、主数据校验、单位换算（写入标准数量与基本单位）、重复行跳过与错误行收集，全程记录批次。"
        actions={<Button icon={RefreshCw} onClick={() => batchesRes.reload(true)}>刷新批次</Button>} />
      <ErrorBox error={batchesRes.error} onRetry={() => batchesRes.reload()} />
      <div className="import-steps">
        {STEPS.map((s) => (
          <div key={s.key} className={cx('import-step', step >= s.key && 'done', step === s.key && 'current')}>
            <span className="step-no">{step > s.key ? '✓' : s.key}</span><b>{s.label}</b>
          </div>
        ))}
      </div>
      <Card title="手动上传数据管理" subtitle="清除通过 CSV / XLSX 手动导入的数据；内置模拟数据、邮箱配置与定时任务不受影响"
        actions={<Button variant="danger" icon={Trash2} onClick={clearManualData} disabled={clearing || (!manualTotal && !manualMasters)}>
          {clearing ? '清除中…' : '清除手动上传数据'}
        </Button>}>
        {manualTotal === 0 && manualMasters === 0
          ? <p className="hint-line">当前没有手动上传的数据。上传并成功导入业务数据后，数据环境会切换为「手动上传数据」，届时可在此一键清除。</p>
          : (
            <div className="batch-stats">
              {MANUAL_TABLES.map((t) => (
                <div key={t.key}><span>{t.label}</span><b>{manualCounts[t.key] ?? 0}</b></div>
              ))}
            </div>
          )}
        {manualTotal > 0 && <Notice tone="amber">清除后会删除以上手动数据、手动导入批次记录，以及手动环境的 MRP 结果、异常预警与报表文件，并自动切回「模拟数据」环境。此操作不可撤销；建议先确认模拟数据可用。</Notice>}
      </Card>
      <div className="grid-1-2">
        <Card title="1. 选择数据集并上传文件" subtitle="支持 .csv 与 .xlsx，单文件不超过 50 MB">
          <Field label="目标数据集" hint={dataset?.description}>
            <Select
              value={datasetKey}
              onChange={(v) => setDatasetKey(v)}
              options={dsMeta.map((d) => ({ value: d.key, label: d.label }))}
              ariaLabel="目标数据集"
            />
          </Field>
          <Notice tone="info">
            建议导入顺序：<b>工厂 → 仓库 → 产品 → 物料 → 供应商 → 客户 → BOM → 销售订单 → 生产计划 → 库存快照 → 采购订单</b>。
            主数据必须先于业务数据导入，否则会报「未知客户编码 / 未知产品编码」等错误。
          </Notice>
          {dataset && (
            <div className="dataset-schema">
              <div className="schema-head"><b>字段要求</b><Button size="sm" variant="ghost" icon={FileDown} onClick={downloadTemplate}>下载模板 CSV</Button></div>
              <div className="schema-fields">
                {dataset.fields.map((f) => (
                  <span key={f.key} className={cx('schema-chip', f.required && 'req')} title={f.help || f.label}>
                    {f.label}{f.required ? ' *' : ''}{f.type === 'date' ? ' · 日期' : f.type === 'number' ? ' · 数值' : f.type === 'bool' ? ' · 布尔' : ''}
                  </span>
                ))}
              </div>
              <p className="hint-line">业务唯一键：{dataset.key_fields.join(' + ')}；重复业务键会更新已有记录而非累加。</p>
            </div>
          )}
          <div className="drop-zone" onClick={() => inputRef.current?.click()} onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) setFile(f) }}>
            <CloudUpload size={26} />
            <b>{file ? file.name : '点击选择或拖拽 CSV / XLSX 文件到此处'}</b>
            <span>{file ? `${fmtBytes(file.size)} · 待上传` : '上传后自动解析工作表并预览前 50 行'}</span>
            <input ref={inputRef} type="file" accept=".csv,.xlsx" hidden onChange={(e) => setFile(e.target.files?.[0] || null)} />
          </div>
          <div className="form-actions">
            <Button variant="primary" icon={CloudUpload} onClick={handleUpload} disabled={!file || uploading}>{uploading ? '上传解析中…' : '上传并解析'}</Button>
            {uploaded && sheets.length > 1 && (
              <Button icon={Play} onClick={importAllSheets} disabled={bulkRunning}>{bulkRunning ? '正在批量导入…' : '一键按顺序导入全部工作表'}</Button>
            )}
            {uploaded && <Button icon={RefreshCw} onClick={() => { setUploaded(null); setPreview(null); setSheets([]); setMapping({}); setValidation(null); setLastBatch(null); setBulkResults([]) }}>重新上传</Button>}
          </div>
          {uploaded && (
            <div className="uploaded-info">
              <Badge tone="teal" dot>已上传</Badge>
              <b>{uploaded.filename}</b>
              <span>{fmtBytes(uploaded.size)} · {uploaded.ext} · {fmtDateTime(uploaded.uploaded_at)}</span>
            </div>
          )}
        </Card>
        <Card title="2. 工作表与数据预览" subtitle={preview ? `工作表 ${preview.sheet_name} · 共 ${preview.row_count} 行数据` : '上传文件后在此预览'}>
          {!uploaded && <Empty title="等待上传文件" desc="上传 CSV/XLSX 文件后，系统会自动解析表头并显示前 50 行样例数据。" />}
          {uploaded && sheets.length > 1 && (
            <div className="sheet-tabs">
              {sheets.map((s) => <button key={s} type="button" className={cx('sheet-tab', sheet === s && 'active')} onClick={() => changeSheet(s)}>{s}</button>)}
            </div>
          )}
          {previewLoading && <Spinner label="解析文件预览…" />}
          {preview && !previewLoading && (
            <>
              <Warnings items={preview.warnings} />
              <div className="table-scroll" style={{ maxHeight: 360 }}>
                <table className="data-table dense preview-table">
                  <thead><tr><th>#</th>{columns.map((c) => <th key={c.name}>{c.name}<small className="col-type">{c.guessed_type}</small></th>)}</tr></thead>
                  <tbody>
                    {sampleRows.map((row, i) => (
                      <tr key={i}><td className="muted">{i + 1}</td>{columns.map((c, j) => <td key={c.name}>{row[j] === null || row[j] === undefined || row[j] === '' ? <span className="muted">N/A</span> : String(row[j])}</td>)}</tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </Card>
      </div>

      {preview && dataset && (
        <Card title="3. 字段映射与校验" subtitle="系统已根据表头自动建议映射，可逐字段调整；带 * 为必填字段"
          actions={<Button icon={CheckCircle2} onClick={validateNow} disabled={validating}>{validating ? '校验中…' : '校验映射'}</Button>}>
          {preview && dataset && mappedCount === 0 && (
            <Notice tone="amber">
              当前工作表 <b>{preview.sheet_name}</b> 的列（{columns.map((c) => c.name).join('、') || '无'}）与数据集「{dataset.label}」的字段没有一个能对上，
              很可能是<b>工作表选错了</b>：下拉选项来自当前工作表的表头列。
              {expectedSheet ? <>请回到步骤 2 点击工作表 <b>{expectedSheet}</b>。</> : <>请到步骤 2 切换工作表，或检查上传的文件是否属于该数据集。</>}
            </Notice>
          )}
          {validation && (
            validation.valid
              ? <Notice tone="success" icon={CheckCircle2}>字段映射校验通过，可以提交导入任务。</Notice>
              : <Notice tone="danger" icon={XCircle}><b>字段映射未通过：</b>{validation.missing?.length ? ` 缺少必填字段（${validation.missing.join('、')}）` : ''}{validation.invalid_columns?.length ? ` 无效列（${validation.invalid_columns.join('、')}）` : ''}</Notice>
          )}
          <div className="mapping-grid">
            {dataset.fields.map((f) => (
              <div key={f.key} className={cx('mapping-row', f.required && !mapping[f.key] && 'missing')}>
                <div className="mapping-label">
                  <b>{f.label}{f.required ? <em>*</em> : null}</b>
                  <span>{f.type === 'date' ? '日期' : f.type === 'number' ? '数值' : f.type === 'bool' ? '布尔（是/否/1/0）' : '文本'} · {f.key}</span>
                  {f.help && <small>{f.help}</small>}
                </div>
                <Select
                  value={mapping[f.key] || ''}
                  onChange={(v) => setMapping((m) => ({ ...m, [f.key]: v || null }))}
                  options={[{ value: '', label: '— 不导入 / 未映射 —' }, ...columns.map((c) => ({ value: c.name, label: c.name }))]}
                  ariaLabel={`${f.label} 字段映射`}
                />
                <div className="mapping-sample">
                  样例：{mapping[f.key] ? (() => { const idx = columns.findIndex((c) => c.name === mapping[f.key]); const v = sampleRows[0]?.[idx]; return v === undefined || v === null || v === '' ? 'N/A' : String(v) })() : 'N/A'}
                </div>
              </div>
            ))}
          </div>
          <div className="form-actions">
            <Button variant="primary" icon={Play} onClick={commit} disabled={committing || !validation?.valid}>{committing ? '正在导入…' : '提交导入任务'}</Button>
            <span className="hint-line">提交后由后台任务执行标准化与入库；完成后自动刷新异常预警。</span>
          </div>
          {!validation?.valid && <Notice tone="amber">请先点击「校验映射」并修正必填字段映射后再提交。</Notice>}
        </Card>
      )}

      {bulkResults.length > 0 && (
        <Card title="批量导入结果（按主数据 → 业务数据顺序）" subtitle={bulkRunning ? '正在逐张工作表导入，请稍候…' : `共 ${bulkResults.length} 张工作表`}>
          <div className="table-scroll">
            <table className="data-table dense">
              <thead><tr><th>数据集</th><th>工作表</th><th>状态</th><th>新增 / 更新 / 跳过</th><th>警告 / 错误</th></tr></thead>
              <tbody>
                {bulkResults.map((r) => (
                  <tr key={r.key}>
                    <td><b>{r.label}</b></td>
                    <td>{r.sheet}</td>
                    <td>{r.status === 'running' ? <Badge tone="amber">导入中…</Badge> : r.status === 'done'
                      ? <Badge tone={r.errors ? 'amber' : 'teal'}>完成 #{r.batchId}</Badge>
                      : <Badge tone="danger">失败</Badge>}</td>
                    <td className="mono">{r.status === 'done' ? `${r.inserted} / ${r.updated} / ${r.skipped}` : '—'}</td>
                    <td>{r.status === 'done'
                      ? <span className="flag-line">{r.warnings ? <Badge tone="amber">警告 {r.warnings}</Badge> : null}{r.errors ? <Badge tone="danger">错误 {r.errors}</Badge> : null}{!r.warnings && !r.errors ? <span className="muted">无</span> : null}</span>
                      : <span className="muted small-text">{r.message || r.firstError || '—'}</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {lastBatch && (
        <Card title={`4. 导入结果 · 批次 #${lastBatch.id}`} subtitle={`${lastBatch.dataset_type} · ${lastBatch.filename} · ${lastBatch.status}`}>
          <div className="batch-stats">
            <div><span>总行数</span><b>{lastBatch.total_rows}</b></div>
            <div className="ok"><span>新增</span><b>{lastBatch.inserted_rows}</b></div>
            <div className="ok"><span>更新</span><b>{lastBatch.updated_rows}</b></div>
            <div><span>文件内重复/跳过</span><b>{lastBatch.duplicate_rows || 0} / {lastBatch.skipped_rows}</b></div>
            <div className={lastBatch.warning_count ? 'warn' : ''}><span>警告</span><b>{lastBatch.warning_count}</b></div>
            <div className={lastBatch.error_count ? 'bad' : ''}><span>错误行</span><b>{lastBatch.error_count}</b></div>
          </div>
          {lastBatch.warnings?.length > 0 && <Warnings items={lastBatch.warnings} />}
          {lastBatch.errors?.length > 0 && <Notice tone="danger"><b>错误行明细：</b><ul>{lastBatch.errors.map((e, i) => <li key={i}>{e}</li>)}</ul></Notice>}
          {lastBatch.errors?.some((e) => String(e).includes('请先导入')) && (
            <Notice tone="amber">
              上述错误是<b>主数据缺失</b>导致的：本数据集引用了尚未导入的工厂/仓库/产品/物料/供应商/客户编码。
              请先按「工厂 → 仓库 → 产品 → 物料 → 供应商 → 客户」顺序导入主数据，再重新提交本数据集即可（已导入的主数据不会重复）。
            </Notice>
          )}
          <div className="form-actions"><Button icon={Table2} onClick={() => { setLastBatch(null); setUploaded(null); setPreview(null); setSheets([]); setMapping({}); setValidation(null) }}>继续导入其他文件</Button></div>
        </Card>
      )}

      <Card title="导入批次历史" subtitle={`共 ${batches.length} 个批次；点击行查看批次详情`}>
        {batchesRes.loading && !batchesRes.data ? <Spinner /> : batches.length === 0 ? <Empty title="还没有导入批次" desc="上传并提交文件后，批次记录会显示在这里。" /> : (
          <DataTable columns={[
            { key: 'id', title: '#', render: (b) => <b>#{b.id}</b>, width: 54 },
            { key: 'dataset', title: '数据集', render: (b) => <Badge tone="neutral">{b.dataset_type}</Badge> },
            { key: 'file', title: '文件 / 工作表', render: (b) => <span><b>{b.filename}</b><small className="cell-sub">{b.sheet_name || '—'}</small></span> },
            { key: 'status', title: '状态', render: (b) => <Badge tone={b.status === 'success' ? 'teal' : b.status === 'failed' ? 'danger' : 'amber'}>{b.status === 'success' ? '成功' : b.status === 'failed' ? '失败' : b.status}</Badge> },
            { key: 'rows', title: '总行数 / 新增 / 更新 / 跳过', render: (b) => <span className="mono">{b.total_rows} / {b.inserted_rows} / {b.updated_rows} / {b.skipped_rows}</span> },
            { key: 'issues', title: '警告 / 错误', render: (b) => <span className="flag-line">{b.warning_count ? <Badge tone="amber">警告 {b.warning_count}</Badge> : null}{b.error_count ? <Badge tone="danger">错误 {b.error_count}</Badge> : null}{!b.warning_count && !b.error_count ? <span className="muted">无</span> : null}</span> },
            { key: 'time', title: '创建 / 完成', render: (b) => <span className="mono small-text">{fmtDateTime(b.created_at)}<small className="cell-sub">完成 {fmtDateTime(b.completed_at)}</small></span> },
          ]} rows={batches} rowKey={(b) => b.id} onRowClick={(b) => setLastBatch(b)} />
        )}
      </Card>
    </div>
  )
}
