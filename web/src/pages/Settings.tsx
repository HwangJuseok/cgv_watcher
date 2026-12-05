import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, setToken } from '../api'
import { useApi } from '../hooks'
import type { Channel, Me } from '../types'
import { ago } from '../format'
import { Banner, ShellHeader } from '../components/Layout'
import { Icon, type IconName } from '../components/Icon'
import { isIos, pushSupport, subscribePush } from '../push'

const KIND: Record<Channel['kind'], { name: string; icon: IconName }> = {
  telegram: { name: '텔레그램', icon: 'send' },
  webpush: { name: '웹 푸시', icon: 'globe' },
  apns: { name: 'iOS 앱', icon: 'phone' },
}

// 설정: 채널 on/off, 새 특별관 영화 알림, 테스트 알림, 웹 푸시(아이폰 안내), 로그아웃.
export function Settings() {
  const nav = useNavigate()
  const me = useApi<Me>('/auth/me')
  const channels = useApi<Channel[]>('/channels')
  const vapid = useApi<{ enabled: boolean; public_key: string | null }>('/channels/webpush/vapid-public-key')
  const [msg, setMsg] = useState<{ tone: 'info' | 'danger'; text: string } | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [confirmLogout, setConfirmLogout] = useState(false)

  async function run(key: string, fn: () => Promise<void>) {
    setBusy(key)
    setMsg(null)
    try {
      await fn()
    } catch (e) {
      setMsg({ tone: 'danger', text: (e as Error).message })
    } finally {
      setBusy(null)
    }
  }

  const toggleChannel = (c: Channel) =>
    run(`ch${c.id}`, async () => {
      const updated = await api<Channel>(`/channels/${c.id}`, { method: 'PATCH', json: { enabled: !c.enabled } })
      channels.setData((channels.data ?? []).map((x) => (x.id === c.id ? updated : x)))
    })

  const toggleNewMovie = () =>
    run('newmovie', async () => {
      me.setData(await api<Me>('/me', { method: 'PATCH', json: { new_movie_alert: !me.data?.new_movie_alert } }))
    })

  const test = () =>
    run('test', async () => {
      const r = await api<{ queued: number }>('/notifications/test', { method: 'POST' })
      setMsg({ tone: 'info', text: `켜 둔 채널 ${r.queued}곳으로 테스트 알림을 보냈어요. 몇 초 안에 도착해요.` })
    })

  const enablePush = () =>
    run('push', async () => {
      await subscribePush(vapid.data!.public_key!)
      await channels.reload()
      setMsg({ tone: 'info', text: '이 기기에서 웹 푸시를 받아요. 테스트 알림으로 확인해 보세요.' })
    })

  const logout = () => {
    if (!confirmLogout) return setConfirmLogout(true)
    return run('logout', async () => {
      await api('/auth/logout', { method: 'POST' }).catch(() => undefined)
      setToken(null)
      nav('/login', { replace: true })
    })
  }

  const support = pushSupport(!!vapid.data?.enabled && !!vapid.data.public_key)
  const hasPush = channels.data?.some((c) => c.kind === 'webpush') ?? false

  return (
    <>
      <ShellHeader title="설정" />
      {msg && <Banner tone={msg.tone}>{msg.text}</Banner>}

      <section className="group" aria-labelledby="g-channels">
        <h2 className="group__title" id="g-channels">
          알림 받을 곳
        </h2>
        {channels.data && channels.data.length === 0 && !(support === 'ok') && (
          <p className="group__foot">연결된 알림 채널이 없어요. 텔레그램 봇에서 /start를 보내면 텔레그램으로 받아요.</p>
        )}
        <ul className="group__list" hidden={!channels.data?.length && support !== 'ok'}>
          {channels.data?.map((c) => (
            <li className="group__row" key={c.id}>
              <Icon name={KIND[c.kind].icon} size={22} className="group__icon" />
              <span className="group__text">
                <span className="group__label">{c.label || KIND[c.kind].name}</span>
                <span className="group__sub">
                  {c.last_error ? `최근 실패: ${c.last_error}` : c.last_success_at ? `마지막 발송 ${ago(c.last_success_at)}` : '아직 보낸 알림 없음'}
                </span>
              </span>
              <Switch checked={c.enabled} label={`${c.label || KIND[c.kind].name} 알림`} disabled={busy === `ch${c.id}`} onChange={() => toggleChannel(c)} />
            </li>
          ))}
          {!hasPush && support === 'ok' && (
            <li className="group__row">
              <Icon name="globe" size={22} className="group__icon" />
              <span className="group__text">
                <span className="group__label">이 기기에서 웹 푸시 받기</span>
                <span className="group__sub">브라우저가 알림 권한을 물어봐요</span>
              </span>
              <button className="btn btn--small" onClick={enablePush} disabled={busy === 'push'}>
                켜기
              </button>
            </li>
          )}
        </ul>
        {support === 'ios-needs-install' && (
          <div className="howto">
            <p className="howto__title">아이폰에서 웹 푸시를 받으려면</p>
            <ol className="howto__steps">
              <li>
                Safari 아래쪽 <Icon name="share" size={18} className="howto__icon" label="공유" /> 버튼을 누르고
              </li>
              <li>'홈 화면에 추가'를 고른 뒤</li>
              <li>홈 화면에 생긴 아이콘으로 다시 열어 이 화면에서 켜세요.</li>
            </ol>
            <p className="howto__note">아이폰은 홈 화면에 추가한 앱에서만 웹 푸시를 받을 수 있어요(iOS 16.4 이상). 텔레그램 알림은 그대로 받아요.</p>
          </div>
        )}
        {support === 'server-off' && <p className="group__foot">웹 푸시는 서버에서 아직 켜지지 않았어요. 지금은 텔레그램으로 받아요.</p>}
        {support === 'unsupported' && !isIos() && <p className="group__foot">이 브라우저는 웹 푸시를 지원하지 않아요.</p>}
      </section>

      <section className="group" aria-labelledby="g-alerts">
        <h2 className="group__title" id="g-alerts">
          알림 종류
        </h2>
        <ul className="group__list">
          <li className="group__row">
            <span className="group__text">
              <span className="group__label">새 특별관 영화 알림</span>
              <span className="group__sub">CGV 특별관 목록에 새 영화가 오르면 알려요</span>
            </span>
            <Switch checked={!!me.data?.new_movie_alert} label="새 특별관 영화 알림" disabled={!me.data || busy === 'newmovie'} onChange={toggleNewMovie} />
          </li>
          <li className="group__row">
            <span className="group__text">
              <span className="group__label">테스트 알림</span>
              <span className="group__sub">켜 둔 모든 채널로 한 번 보내 봐요</span>
            </span>
            <button className="btn btn--small" onClick={test} disabled={busy === 'test'}>
              보내기
            </button>
          </li>
        </ul>
      </section>

      {me.data?.is_admin && (
        <section className="group" aria-labelledby="g-admin">
          <h2 className="group__title" id="g-admin">
            관리자
          </h2>
          <ul className="group__list">
            <li>
              <Link className="group__row group__row--link" to="/admin">
                <span className="group__text">
                  <span className="group__label">운영 지표</span>
                  <span className="group__sub">검증 기간에 매일 볼 요청·차단·카탈로그·알림 상태</span>
                </span>
                <Icon name="chevronRight" size={20} className="group__icon" />
              </Link>
            </li>
          </ul>
        </section>
      )}

      <section className="group" aria-labelledby="g-account">
        <h2 className="group__title" id="g-account">
          계정
        </h2>
        <ul className="group__list">
          <li className="group__row">
            <span className="group__text">
              <span className="group__label">{me.data?.display_name || '텔레그램 사용자'}</span>
              <span className="group__sub">텔레그램 ID {me.data?.telegram_user_id ?? '—'}</span>
            </span>
          </li>
          <li className="group__row">
            <button className="link-btn link-btn--danger" onClick={logout} disabled={busy === 'logout'}>
              {confirmLogout ? '정말 로그아웃하기' : '이 기기에서 로그아웃'}
            </button>
            {confirmLogout && (
              <span className="group__sub group__sub--inline">다시 들어오려면 텔레그램 봇에서 /link 코드를 받아야 해요.</span>
            )}
          </li>
        </ul>
      </section>
    </>
  )
}

function Switch({ checked, onChange, label, disabled }: { checked: boolean; onChange: () => void; label: string; disabled?: boolean }) {
  return (
    <label className="switch">
      <input type="checkbox" role="switch" checked={checked} onChange={onChange} disabled={disabled} aria-label={label} />
      <span className="switch__track" aria-hidden>
        <span className="switch__thumb" />
      </span>
      <span className="switch__state" aria-hidden>
        {checked ? '켬' : '끔'}
      </span>
    </label>
  )
}
