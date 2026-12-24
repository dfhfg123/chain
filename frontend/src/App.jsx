import React, { useCallback, useEffect, useState } from 'react'
import {
  BellRing, Boxes, CalendarClock, ChevronDown, ChevronRight, ClipboardList, Database, Factory,
  FileSpreadsheet, Globe2, LayoutDashboard, LogOut, Menu, PanelLeftClose, PanelLeftOpen, RefreshCw,
  Settings, ShieldAlert, Sparkles, Truck, UploadCloud, UserRound, X,
} from 'lucide-react'
import { api, setToken } from './api'
import logoUrl from './assets/brand/logo-emblem.png'
import { fmtDateTime } from './format'
import { useToast } from './hooks'
import { EMPTY_FILTERS } from './components/FilterBar'
import { Badge, Button, Modal, Spinner, cx } from './components/Ui'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import Orders from './pages/Orders'
import Production from './pages/Production'
import InventoryMrp from './pages/InventoryMrp'
import Purchase from './pages/Purchase'
import Alerts from './pages/Alerts'
import ReportsEmail from './pages/ReportsEmail'
import Jobs from './pages/Jobs'
import DataImport from './pages/DataImport'
import ExternalData from './pages/ExternalData'
import System from './pages/System'

const NAV_GROUPS = [
  {
    label: '运营分析',
    items: [
      { key: 'dashboard', label: '运营总览', icon: LayoutDashboard, desc: '全局 KPI 与趋势' },
      { key: 'orders', label: '订单履约', icon: ClipboardList, desc: '履约率、准时率与客户明细' },
      { key: 'production', label: '生产达成', icon: Factory, desc: '计划达成与物料消耗' },
      { key: 'inventory', label: '库存与 MRP', icon: Boxes, desc: '库存健康与滚动 MRP' },
      { key: 'purchase', label: '采购与供应商', icon: Truck, desc: '准时交付与供应商绩效' },
    ],
  },
  {
    label: '预警与分发',
    items: [
      { key: 'alerts', label: '异常预警', icon: BellRing, desc: '四类异常统一处置' },
      { key: 'reports', label: '报表与邮件', icon: FileSpreadsheet, desc: '日报/周报/月报与邮件分发' },
      { key: 'jobs', label: '定时任务', icon: CalendarClock, desc: '自动生成、发送与抓取' },
    ],
  },
  {
    label: '数据与治理',
    items: [
      { key: 'import', label: '数据导入', icon: UploadCloud, desc: 'CSV/XLSX 映射与 ETL' },
      { key: 'system', label: '系统管理', icon: Settings, desc: '任务、外部数据与演示数据' },
    ],
  },
]

const ALL_ITEMS = NAV_GROUPS.flatMap((g) => g.items)
const EXTERNAL_VIEW_ROUTES = ['dashboard', 'orders', 'production', 'inventory', 'purchase', 'alerts', 'reports']

const ENV_ICONS = { simulated: Sparkles, manual: UploadCloud, external: Globe2 }
const ENV_TONES = { simulated: 'amber', manual: 'teal', external: 'violet' }
const ENV_SHORT = { simulated: '模拟数据', manual: '手动上传数据', external: '外部真实数据' }

function routeFromHash() {
  const key = (window.location.hash || '').replace(/^#\/?/, '').split('?')[0]
  return ALL_ITEMS.some((i) => i.key === key) ? key : 'dashboard'
}

export default function App() {
  const { toast, notify } = useToast()
  const [authChecking, setAuthChecking] = useState(true)
  const [me, setMe] = useState(null)
  const [route, setRoute] = useState(routeFromHash)
  const [filters, setFilters] = useState(EMPTY_FILTERS)
  const [options, setOptions] = useState(null)
  const [meta, setMeta] = useState(null)
  const [datasets, setDatasets] = useState([])
  const [metaLoading, setMetaLoading] = useState(false)
  const [refreshTick, setRefreshTick] = useState(0)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    try { return localStorage.getItem('chain_sidebar_collapsed') === '1' } catch { return false }
  })
  const [reportTab, setReportTab] = useState('reports')
  const [env, setEnv] = useState(null)
  const [envOpen, setEnvOpen] = useState(false)
  const [envSwitching, setEnvSwitching] = useState('')

  const loadMeta = useCallback(async () => {
    setMetaLoading(true)
    try {
      const [fo, dm, de] = await Promise.all([api('/meta/filter-options'), api('/meta/datasets'), api('/data-environment')])
      setOptions(fo.options || {})
      setMeta(fo.meta || {})
      setDatasets(dm.datasets || [])
      setEnv(de || null)
    } catch (e) {
      if (e.status !== 401) notify(e.message, 'error')
    } finally { setMetaLoading(false) }
  }, [notify])

  useEffect(() => {
    let mounted = true
    ;(async () => {
      try {
        const res = await api('/auth/me')
        if (mounted && res.authenticated) { setMe(res); setToken(res.token || localStorage.getItem('chain_token') || '') }
      } catch { /* not logged in */ }
      if (mounted) setAuthChecking(false)
    })()
    return () => { mounted = false }
  }, [])

  useEffect(() => {
    const onExpired = () => { setMe(null); setOptions(null); setMeta(null) }
    window.addEventListener('auth-expired', onExpired)
    return () => window.removeEventListener('auth-expired', onExpired)
  }, [])

  useEffect(() => {
    const onHash = () => { setRoute(routeFromHash()); setSidebarOpen(false) }
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    if (me) loadMeta()
  }, [me, loadMeta, refreshTick])

  const navigate = useCallback((key, opts = {}) => {
    if (key === 'reports' && opts.tab) setReportTab(opts.tab)
    if (!ALL_ITEMS.some((i) => i.key === key)) return
    if (route === key) setRoute(key)
    else window.location.hash = `#/${key}`
    setSidebarOpen(false)
  }, [route])

  async function logout() {
    try { await api('/auth/logout', { method: 'POST' }) } catch { /* ignore */ }
    setToken('')
    setMe(null)
    setOptions(null)
    setMeta(null)
    setEnv(null)
    setEnvOpen(false)
    setFilters(EMPTY_FILTERS)
    notify('已退出登录')
  }

  function bumpData() {
    setRefreshTick((x) => x + 1)
  }

  function toggleSidebarCollapsed() {
    setSidebarCollapsed((v) => {
      const next = !v
      try { localStorage.setItem('chain_sidebar_collapsed', next ? '1' : '0') } catch { /* ignore */ }
      return next
    })
  }

  async function switchEnv(mode) {
    if (!env || envSwitching) return
    if (mode === env.current) { setEnvOpen(false); return }
    setEnvSwitching(mode)
    try {
      const res = await api('/data-environment', { method: 'PUT', body: { mode } })
      setEnv(res)
      setFilters(EMPTY_FILTERS)
      setEnvOpen(false)
      notify(`已切换到「${res.current_label || ENV_SHORT[mode] || mode}」数据环境`)
      bumpData()
    } catch (e) {
      notify(e.message, 'error')
    } finally {
      setEnvSwitching('')
    }
  }

  if (authChecking) {
    return <div className="boot-screen"><div className="brand-mark brand-logo big"><img src={logoUrl} alt="链析" /></div><Spinner label="正在验证会话…" /></div>
  }
  if (!me) return <Login onLogin={(res) => { setMe(res); setToken(res.token); notify('登录成功，欢迎使用链析平台') }} />

  const current = ALL_ITEMS.find((i) => i.key === route) || ALL_ITEMS[0]
  const ctx = { options, meta, filters, setFilters, refreshTick, notify, navigate, datasets, onDataChanged: bumpData }
  const metaReady = options && meta
  const envMode = env?.current || meta?.data_mode || 'simulated'
  const envLabel = env?.current_label || meta?.data_mode_label || ENV_SHORT[envMode] || envMode
  const envIcon = ENV_ICONS[envMode] || Database
  const EnvIcon = envIcon
  const envNote = env?.modes?.find((m) => m.key === envMode)?.description || meta?.data_mode_label || ''
  const envDataNote = env?.modes?.find((m) => m.key === envMode)

  return (
    <div className="app-shell">
      <aside className={cx('sidebar', sidebarOpen && 'open', sidebarCollapsed && 'collapsed')}>
        <div className="side-brand">
          <div className="brand-mark brand-logo"><img src={logoUrl} alt="链析" /></div>
          <div className="side-brand-text">
            <b>链析</b>
            <span>Supply Chain Intelligence</span>
          </div>
          <button
            type="button"
            className="side-collapse"
            onClick={toggleSidebarCollapsed}
            title={sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'}
            aria-label={sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'}
            aria-expanded={!sidebarCollapsed}
          >
            {sidebarCollapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          </button>
          <button type="button" className="side-close" onClick={() => setSidebarOpen(false)} aria-label="关闭导航"><X size={18} /></button>
        </div>
        <nav className="side-nav">
          {NAV_GROUPS.map((g) => (
            <div className="nav-group" key={g.label}>
              <div className="nav-group-label">{g.label}</div>
              {g.items.map((item) => {
                const Icon = item.icon
                return (
                  <button key={item.key} type="button" className={cx('nav-item', route === item.key && 'active')} onClick={() => navigate(item.key)} title={sidebarCollapsed ? `${item.label} · ${item.desc}` : item.desc} aria-label={item.label}>
                    <span className="nav-icon"><Icon size={17} /></span>
                    <span className="nav-text"><b>{item.label}</b><small>{item.desc}</small></span>
                    {route === item.key && <ChevronRight size={14} className="nav-arrow" />}
                  </button>
                )
              })}
            </div>
          ))}
        </nav>
        <div className="side-foot">
          <div className="side-user">
            <span className="user-avatar"><UserRound size={15} /></span>
            <div><b>admin</b><small>{me.role || '管理员'}</small></div>
          </div>
          <Button size="sm" variant="ghost" icon={LogOut} onClick={logout}>退出</Button>
        </div>
      </aside>
      {sidebarOpen && <div className="side-mask" onClick={() => setSidebarOpen(false)} />}

      <div className="main-shell">
        <header className="topbar">
          <div className="topbar-left">
            <button type="button" className="menu-btn" onClick={() => setSidebarOpen(true)} aria-label="打开导航"><Menu size={20} /></button>
            <div className="topbar-crumb">链析平台 <ChevronRight size={12} /> {current.label}</div>
          </div>
          <div className="topbar-right">
            <button
              type="button"
              className={cx('env-switch', `env-switch-${envMode}`)}
              onClick={() => setEnvOpen(true)}
              title="切换数据环境：模拟数据 / 手动上传数据 / 外部真实数据"
            >
              <span className={cx('env-switch-icon', `tone-${ENV_TONES[envMode] || 'teal'}`)}><EnvIcon size={14} /></span>
              <span className="env-switch-text">
                <small>数据环境</small>
                <b>{envLabel}{envDataNote ? ` · ${envDataNote.total_records} 条` : ''}</b>
              </span>
              <ChevronDown size={14} className="env-switch-caret" />
            </button>
            {meta?.data_updated_at && <span className="data-stamp"><Database size={13} /> 数据更新 <b className="mono">{fmtDateTime(meta.data_updated_at)}</b></span>}
            <Button size="sm" variant="ghost" icon={RefreshCw} onClick={() => { bumpData(); notify('数据已刷新') }} disabled={metaLoading}>{metaLoading ? '刷新中…' : '刷新'}</Button>
          </div>
        </header>
        <main className="content">
          {envMode === 'external' && EXTERNAL_VIEW_ROUTES.includes(route) ? (
            <ExternalData route={route} refreshTick={refreshTick} navigate={navigate} onOpenEnv={() => setEnvOpen(true)} notify={notify} />
          ) : !metaReady && route !== 'system' && route !== 'import' && route !== 'reports' && route !== 'jobs' ? (
            <div className="page-loading"><Spinner label="正在加载基础数据与筛选选项…" /></div>
          ) : (
            <>
              {route === 'dashboard' && <Dashboard {...ctx} />}
              {route === 'orders' && <Orders {...ctx} />}
              {route === 'production' && <Production {...ctx} />}
              {route === 'inventory' && <InventoryMrp {...ctx} />}
              {route === 'purchase' && <Purchase {...ctx} />}
              {route === 'alerts' && <Alerts {...ctx} />}
              {route === 'reports' && <ReportsEmail meta={meta} refreshTick={refreshTick} notify={notify} initialTab={reportTab} />}
              {route === 'jobs' && <Jobs options={options} refreshTick={refreshTick} notify={notify} />}
              {route === 'import' && <DataImport datasets={datasets} refreshTick={refreshTick} notify={notify} onDataChanged={bumpData} />}
              {route === 'system' && <System meta={meta} env={env} refreshTick={refreshTick} notify={notify} onDataChanged={bumpData} onOpenEnv={() => setEnvOpen(true)} />}
            </>
          )}
        </main>
      </div>

      <Modal
        open={envOpen}
        onClose={() => { if (!envSwitching) setEnvOpen(false) }}
        width={760}
        title="切换数据环境"
        subtitle="三类数据来源相互隔离：仅改变看板、MRP、预警、报表读取范围；基础主数据按编码共享"
        footer={<Button onClick={() => setEnvOpen(false)} disabled={!!envSwitching}>关闭</Button>}
      >
        {!env ? <Spinner label="正在加载数据环境…" /> : (
          <div className="env-modal">
            <div className="env-modal-current">
              <span className={cx('env-switch-icon', `tone-${ENV_TONES[env.current] || 'teal'}`)}><EnvIcon size={16} /></span>
              <div>
                <b>当前环境：{env.current_label}</b>
                <p>{env.current_description}</p>
              </div>
            </div>
            <div className="env-cards">
              {env.modes.map((m) => {
                const Icon = ENV_ICONS[m.key] || Database
                const active = m.key === env.current
                return (
                  <div key={m.key} className={cx('env-card', active && 'active', `env-card-${m.key}`)}>
                    <div className="env-card-head">
                      <span className={cx('env-card-icon', `tone-${ENV_TONES[m.key] || 'teal'}`)}><Icon size={17} /></span>
                      <div className="env-card-title">
                        <b>{m.label}</b>
                        <small>{m.source}</small>
                      </div>
                      {active && <Badge tone={ENV_TONES[m.key] || 'teal'} dot>当前使用中</Badge>}
                    </div>
                    <p className="env-card-desc">{m.description}</p>
                    <div className="env-card-meta">
                      <span>记录数 <b>{m.total_records}</b></span>
                      <span>{m.ready ? `已有数据` : '暂无数据'}</span>
                      {m.last_updated_at && <span>最近更新 <b className="mono">{fmtDateTime(m.last_updated_at)}</b></span>}
                    </div>
                    <div className="env-card-foot">
                      <Button
                        size="sm"
                        variant={active ? 'default' : 'primary'}
                        disabled={active || !!envSwitching}
                        onClick={() => switchEnv(m.key)}
                      >
                        {active ? '当前环境' : envSwitching === m.key ? '切换中…' : `切换到${m.label}`}
                      </Button>
                      {m.key === 'manual' && (
                        <Button size="sm" variant="ghost" onClick={() => { setEnvOpen(false); navigate('import') }}>前往数据导入</Button>
                      )}
                      {m.key === 'external' && (
                        <Button size="sm" variant="ghost" onClick={() => { setEnvOpen(false); navigate('system') }}>查看外部数据</Button>
                      )}
                      {m.key === 'simulated' && !m.ready && (
                        <Button size="sm" variant="ghost" onClick={() => { setEnvOpen(false); navigate('system') }}>加载演示数据</Button>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
            <div className="env-modal-note">{env.note}</div>
          </div>
        )}
      </Modal>

      {toast && (
        <div className={cx('toast', `toast-${toast.tone}`)} role="status">
          {toast.tone === 'error' ? <ShieldAlert size={16} /> : <span className="toast-dot" />}
          <span>{toast.message}</span>
        </div>
      )}
    </div>
  )
}
