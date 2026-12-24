import React, { useState } from 'react'
import { ArrowRight, BarChart3, Boxes, FileSpreadsheet, LockKeyhole, Mail, ShieldCheck } from 'lucide-react'
import { api, setToken } from '../api'
import logoUrl from '../assets/brand/logo-emblem.png'
import { Button, ErrorBox } from '../components/Ui'

export default function Login({ onLogin }) {
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  async function submit(e) {
    e.preventDefault()
    if (!password) { setError(new Error('请输入访问密码')); return }
    setLoading(true); setError(null)
    try {
      const res = await api('/auth/login', { method: 'POST', body: { password } })
      setToken(res.token)
      onLogin(res)
    } catch (err) {
      setError(err)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="login-page">
      <div className="login-hero">
        <div className="hero-grid" />
        <div className="brand-lockup">
          <div className="brand-mark brand-logo"><img src={logoUrl} alt="链析" /></div>
          <div>
            <b>链析</b>
            <span>Supply Chain Intelligence</span>
          </div>
        </div>
        <div className="hero-copy">
          <div className="eyebrow light">OPERATIONS CONTROL TOWER</div>
          <h1>让供应链的每一组数字，<br />都指向可执行的动作。</h1>
          <p>面向通用制造业的供应链运营数据自动化分析平台：从多源数据接入、指标口径治理，到 MRP 计划、异常预警、管理报表与定时分发，一处闭环。</p>
        </div>
        <div className="hero-features">
          <div><BarChart3 size={18} /><span><b>全链路运营分析</b>订单履约 · 生产达成 · 库存健康 · 采购与供应商</span></div>
          <div><Boxes size={18} /><span><b>单层 BOM 滚动 MRP</b>安全库存、在途、共享仓与加急建议</span></div>
          <div><FileSpreadsheet size={18} /><span><b>日报 / 周报 / 月报</b>多 Sheet Excel 自动生成，口径可追溯</span></div>
          <div><Mail size={18} /><span><b>邮件分发（Microsoft Graph / SMTP）</b>默认 dry-run 演练，显式开关后真实发送</span></div>
        </div>
        <div className="hero-foot">
          <ShieldCheck size={14} /> 数据仅存储于本地部署环境 · 外部指标与企业数据隔离
        </div>
      </div>
      <div className="login-panel">
        <form className="login-card" onSubmit={submit}>
          <div className="login-lock"><LockKeyhole size={20} /></div>
          <h2>登录分析平台</h2>
          <p className="login-desc">请输入管理员访问密码。本地演示环境默认密码为 <code>admin123</code>，可通过环境变量 <code>APP_ADMIN_PASSWORD</code> 修改。</p>
          <label className="login-field">
            <span>访问密码</span>
            <input autoFocus type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="请输入密码" autoComplete="current-password" />
          </label>
          <ErrorBox error={error} />
          <Button variant="primary" size="lg" className="login-btn" type="submit" disabled={loading}>
            {loading ? '验证中…' : '进入平台'} <ArrowRight size={16} />
          </Button>
          <div className="login-meta">
            <span>PRD v4 核心功能版</span>
            <span>v4.0-core</span>
          </div>
        </form>
      </div>
    </div>
  )
}
