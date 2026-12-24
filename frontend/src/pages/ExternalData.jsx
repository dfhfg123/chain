import React, { useState } from 'react'
import {
  ArrowLeft, ArrowUpRight, ExternalLink, Globe2, Layers, RefreshCw, Settings, UploadCloud,
} from 'lucide-react'
import { api, pollTask } from '../api'
import { fmtDateTime, fmtNum } from '../format'
import { useLoad } from '../hooks'
import { TrendChart } from '../components/Charts'
import {
  Badge, Button, Card, Empty, ErrorBox, Notice, SectionTitle, Spinner, cx,
} from '../components/Ui'

const CATEGORY_ORDER = ['制造', '贸易', '物流', '宏观', '风险', '其他']

const ROUTE_VIEWS = {
  dashboard: {
    eyebrow: 'EXTERNAL INDUSTRY DATA · OVERVIEW',
    title: '外部真实数据总览',
    desc: '汇总展示从 World Bank WDI 采集的全球制造业、商品贸易、物流绩效与宏观风险指标。外部数据与企业内部运营数据严格隔离，不参与内部 KPI 汇总。',
    layout: 'grouped',
    codes: null,
    sectionTitle: '全部外部行业指标',
    sectionDesc: '按制造、贸易、物流、宏观与风险分类展示；每项指标可展开查看年度数据表与数据来源。',
  },
  orders: {
    eyebrow: 'EXTERNAL DATA · TRADE & DEMAND',
    title: '订单履约 · 外部数据环境',
    desc: '订单数量、履约率与客户明细属于企业内部业务数据；外部环境改为展示全球商品贸易、出口与需求景气指标，作为行业参考。',
    layout: 'standard',
    codes: ['TG.VAL.TOTL.GD.ZS', 'NE.EXP.GNFS.ZS', 'BX.GSR.MRCH.CD', 'TX.VAL.TECH.MF.ZS', 'NE.IMP.GNFS.ZS'],
    guideTitle: '订单履约明细不可用：外部环境不包含内部订单事实数据',
    guideText: '企业订单、客户、交付与逾期记录来自「模拟数据」或「手动上传数据」环境。外部环境当前展示的是全球贸易与出口需求指标，可用于观察外部需求景气，但不能用于计算企业订单履约率或交付准时率。',
    unavailable: ['订单数量 / 履约率', '准时交付率 / 逾期订单', '客户与订单明细'],
    sectionTitle: '贸易与出口需求外部参考',
    sectionDesc: '商品贸易占 GDP、出口占 GDP、商品出口额与高技术出口占比等全球需求侧公开指标。',
  },
  production: {
    eyebrow: 'EXTERNAL DATA · MANUFACTURING',
    title: '生产达成 · 外部数据环境',
    desc: '生产计划、实际产量与达成率属于企业内部生产数据；外部环境展示全球制造业与工业景气指标，用于宏观制造环境参考。',
    layout: 'standard',
    codes: ['NV.IND.MANF.KD', 'NV.IND.MANF.ZS', 'NV.IND.TOTL.ZS', 'NY.GDP.MKTP.CD'],
    guideTitle: '生产计划与达成明细不可用：外部环境不包含内部生产数据',
    guideText: '生产计划量、实际产量、工厂 / 产品维度达成率来自内部业务系统或上传数据。外部环境仅展示全球制造业增加值、工业占比等宏观指标，可用于分析制造业外部景气，不能替代企业生产达成计算。',
    unavailable: ['生产计划量 / 实际产量', '生产达成率', '工厂 / 产品排产明细'],
    sectionTitle: '制造业与工业景气外部参考',
    sectionDesc: '全球制造业增加值（不变价）、制造业占 GDP、工业占 GDP 与全球 GDP 规模。',
  },
  inventory: {
    eyebrow: 'EXTERNAL DATA · LOGISTICS',
    title: '库存与 MRP · 外部数据环境',
    desc: '库存快照、BOM 与 MRP 运算依赖企业内部业务数据；外部环境展示全球物流绩效与贸易规模指标，用于供应链外部环境参考。',
    layout: 'standard',
    codes: ['LP.LPI.OVRL.XQ', 'NV.IND.MANF.KD', 'TG.VAL.TOTL.GD.ZS', 'NE.IMP.GNFS.ZS', 'BM.GSR.MRCH.CD'],
    guideTitle: '库存与 MRP 结果不可用：外部环境不包含库存快照、BOM 与采购在途',
    guideText: '库存量、安全库存、覆盖天数与滚动 MRP 依赖内部库存快照、BOM、生产计划和采购在途；这些数据只存在于模拟或手动上传环境。外部环境提供全球物流绩效、贸易与制造指标，可辅助判断外部供应环境，但不能运行内部 MRP。',
    unavailable: ['库存快照 / 安全库存', 'BOM 与 MRP 结果', '补货建议与需求溯源'],
    sectionTitle: '物流与供应链环境外部参考',
    sectionDesc: '物流绩效指数（1–5 分）、商品贸易占 GDP、商品进口额与制造业增加值。',
  },
  purchase: {
    eyebrow: 'EXTERNAL DATA · PROCUREMENT',
    title: '采购与供应商 · 外部数据环境',
    desc: '采购订单、供应商绩效与到货准时率属于企业内部采购数据；外部环境展示全球进口规模、物流绩效与通胀等成本 / 供应环境指标。',
    layout: 'standard',
    codes: ['BM.GSR.MRCH.CD', 'NE.IMP.GNFS.ZS', 'LP.LPI.OVRL.XQ', 'FP.CPI.TOTL.ZG', 'BX.GSR.MRCH.CD'],
    guideTitle: '采购订单与供应商绩效不可用：外部环境不包含内部采购事实数据',
    guideText: '采购订单、供应商交付、准时率与逾期未交数量来自内部采购数据。外部环境改为展示商品进口额、进口占 GDP、物流绩效与通胀率等公开指标，可用于评估外部供应与成本环境，但不会与内部供应商评分混合。',
    unavailable: ['采购订单 / 未清数量', '供应商准时率 / 延迟', '供应商绩效与合格率'],
    sectionTitle: '进口、物流与成本环境外部参考',
    sectionDesc: '商品进口额、进口占 GDP、商品出口额、物流绩效指数与全球通胀率。',
  },
  alerts: {
    eyebrow: 'EXTERNAL DATA · RISK SIGNALS',
    title: '异常预警 · 外部数据环境',
    desc: '四类内部异常预警由订单、库存、采购与 MRP 数据计算；外部环境展示全球通胀、就业、贸易与物流等宏观风险参考指标。',
    layout: 'standard',
    codes: ['FP.CPI.TOTL.ZG', 'SL.UEM.TOTL.ZS', 'LP.LPI.OVRL.XQ', 'TG.VAL.TOTL.GD.ZS', 'NV.IND.TOTL.ZS'],
    guideTitle: '内部预警为空：外部环境不包含触发内部预警的业务事实',
    guideText: '库存低位、MRP 短缺、采购延迟与订单逾期预警来自内部运营数据；外部环境无法生成这些预警。下方宏观风险指标仅作外部环境观察，例如通胀、失业率、物流绩效与贸易活跃度，不会写入预警列表。',
    unavailable: ['库存低位预警', 'MRP 短缺预警', '采购延迟 / 订单逾期预警'],
    sectionTitle: '宏观与供应链风险外部参考',
    sectionDesc: '通货膨胀率、失业率、物流绩效指数、商品贸易占 GDP 与工业占 GDP 比重。',
  },
  reports: {
    eyebrow: 'EXTERNAL DATA · COMPARISON TABLE',
    title: '报表与邮件 · 外部数据环境',
    desc: '运营报表与邮件基于企业内部业务数据生成；外部环境下不能生成内部运营报表，下面提供外部公开指标年度对照表与数据来源清单。',
    layout: 'table',
    codes: null,
    guideTitle: '内部运营报表与邮件不可用：外部环境不包含内部业务数据',
    guideText: '日报 / 周报 / 月报与邮件分发依赖内部订单、生产、库存与采购数据；外部环境仅展示外部行业指标，不会生成内部运营报表，也不会发送包含模拟数据或内部数据的邮件。如需生成内部报表，请切换至模拟数据或手动上传数据环境。',
    unavailable: ['内部运营 Excel 报表', '报表邮件预览 / 发送', '报表历史与下载'],
    sectionTitle: '外部指标年度对照表',
    sectionDesc: '外部公开指标的最新年度值、观测年数与来源；此表仅作行业参考，不是企业内部运营报表。',
  },
}

function IndicatorKpi({ ind }) {
  return (
    <div className="external-kpi">
      <div className="external-kpi-top">
        <span className="external-kpi-icon"><Globe2 size={15} /></span>
        <div>
          <b>{ind.name || ind.code}</b>
          <small className="mono">{ind.code}</small>
        </div>
      </div>
      <div className="external-kpi-value">
        {ind.latest ? fmtNum(ind.latest.value) : 'N/A'}
        <small>{ind.unit || '单位 N/A'} · {ind.latest ? `${ind.latest.observation_date} 年` : '暂无数据点'}</small>
      </div>
      <div className="external-kpi-foot">
        <span>{ind.count} 个年度观测</span>
        <span className="external-cat-pill">{ind.category || '其他'}</span>
        {!ind.configured && <Badge tone="amber">历史留存指标</Badge>}
      </div>
    </div>
  )
}

function IndicatorCard({ ind, navigate }) {
  const series = (ind.points || []).map((p) => ({
    bucket: (p.observation_date || '').slice(0, 4),
    value: p.value,
  }))
  return (
    <Card className="external-card">
      <div className="external-head">
        <div>
          <b>{ind.name || ind.code}</b>
          <small className="mono">{ind.code} · 单位 {ind.unit || 'N/A'} · {ind.count} 年</small>
        </div>
        <div className="external-latest">
          <span>最新值</span>
          <b>{ind.latest ? fmtNum(ind.latest.value) : 'N/A'}</b>
          <small>{ind.latest ? `${ind.latest.observation_date} 年` : '暂无数据点'}</small>
        </div>
      </div>
      {series.length > 0 ? (
        <TrendChart height={210} data={series} series={[{ key: 'value', name: ind.name || ind.code, color: '#6d4bc2', type: 'line' }]} />
      ) : <Empty title="暂无数据" desc="World Bank 该指标可能尚未发布最新年度数据，请稍后重试。" />}
      {ind.points?.length > 0 && (
        <details className="ext-details">
          <summary>查看年度数据表（{ind.points.length} 行）</summary>
          <div className="table-scroll" style={{ maxHeight: 240 }}>
            <table className="data-table dense">
              <thead><tr><th>年度</th><th>数值</th><th>单位</th><th>抓取时间</th></tr></thead>
              <tbody>
                {[...ind.points].reverse().map((p) => (
                  <tr key={p.id || p.observation_date}>
                    <td>{p.observation_date}</td>
                    <td className="num">{fmtNum(p.value)}</td>
                    <td>{p.unit || ind.unit || 'N/A'}</td>
                    <td className="mono small-text">{fmtDateTime(p.fetched_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
      <div className="external-card-foot">
        {ind.source_url ? (
          <a className="ext-link" href={ind.source_url} target="_blank" rel="noreferrer">
            数据来源 {ind.source_name || 'World Bank WDI'} <ExternalLink size={12} />
          </a>
        ) : <span className="muted small-text">数据来源 {ind.source_name || 'World Bank WDI'}</span>}
        <Button size="sm" variant="ghost" icon={ArrowUpRight} onClick={() => navigate('system')}>管理数据源</Button>
      </div>
    </Card>
  )
}

export default function ExternalData({ route, refreshTick, navigate, onOpenEnv, notify }) {
  const extRes = useLoad(() => api('/external/data'), [refreshTick])
  const [busy, setBusy] = useState(false)
  const ext = extRes.data
  const view = ROUTE_VIEWS[route] || ROUTE_VIEWS.dashboard
  const src = ext?.source
  const indicators = ext?.indicators || []
  const isDashboard = route === 'dashboard'

  const byCode = new Map(indicators.map((i) => [i.code, i]))
  const scoped = view.codes
    ? view.codes.map((c) => byCode.get(c)).filter(Boolean)
    : indicators
  const groups = CATEGORY_ORDER
    .map((cat) => ({ cat, list: scoped.filter((i) => (i.category || '其他') === cat) }))
    .filter((g) => g.list.length > 0)
  const latestYear = indicators.reduce((max, ind) => {
    const y = ind.latest?.observation_date ? Number(String(ind.latest.observation_date).slice(0, 4)) : 0
    return y > max ? y : max
  }, 0)

  async function refresh() {
    setBusy(true)
    try {
      const res = await api('/data-sources/world_bank/refresh', { method: 'POST' })
      const t = await new Promise((resolve) => pollTask(res.task.id, resolve))
      if (t.status !== 'success') throw new Error(t.error || '外部数据抓取失败')
      notify('世界银行行业指标已更新')
      await extRes.reload(true)
    } catch (e) {
      notify(e.message, 'error')
    } finally { setBusy(false) }
  }

  return (
    <div className="page">
      <SectionTitle
        eyebrow={view.eyebrow}
        title={view.title}
        desc={view.desc}
        actions={(
          <>
            <Button icon={Globe2} onClick={() => navigate('system')}>外部数据源与配置</Button>
            <Button icon={RefreshCw} variant="primary" onClick={refresh} disabled={busy}>
              {busy ? '抓取中…' : '刷新外部数据'}
            </Button>
          </>
        )}
      />

      {!isDashboard && (
        <Card>
          <div className="external-env-guide">
            <div className="external-env-guide-icon"><Layers size={20} /></div>
            <div>
              <b>{view.guideTitle}</b>
              <p>{view.guideText}</p>
              <div className="external-unavailable-row">
                <span className="muted small-text">本页内部数据在外部环境不可用：</span>
                {(view.unavailable || []).map((x) => <Badge key={x} tone="amber">{x}</Badge>)}
              </div>
              <div className="external-env-guide-actions">
                <Button size="sm" icon={ArrowLeft} onClick={() => navigate('dashboard')}>查看外部行业数据总览</Button>
                <Button size="sm" onClick={onOpenEnv}>切换数据环境</Button>
                <Button size="sm" variant="ghost" icon={UploadCloud} onClick={() => navigate('import')}>上传内部业务数据</Button>
              </div>
            </div>
          </div>
        </Card>
      )}

      <ErrorBox error={extRes.error} onRetry={() => extRes.reload()} />
      {src?.last_error && <Notice tone="danger" icon={Globe2}>最近一次外部抓取失败：{src.last_error}</Notice>}

      <div className="external-meta-strip">
        <span className={cx('ext-status-dot', src?.status === 'ready' ? 'ready' : src?.status === 'error' ? 'error' : 'idle')} />
        <b>{src?.name || '外部数据源'}</b>
        <span>状态 {src?.status === 'ready' ? '已就绪' : src?.status === 'error' ? '抓取异常' : '尚未抓取'}</span>
        <span>指标 <b>{indicators.length}</b> 项</span>
        <span>数据点 <b>{ext?.total_points ?? 0}</b></span>
        <span>最近抓取 <b className="mono">{fmtDateTime(src?.last_run_at)}</b></span>
        <span>时区 Asia/Shanghai</span>
      </div>

      {extRes.loading && !ext ? <Spinner label="正在加载外部行业指标…" /> : null}
      {ext && indicators.length === 0 ? (
        <Card>
          <Empty title="尚未抓取外部行业数据" desc="点击右上角「刷新外部数据」从 World Bank WDI API 抓取指标；抓取记录可在「系统管理 → 外部行业数据」查看。" />
          <div className="center-actions">
            <Button variant="primary" icon={RefreshCw} onClick={refresh} disabled={busy}>{busy ? '抓取中…' : '立即抓取外部数据'}</Button>
            <Button icon={Settings} onClick={() => navigate('system')}>查看数据源配置</Button>
          </div>
        </Card>
      ) : null}

      {indicators.length > 0 && view.layout === 'table' && (
        <>
          <div className="external-report-stats">
            <div><b>{indicators.length}</b><span>外部指标</span></div>
            <div><b>{ext?.total_points ?? 0}</b><span>年度数据点</span></div>
            <div><b>{indicators.filter((i) => i.latest && i.latest.value !== null).length}</b><span>已有最新值指标</span></div>
            <div><b>{latestYear || 'N/A'}</b><span>最新观测年度</span></div>
          </div>
          <Card title={view.sectionTitle} subtitle={view.sectionDesc}>
            <div className="table-scroll" style={{ maxHeight: 640 }}>
              <table className="data-table dense external-summary-table">
                <thead>
                  <tr>
                    <th>分类</th>
                    <th>外部指标</th>
                    <th>指标代码</th>
                    <th>最新年度</th>
                    <th className="num">最新值</th>
                    <th>单位</th>
                    <th className="num">观测年数</th>
                    <th>数据来源</th>
                  </tr>
                </thead>
                <tbody>
                  {indicators.map((ind) => (
                    <tr key={ind.code}>
                      <td><span className="external-cat-pill">{ind.category || '其他'}</span></td>
                      <td><b>{ind.name || ind.code}</b></td>
                      <td className="mono small-text">{ind.code}</td>
                      <td>{ind.latest?.observation_date || 'N/A'}</td>
                      <td className="num">{ind.latest ? fmtNum(ind.latest.value) : 'N/A'}</td>
                      <td>{ind.unit || 'N/A'}</td>
                      <td className="num">{ind.count}</td>
                      <td>
                        {ind.source_url ? (
                          <a className="ext-link" href={ind.source_url} target="_blank" rel="noreferrer">
                            {ind.source_name || 'World Bank WDI'} <ExternalLink size={11} />
                          </a>
                        ) : (ind.source_name || 'World Bank WDI')}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}

      {indicators.length > 0 && view.layout !== 'table' && (
        <>
          {view.layout === 'grouped' ? (
            groups.map(({ cat, list }) => (
              <div className="external-category-block" key={cat}>
                <div className="external-category-head">
                  <b>{cat}</b>
                  <span>{list.length} 项指标</span>
                </div>
                <div className="external-kpi-grid">
                  {list.map((ind) => <IndicatorKpi key={ind.code} ind={ind} />)}
                </div>
              </div>
            ))
          ) : (
            <>
              <div className="external-section-head">
                <div>
                  <h3>{view.sectionTitle}</h3>
                  <p>{view.sectionDesc}</p>
                </div>
                <Badge tone="violet">{scoped.length} 项外部指标</Badge>
              </div>
              <div className="external-kpi-grid">
                {scoped.map((ind) => <IndicatorKpi key={ind.code} ind={ind} />)}
              </div>
            </>
          )}

          {scoped.length === 0 ? (
            <Card><Empty title="没有匹配的外部指标" desc="当前数据源配置中缺少本页所需指标，可前往「系统管理 → 外部行业数据」检查指标配置并刷新抓取。" /></Card>
          ) : (
            <>
              <div className="external-section-head">
                <div>
                  <h3>{isDashboard ? view.sectionTitle : `${view.sectionTitle} · 年度趋势`}</h3>
                  <p>{isDashboard ? view.sectionDesc : '点击卡片下方「查看年度数据表」可展开完整历史观测与抓取时间。'}</p>
                </div>
              </div>
              <div className="external-grid overview">
                {scoped.map((ind) => <IndicatorCard key={ind.code} ind={ind} navigate={navigate} />)}
              </div>
            </>
          )}
          <div className="external-note">{ext?.note}</div>
        </>
      )}
    </div>
  )
}
