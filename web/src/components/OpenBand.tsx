import type { Showtime } from '../types'
import { dateShort, dawnOf, hhmm, isNextDay } from '../format'
import { Icon } from './Icon'

// 열림 띠(공항 안내 띠 규율): 열림 전용 주황, 대표 시각이 화면에서 가장 큰 글자. 띠 전체가 CGV로 가는 링크.
// tone='past'(알림 내역)는 주황 바탕 없이 시각만 주황 글자로 — "주황 바탕 = 지금 열린 회차" 규칙을 지킨다.
// 심야 회차(CGV 2405 = 다음날 00:05)는 상영표 날짜(띠 머리)와 실제 날짜('17일 새벽')를 둘 다 글자로 쓴다.
// 표기는 모든 화면에서 '00:05 17일 새벽' 한 가지.
export function OpenBand({
  url,
  screenLabel,
  date,
  movie,
  theater,
  showtimes,
  tone = 'live',
}: {
  url: string | null
  screenLabel: string
  date: string
  movie: string
  theater: string
  showtimes: Showtime[]
  tone?: 'live' | 'past'
}) {
  const [first, ...rest] = showtimes
  const night = !!first && isNextDay(first.start_tm)
  const body = (
    <>
      <span className="band__time">
        {first ? hhmm(first.start_tm) : '—'}
        {night && <span className="next-day">{dawnOf(date)}</span>}
      </span>
      <span className="band__what">
        <span className="band__title">
          {screenLabel} · {dateShort(date)}
        </span>
        <span className="band__sub">
          {movie} · {theater}
        </span>
      </span>
      {url && <Icon name="arrowRight" size={28} className="band__arrow" />}
    </>
  )
  const label = `${movie} ${theater} ${screenLabel} ${dateShort(date)} ${first ? hhmm(first.start_tm) : ''}${night ? ` ${dawnOf(date)}` : ''} CGV 열기`
  const cls = `band${tone === 'past' ? ' band--past' : ''}`
  return (
    <div className="band-wrap">
      {url ? (
        <a className={cls} href={url} target="_blank" rel="noreferrer" aria-label={label}>
          {body}
        </a>
      ) : (
        <div className={cls}>{body}</div>
      )}
      {rest.length > 0 && (
        <p className="band__more">
          같은 날 {rest.map((s) => hhmm(s.start_tm) + (isNextDay(s.start_tm) ? ` ${dawnOf(date)}` : '')).join(' · ')}
        </p>
      )}
    </div>
  )
}

/** 불러오는 중: 띠 모양 자리 표시 */
export function BandSkeleton({ count = 2 }: { count?: number }) {
  return (
    <div className="skeleton" aria-busy="true" aria-label="불러오는 중">
      {Array.from({ length: count }, (_, i) => (
        <span className="skeleton__band" key={i} />
      ))}
    </div>
  )
}
