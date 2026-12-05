import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'

/** GET 요청 + 화면이 보일 때만 주기적으로 새로고침. 실패해도 마지막 성공 데이터를 유지한다. */
export function useApi<T>(path: string | null, refreshMs = 0) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const alive = useRef(true)

  const load = useCallback(async () => {
    if (!path) return
    try {
      const d = await api<T>(path)
      if (!alive.current) return
      setData(d)
      setError(null)
    } catch (e) {
      if (alive.current) setError((e as Error).message)
    } finally {
      if (alive.current) setLoading(false)
    }
  }, [path])

  useEffect(() => {
    alive.current = true
    setLoading(true)
    void load()
    if (!refreshMs) return () => void (alive.current = false)
    const tick = () => document.visibilityState === 'visible' && void load()
    const id = window.setInterval(tick, refreshMs)
    document.addEventListener('visibilitychange', tick)
    return () => {
      alive.current = false
      window.clearInterval(id)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [load, refreshMs])

  return { data, error, loading, reload: load, setData }
}
