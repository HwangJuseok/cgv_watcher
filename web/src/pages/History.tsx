import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { useApi } from '../hooks'
import type { Delivery, HistoryItem, Showtime } from '../types'
import { clock, dayHeading, kstDayKey } from '../format'
import { Banner, ShellHeader } from '../components/Layout'
import { BandSkeleton, OpenBand } from '../components/OpenBand'

const CHANNEL: Record<Delivery['channel_kind'], string> = { telegram: '텔레그램', webpush: '웹 푸시', apns: 'iOS' }
const STATUS: Record<Delivery['status'], string> = { sent: '보냄', pending: '보내는 중', failed: '실패', skipped: '보내지 않음' }

// 알림 내역: 열림 사건(예매 오픈·회차 추가)은 지난 띠(주황 바탕 없음), 나머지는 일반 행.
// 채널별 발송 상태를 글자로, 실패하면 이유를 그 아래에 그대로 보여 준다(터치 기기에서도 보이게).
export function History() {
  const { data, error, setData } = useApi<HistoryItem[]>('/notifications?limit=50', 120_000)
  const [more, setMore] = useState<'idle' | 'loading' | 'done' | 'error'>('idle')

  async function loadMore() {
    if (!data?.length) return
    setMore('loading')
    try {
      const older = await api<HistoryItem[]>(`/notifications?limit=50&before=${data[data.length - 1].event_id}`)
      setData([...data, ...older])
      setMore(older.length < 50 ? 'done' : 'idle')
    } catch {
      setMore('error')
    }
  }

  // 한국 날짜로 묶는다(시각 문자열 형식이 섞여도 순서가 깨지지 않게 실제 시각으로 정렬)
  const groups = new Map<string, HistoryItem[]>()
  const sorted = [...(data ?? [])].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
  for (const it of sorted) {
    const k = kstDayKey(it.created_at)
    groups.set(k, [...(groups.get(k) ?? []), it])
  }

  return (
    <>
      <ShellHeader title="알림 내역" />
      {error && !data && <Banner tone="danger" icon="warning">{error}</Banner>}
      {!data && !error && <BandSkeleton count={3} />}
      {data && data.length === 0 && (
        <div className="empty">
          <h2 className="empty__title">아직 받은 알림이 없어요</h2>
          <p className="empty__text">예매가 열리면 여기에 차례로 쌓여요. 설정에서 테스트 알림을 보내 볼 수 있어요.</p>
        </div>
      )}
      {[...groups].map(([k, items]) => {
        const h = dayHeading(items[0].created_at)
        return (
          <section className="history" key={k} aria-label={h}>
            <h2 className="history__day">{h}</h2>
            {items.map((it) => (
              <HistoryEntry key={it.event_id} it={it} />
            ))}
          </section>
        )
      })}
      {data && data.length >= 50 && more !== 'done' && (
        <button className="btn btn--block history__more" onClick={loadMore} disabled={more === 'loading'}>
          {more === 'loading' ? '불러오는 중…' : more === 'error' ? '못 불러왔어요 · 다시 시도' : '이전 알림 더 보기'}
        </button>
      )}
    </>
  )
}

function HistoryEntry({ it }: { it: HistoryItem }) {
  const deliveries = <Deliveries list={it.deliveries} at={it.created_at} />
  if ((it.kind === 'opened' || it.kind === 'new_showtime') && it.scn_date) {
    const shows = (it.detail?.showtimes ?? (it.payload.showtimes as Showtime[] | undefined) ?? []) as Showtime[]
    const head =
      it.kind === 'new_showtime' ? '회차 추가' : it.detail?.already_open || it.payload.initial ? '이미 열려 있던 회차' : '예매 오픈'
    return (
      <div className="history__item">
        <OpenBand
          tone="past"
          url={it.booking_url}
          screenLabel={`${head} · ${it.screen_label ?? ''}`}
          date={it.scn_date}
          movie={it.movie_name ?? ''}
          theater={it.theater_name ?? ''}
          showtimes={shows}
        />
        {deliveries}
      </div>
    )
  }
  const p = it.payload as Record<string, string | string[]>
  const [title, sub] =
    it.kind === 'new_movie'
      ? [`새 특별관 영화: ${it.movie_name ?? p.movie_name}`, `CGV 특별관 목록에 등록됨 · ${(p.screen_types as string[] | undefined)?.join(', ') ?? ''}`]
      : it.kind === 'rule_expired'
        ? [`규칙 만료: ${p.summary ?? ''}`, String(p.reason ?? '')]
        : ['테스트 알림', '이 채널로 알림이 잘 도착하는지 확인했어요']
  return (
    <div className="history__item history__item--plain">
      <p className="history__title">{title}</p>
      <p className="history__sub">{sub}</p>
      {deliveries}
    </div>
  )
}

function Deliveries({ list, at }: { list: Delivery[]; at: string }) {
  const failed = list.filter((d) => d.status === 'failed' && d.last_error)
  return (
    <div className="deliveries">
      <p className="deliveries__line">
        <span>{clock(at)}</span>
        {list.map((d) => (
          <span key={d.id} className={`delivery delivery--${d.status}`}>
            {CHANNEL[d.channel_kind]} {STATUS[d.status]}
            {d.status === 'failed' && d.attempts > 1 ? ` (${d.attempts}회 시도)` : ''}
          </span>
        ))}
      </p>
      {failed.map((d) => (
        <p key={d.id} className="deliveries__why">
          {CHANNEL[d.channel_kind]} 실패 이유: {d.last_error}
        </p>
      ))}
      {failed.length > 0 && (
        <Link className="link-btn deliveries__fix" to="/settings">
          설정에서 테스트 알림 보내기
        </Link>
      )}
    </div>
  )
}
