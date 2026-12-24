import { useCallback, useEffect, useRef, useState } from 'react'

export function useLoad(fn, deps, { enabled = true, initial = null } = {}) {
  const [data, setData] = useState(initial)
  const [loading, setLoading] = useState(enabled)
  const [error, setError] = useState(null)
  const seq = useRef(0)
  const fnRef = useRef(fn)
  fnRef.current = fn

  const load = useCallback(async (silent = false) => {
    const id = ++seq.current
    if (!silent) setLoading(true)
    setError(null)
    try {
      const res = await fnRef.current()
      if (id === seq.current) setData(res)
      return res
    } catch (e) {
      if (id === seq.current) setError(e)
      return null
    } finally {
      if (id === seq.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!enabled) { setLoading(false); return }
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, enabled])

  return { data, loading, error, reload: load, setData }
}

export function useToast() {
  const [toast, setToast] = useState(null)
  const timer = useRef(null)
  const notify = useCallback((message, tone = 'success') => {
    setToast({ message, tone })
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setToast(null), 4200)
  }, [])
  return { toast, notify, clear: () => setToast(null) }
}

export function useLocalState(key, initial) {
  const [v, setV] = useState(() => {
    try { const s = localStorage.getItem(key); return s ? JSON.parse(s) : initial } catch { return initial }
  })
  useEffect(() => { try { localStorage.setItem(key, JSON.stringify(v)) } catch { /* ignore */ } }, [key, v])
  return [v, setV]
}
