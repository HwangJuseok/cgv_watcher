import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useApi } from '../hooks'
import type { OpenGroup, Rule } from '../types'
import { clock, dayHeading } from '../format'
import { Banner, PageHeader } from '../components/Layout'
import { BandSkeleton, OpenBand } from '../components/OpenBand'

const FIRST = 3

// 지금 열린 회차: 규칙들의 열린 묶음을 모아 알아챈 시각별로 열림 띠를 쌓는다.
// 띠가 많으면 처음 3개만 보이고 나머지는 접는다(주황 띠가 벽이 되지 않게).
export function OpenNow() {
  const { data, error } = useApi<Rule[]>('/rules', 60_000)
  const [all, setAll] = useState(false)
  const groups = useMemo(() => {
    const seen = new Map<string, OpenGroup>()
    for (const r of data ?? []) for (const g of r.open) seen.set(`${g.movie_no}-${g.theater_code}-${g.scn_date}-${g.screen_type}`, g)
    // 알아챈 시각(분 단위) 최근순, 같은 때 알아챈 것은 날짜·시각 순
    return [...seen.values()].sort(
      (a, b) =>
        b.detected_at.slice(0, 16).localeCompare(a.detected_at.slice(0, 16)) ||
        a.scn_date.localeCompare(b.scn_date) ||
        (a.showtimes[0]?.start_tm ?? '').localeCompare(b.showtimes[0]?.start_tm ?? ''),
    )
  }, [data])
  const lastChecked = (data ?? []).map((r) => r.last_checked_at).filter(Boolean).sort().at(-1) ?? null
  const shown = all ? groups : groups.slice(0, FIRST)

  // 알아챈 시각별 머리글(같은 분이면 한 번만)
  const sections: [string, OpenGroup[]][] = []
  for (const g of shown) {
    const h = `${dayHeading(g.detected_at) === '오늘' ? '' : `${dayHeading(g.detected_at)} `}${clock(g.detected_at)}에 알아챈 회차`
    if (sections.at(-1)?.[0] !== h) sections.push([h, []])
    sections.at(-1)![1].push(g)
  }

  return (
    <>
      <PageHeader title="지금 열린 회차" back="/">
        <p className="page-head__sub">
          {data ? `열린 회차 ${groups.reduce((n, g) => n + g.showtimes.length, 0)}개 · ` : ''}마지막 확인 {clock(lastChecked)}
        </p>
      </PageHeader>
      {error && !data && <Banner tone="danger" icon="warning">{error}</Banner>}
      {!data && !error && <BandSkeleton count={3} />}
      {data && groups.length === 0 && (
        <div className="empty">
          <h2 className="empty__title">지금은 열린 회차가 없어요</h2>
          <p className="empty__text">열리면 켜 둔 채널로 바로 알려 드려요.</p>
          <Link className="btn" to="/">
            규칙 보기
          </Link>
        </div>
      )}
      {sections.map(([h, list]) => (
        <section key={h} aria-label={h}>
          <h2 className="bands__head">{h}</h2>
          <div className="bands">
            {list.map((g) => (
              <OpenBand
                key={`${g.movie_no}-${g.theater_code}-${g.scn_date}-${g.screen_type}`}
                url={g.booking_url}
                screenLabel={g.screen_label}
                date={g.scn_date}
                movie={g.movie_name}
                theater={g.theater_name}
                showtimes={g.showtimes}
              />
            ))}
          </div>
        </section>
      ))}
      {groups.length > FIRST && (
        <button className="btn btn--block bands__more" onClick={() => setAll(!all)} aria-expanded={all}>
          {all ? `처음 ${FIRST}줄만 보기` : `${groups.length - FIRST}줄 더 보기`}
        </button>
      )}
    </>
  )
}
