import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api, setToken } from '../api'
import type { Me } from '../types'
import { APP_NAME } from '../app-name'

// 코드 로그인: 텔레그램 봇 /link → 6자리 코드(5분, 1회용) → 액세스 토큰. 비밀번호 없음.
// 원탭 로그인: /link 답장의 링크(/login?code=123456)로 들어오면 주소에서 코드를 바로 지우고 한 번만 교환한다.
export function Login() {
  const nav = useNavigate()
  const [params] = useSearchParams()
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const linkTried = useRef(false)

  useEffect(() => {
    const c = (params.get('code') ?? '').replace(/\D/g, '')
    if (linkTried.current || c.length !== 6) return
    linkTried.current = true
    // 주소창·방문 기록에 코드가 남지 않게 먼저 지운다
    window.history.replaceState(null, '', '/login')
    setCode(c)
    void submit(c)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function submit(c = code) {
    if (c.length !== 6 || busy) return
    setBusy(true)
    setError(null)
    try {
      const r = await api<{ token: string; user: Me }>('/auth/exchange', {
        method: 'POST',
        json: { code: c, device_name: deviceName() },
      })
      setToken(r.token)
      nav(params.get('next') || '/', { replace: true })
    } catch (e) {
      // 한 자리 오타일 수 있으니 코드는 지우지 않고 전체 선택해 둔다(새로 받으면 그대로 덮어씀)
      setError((e as Error).message)
      input.current?.focus()
      input.current?.select()
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login">
      <header className="shell shell--login">
        <h1 className="shell__title">{APP_NAME}</h1>
        <p className="shell__lede">CGV 특별관 예매가 열리면 알려 드려요.</p>
      </header>
      <form
        className="login__form"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <label className="login__label" htmlFor="code">
          로그인 코드 6자리
        </label>
        <input
          id="code"
          ref={input}
          className="login__code"
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="\d{6}"
          maxLength={6}
          value={code}
          placeholder="6자리 숫자"
          autoFocus
          aria-describedby="code-help code-error"
          onChange={(e) => {
            const v = e.target.value.replace(/\D/g, '').slice(0, 6)
            setCode(v)
            if (v.length === 6) void submit(v)
          }}
        />
        <p id="code-help" className="login__help">
          텔레그램 봇에게 <b>/link</b>를 보내면 코드를 받아요. 5분 동안 한 번만 쓸 수 있어요.
        </p>
        {error && (
          <p id="code-error" className="form-error" role="alert">
            {error}
          </p>
        )}
        <button className="btn btn--primary btn--block" disabled={code.length !== 6 || busy}>
          {busy ? '확인하는 중…' : '로그인'}
        </button>
      </form>
    </div>
  )
}

function deviceName(): string {
  const ua = navigator.userAgent
  if (/iPhone/.test(ua)) return '아이폰 웹'
  if (/iPad/.test(ua)) return '아이패드 웹'
  if (/Android/.test(ua)) return '안드로이드 웹'
  if (/Mac/.test(ua)) return '맥 웹'
  return '웹'
}
