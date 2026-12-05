import { useEffect, useMemo, useRef, useState } from 'react'
import type { Day } from '../types'
import { dateLong } from '../format'

// 주간 예보 띠: 7일 단위 주를 가로로 넘긴다(scroll-snap). 모든 규칙에서 같은 요일 열에 맞는다.
// 규칙 목록은 모든 띠가 같은 주로 열리도록 initialWeek를 넘긴다(위아래 같은 날짜가 세로로 맞게).
// 칸 상태는 색 + 모양 + 글자: 열림(꽉 찬 칸 + "열림"), 아직(빗금 + "아직"), 대기(테두리), 감시 안 함(흐림), 지난 날(취소선).

const WEEK_LABELS = ['이번 주', '다음 주', '2주 뒤', '3주 뒤', '4주 뒤']

const SR_STATE: Record<Day['state'], string> = {
  open: '예매 열림',
  listed: '일정은 공개, 원하는 상영관은 아직',
  wait: '아직 일정 없음',
  unwatched: '감시하지 않는 날',
  past: '지난 날',
}

export function WeekStrip({
  days,
  selected,
  onSelect,
  justOpened = new Set<string>(),
  initialWeek,
}: {
  days: Day[]
  selected?: string | null
  onSelect?: (date: string) => void
  justOpened?: Set<string>
  initialWeek?: number
}) {
  const weeks = useMemo(() => {
    const out: Day[][] = []
    for (let i = 0; i < days.length; i += 7) out.push(days.slice(i, i + 7))
    return out
  }, [days])
  const firstOpenWeek = weeks.findIndex((w) => w.some((d) => d.state === 'open'))
  // 열린 날이 없으면 이번 주. 단 이번 주에 남은 날이 이틀 이하면 다음 주(지난 날만 가득한 띠를 피함)
  const todayWeek = (() => {
    const t = weeks.findIndex((w) => w.some((d) => d.today))
    if (t < 0) return 0
    const left = 7 - weeks[t].findIndex((d) => d.today)
    return left <= 2 && t + 1 < weeks.length ? t + 1 : t
  })()
  const start = initialWeek !== undefined ? Math.min(initialWeek, weeks.length - 1) : firstOpenWeek >= 0 ? firstOpenWeek : todayWeek
  const [active, setActive] = useState(Math.max(0, start))
  const scroller = useRef<HTMLDivElement>(null)

  // 처음 그릴 때 고른 주로 이동(애니메이션 없이)
  useEffect(() => {
    const el = scroller.current
    if (el) el.scrollTo({ left: el.clientWidth * active, behavior: 'instant' as ScrollBehavior })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function go(i: number) {
    setActive(i)
    const el = scroller.current
    if (el) el.scrollTo({ left: el.clientWidth * i, behavior: 'smooth' })
  }

  function onScroll() {
    const el = scroller.current
    if (!el) return
    const i = Math.round(el.scrollLeft / Math.max(1, el.clientWidth))
    if (i !== active) setActive(i)
  }

  return (
    <div className="strip">
      <div className="strip__weeks" role="group" aria-label="주 선택">
        {weeks.map((w, i) => {
          const n = w.filter((d) => d.state === 'open').length
          return (
            <button
              key={w[0].date}
              aria-pressed={i === active}
              className="strip__week"
              onClick={() => go(i)}
            >
              {WEEK_LABELS[i] ?? `${i}주 뒤`}
              {n > 0 && (
                <span className="strip__week-count">
                  <span className="visually-hidden">열린 날 </span>
                  {n}
                </span>
              )}
            </button>
          )
        })}
      </div>
      <div className="strip__scroller" ref={scroller} onScroll={onScroll}>
        {weeks.map((w, i) => (
          <div className="strip__week-panel" key={w[0].date} aria-hidden={i !== active} inert={i !== active}>
            <ol className="strip__grid">
              {w.map((d) => {
                const n = Number(d.date.slice(6, 8))
                const clickable = d.state === 'open' && onSelect
                const cls = [
                  'day',
                  `day--${d.state}`,
                  d.today ? 'day--today' : '',
                  selected === d.date ? 'day--selected' : '',
                  justOpened.has(d.date) ? 'day--just-opened' : '',
                ].join(' ')
                const sr = `${dateLong(d.date)}${d.today ? ', 오늘' : ''}, ${SR_STATE[d.state]}${
                  d.state === 'open' ? `, 회차 ${d.open_count}개` : ''
                }`
                const inner = (
                  <>
                    <span className="day__label" aria-hidden>
                      <span className="day__weekday">{d.weekday}</span>
                      <span className="day__num">{n}</span>
                    </span>
                    <span className="day__cell" aria-hidden>
                      {d.state === 'open' && <span className="day__fill" />}
                      <span className="day__text">{d.state === 'open' ? '열림' : d.state === 'listed' ? '아직' : ''}</span>
                    </span>
                  </>
                )
                return (
                  <li key={d.date}>
                    {clickable ? (
                      <button className={cls} aria-label={sr} aria-pressed={selected === d.date} onClick={() => onSelect(d.date)}>
                        {inner}
                      </button>
                    ) : (
                      <span className={cls} aria-label={sr} role="img">
                        {inner}
                      </span>
                    )}
                  </li>
                )
              })}
            </ol>
          </div>
        ))}
      </div>
    </div>
  )
}
