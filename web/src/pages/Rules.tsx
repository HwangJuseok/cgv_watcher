import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useApi } from '../hooks'
import type { Day, Rule } from '../types'
import { ago, clock } from '../format'
import { Banner, ShellHeader } from '../components/Layout'
import { Icon } from '../components/Icon'
import { StatusMark } from '../components/StatusMark'
import { TimeList } from '../components/TimeList'
import { WeekStrip } from '../components/WeekStrip'

const ORDER: Record<Rule['state'], number> = { partial_open: 0, blocked: 1, needs_review: 2, watching: 3, paused: 4, expired: 5 }

// 규칙 목록: 열린 규칙이 위, 규칙마다 주간 예보 띠. 1분마다 새로고침(화면이 보일 때만).
export function Rules() {
  const { data, error, loading } = useApi<Rule[]>('/rules', 60_000)
  const loc = useLocation()
  // 규칙 저장·중지·삭제 뒤 돌아왔을 때 한 줄 확인(새로고침하면 사라지게 기록에서 지운다)
  const [flash] = useState<string | null>((loc.state as { flash?: string } | null)?.flash ?? null)
  useEffect(() => {
    if (flash) window.history.replaceState({ ...window.history.state, usr: null }, '')
  }, [flash])
  const week = useMemo(() => sharedWeek(data ?? []), [data])
  const rules = useMemo(() => [...(data ?? [])].sort((a, b) => ORDER[a.state] - ORDER[b.state] || b.id - a.id), [data])
  const openRules = rules.filter((r) => r.state === 'partial_open')
  const lastChecked = rules.map((r) => r.last_checked_at).filter(Boolean).sort().at(-1) ?? null
  const blocked = rules.find((r) => r.state === 'blocked')

  return (
    <>
      <ShellHeader
        title="감시 규칙"
        action={
          <Link className="shell__action" to="/rules/new">
            <Icon name="plus" size={22} />
            규칙 만들기
          </Link>
        }
      >
        {openRules.length > 0 ? (
          <Link className="shell__summary" to="/open">
            <span>
              <b>{openRules.length}개 규칙</b>에서 예매가 열렸어요
              <small>
                마지막 확인 {clock(lastChecked)} · 규칙 {rules.length}개
              </small>
            </span>
            <Icon name="chevronRight" size={22} />
          </Link>
        ) : (
          <p className="shell__summary shell__summary--quiet">
            <span>
              아직 열린 회차가 없어요
              <small>{lastChecked ? `마지막 확인 ${ago(lastChecked)}` : '첫 확인을 기다리는 중'}</small>
            </span>
          </p>
        )}
      </ShellHeader>

      {flash && <Banner>{flash}</Banner>}
      {blocked && (
        <Banner tone="danger" icon="warning">
          CGV가 요청을 막고 있어 잠시 확인을 멈췄어요.{blocked.blocked_until && ` ${clock(blocked.blocked_until)}에 다시 확인해요.`}
        </Banner>
      )}
      {error && !data && <Banner tone="danger" icon="warning">{error}</Banner>}

      {loading && !data ? (
        <RuleSkeleton />
      ) : rules.length === 0 ? (
        <EmptyRules />
      ) : (
        <ul className="rules">
          {rules.map((r) => (
            <RuleRow key={r.id} rule={r} week={week} />
          ))}
        </ul>
      )}
    </>
  )
}

/** 모든 규칙 띠가 함께 여는 주: 어느 규칙이든 열린 날이 있는 가장 이른 주. 없으면 이번 주,
 *  단 이번 주에 남은 날이 이틀 이하면 다음 주(토요일에 지난 날만 가득한 띠를 피함). */
function sharedWeek(rules: Rule[]): number {
  const weekOf = (days: Day[], pred: (d: Day) => boolean) => {
    const i = days.findIndex(pred)
    return i < 0 ? Infinity : Math.floor(i / 7)
  }
  const live = rules.filter((r) => r.state !== 'expired' && r.state !== 'paused' && r.days.length)
  const open = Math.min(...live.map((r) => weekOf(r.days, (d) => d.state === 'open')))
  if (open !== Infinity) return open
  const days = live[0]?.days ?? []
  const t = days.findIndex((d) => d.today)
  if (t < 0) return 0
  const left = 7 - (t % 7)
  return Math.floor(t / 7) + (left <= 2 && days.length > (Math.floor(t / 7) + 1) * 7 ? 1 : 0)
}

function RuleRow({ rule, week }: { rule: Rule; week: number }) {
  const [selected, setSelected] = useState<string | null>(null)
  const justOpened = useJustOpened(rule)
  const title = rule.movie_mode === 'all_new' ? '새로 등록되는 특별관 영화 전부' : rule.movie_names.join(', ')
  const time =
    rule.time_from || rule.time_to
      ? ` · ${rule.time_from ? `${rule.time_from.slice(0, 2)}:${rule.time_from.slice(2)} 이후` : ''}${rule.time_to ? ` ${rule.time_to.slice(0, 2)}:${rule.time_to.slice(2)} 이전` : ''}`
      : ''
  const groups = selected ? rule.open.filter((g) => g.scn_date === selected) : rule.open
  const multi = new Set(rule.open.map((g) => `${g.movie_no}-${g.theater_code}-${g.screen_type}`)).size > 1
  const dim = rule.state === 'expired' || rule.state === 'paused'

  return (
    <li className={`rule${dim ? ' rule--dim' : ''}`}>
      <Link className="rule__head" to={`/rules/${rule.id}`} aria-label={`${title} 규칙 고치기`}>
        <h2 className={`rule__title${rule.state === 'expired' ? ' rule__title--struck' : ''}`}>{title}</h2>
        <StatusMark rule={rule} />
        <Icon name="chevronRight" size={20} className="rule__chev" />
      </Link>
      <p className="rule__meta">
        {rule.theater_names.join(', ')} · {rule.screen_type_labels.join('·')} · {rule.date_desc}
        {time}
      </p>
      {!dim && rule.state !== 'blocked' && <p className="rule__checked">{rule.last_checked_at ? `확인 ${ago(rule.last_checked_at)}` : '첫 확인을 기다리는 중'}</p>}
      {rule.expired_reason && <p className="rule__note">{rule.expired_reason}</p>}
      {rule.warnings.map((w) => (
        <p className="rule__warn" key={w.message}>
          <Icon name="question" size={16} />
          {w.message}
        </p>
      ))}
      {!dim && rule.days.length > 0 && (
        <WeekStrip
          days={rule.days}
          selected={selected}
          onSelect={(d) => setSelected(selected === d ? null : d)}
          justOpened={justOpened}
          initialWeek={week}
        />
      )}
      {!dim && rule.open.length > 0 && <TimeList key={selected ?? 'all'} groups={groups} showWhere={multi} expandAll={!!selected} />}
    </li>
  )
}

/** 새로 열린 날(이번 방문 중 새로 열렸거나, 15분 안에 감지된 날)만 차오르는 동작을 한 번 보여 준다. */
function useJustOpened(rule: Rule): Set<string> {
  const prev = useRef<Set<string> | null>(null)
  const [fresh, setFresh] = useState<Set<string>>(new Set())
  useEffect(() => {
    const open = new Set(rule.days.filter((d) => d.state === 'open').map((d) => d.date))
    let next: Set<string>
    if (prev.current === null) {
      const recent = Date.now() - 15 * 60_000
      next = new Set(rule.open.filter((g) => new Date(g.detected_at).getTime() > recent).map((g) => g.scn_date))
    } else {
      next = new Set([...open].filter((d) => !prev.current!.has(d)))
    }
    prev.current = open
    if (next.size) setFresh(next)
  }, [rule])
  return fresh
}

function EmptyRules() {
  const sample = Array.from({ length: 7 }, (_, i) => i)
  return (
    <div className="empty">
      <h2 className="empty__title">아직 감시 규칙이 없어요</h2>
      <p className="empty__text">영화·극장·상영관·날짜를 고르면, 예매가 열린 날이 이렇게 칠해져요.</p>
      <ol className="strip__grid strip__grid--sample" aria-hidden>
        {sample.map((i) => (
          <li key={i}>
            <span className={`day ${i === 3 || i === 4 ? 'day--open' : i > 4 ? 'day--listed' : 'day--wait'}`}>
              <span className="day__cell">
                {(i === 3 || i === 4) && <span className="day__fill" />}
                <span className="day__text">{i === 3 || i === 4 ? '열림' : i > 4 ? '아직' : ''}</span>
              </span>
            </span>
          </li>
        ))}
      </ol>
      <Link className="btn btn--primary" to="/rules/new">
        <Icon name="plus" size={20} />
        규칙 만들기
      </Link>
    </div>
  )
}

function RuleSkeleton() {
  return (
    <div className="skeleton" aria-busy="true" aria-label="규칙을 불러오는 중">
      {[0, 1].map((i) => (
        <div className="skeleton__rule" key={i}>
          <span className="skeleton__line skeleton__line--title" />
          <span className="skeleton__line" />
          <span className="skeleton__strip" />
        </div>
      ))}
    </div>
  )
}
