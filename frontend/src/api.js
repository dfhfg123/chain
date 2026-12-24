const TOKEN_KEY = 'chain_token'

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || ''
}
export function setToken(t) {
  if (t) localStorage.setItem(TOKEN_KEY, t)
  else localStorage.removeItem(TOKEN_KEY)
}

function qs(params) {
  if (!params) return ''
  const sp = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v === undefined || v === null || v === '') return
    sp.set(k, v)
  })
  const s = sp.toString()
  return s ? `?${s}` : ''
}

export async function api(path, { method = 'GET', body, form, params } = {}) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let payload
  if (form) {
    payload = form
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  let res
  try {
    res = await fetch(`/api${path}${qs(params)}`, { method, headers, body: payload })
  } catch (e) {
    throw new Error('无法连接后端服务，请检查服务是否已启动')
  }
  const ct = res.headers.get('content-type') || ''
  const data = ct.includes('application/json') ? await res.json().catch(() => null) : await res.text()
  if (res.status === 401 && path !== '/auth/login') {
    setToken('')
    window.dispatchEvent(new CustomEvent('auth-expired'))
    throw new Error((data && data.detail) || '登录已过期，请重新登录')
  }
  if (!res.ok) {
    let msg = '请求失败'
    if (data && typeof data === 'object') {
      if (typeof data.detail === 'string') msg = data.detail
      else if (Array.isArray(data.detail)) msg = data.detail.map((d) => d.msg || JSON.stringify(d)).join('；')
      else msg = JSON.stringify(data)
    } else if (typeof data === 'string' && data) msg = data.slice(0, 300)
    const err = new Error(msg)
    err.status = res.status
    throw err
  }
  return data
}

export async function uploadFile(file) {
  const fd = new FormData()
  fd.append('file', file)
  return api('/import/upload', { method: 'POST', form: fd })
}

export async function downloadFile(path, fallbackName) {
  const token = getToken()
  const res = await fetch(`/api${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
  if (!res.ok) {
    let msg = '下载失败'
    try { const j = await res.json(); msg = j.detail || msg } catch { /* ignore */ }
    throw new Error(msg)
  }
  const blob = await res.blob()
  const cd = res.headers.get('content-disposition') || ''
  let name = fallbackName || 'download.xlsx'
  const m = /filename\*=UTF-8''([^;]+)/i.exec(cd) || /filename="?([^";]+)"?/i.exec(cd)
  if (m) { try { name = decodeURIComponent(m[1]) } catch { name = m[1] } }
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

export function pollTask(taskId, onDone, { interval = 800, timeout = 180000 } = {}) {
  const start = Date.now()
  let stopped = false
  const tick = async () => {
    if (stopped) return
    try {
      const t = await api(`/tasks/${taskId}`)
      if (t.status === 'success' || t.status === 'failed' || t.status === 'cancelled') {
        onDone(t)
        return
      }
    } catch (e) {
      // keep polling briefly on transient network errors
    }
    if (Date.now() - start > timeout) {
      onDone({ id: taskId, status: 'failed', error: '等待任务超时，请到系统管理查看任务状态' })
      return
    }
    setTimeout(tick, interval)
  }
  tick()
  return () => { stopped = true }
}

export function waitTask(taskId, opts) {
  return new Promise((resolve) => { pollTask(taskId, resolve, opts) })
}

export function postTask(path, body) {
  return api(path, { method: 'POST', body: body || {} })
}
