import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { useApi } from '../hooks'
import type { DateCond, Day, Movie, Region, Rule, ScreenType, Theater } from '../types'
import { dateShort, ymd } from '../format'
import { next21, previewDays, todayKst, weekdayIndex } from '../dates'
import { Banner, PageHeader } from '../components/Layout'
import { Icon } from '../components/Icon'
import { WeekStrip } from '../components/WeekStrip'

// 규칙 만들기·고치기: 영화 → 극장 → 상영관 → 날짜 → 시간대·알림 방식 → 확인. 수정은 확인 단계부터 연다.
// 새 규칙은 입력 중인 내용을 sessionStorage에 두어, 다른 탭에 다녀오거나 앱을 바꿔도 이어서 쓸 수 있다.

const STEPS = ['영화', '극장', '상영관', '날짜', '시간·알림', '확인'] as const
const WEEKDAYS = ['월', '화', '수', '목', '금', '토', '일']
const TIME_PRESETS = [null, '1200', '1500', '1800', '2000'] as const
const DATE_KINDS: { kind: DateCond['kind']; label: string }[] = [
  { kind: 'all', label: '오늘 이후 전부' },
  { kind: 'weekends', label: '주말만' },
  { kind: 'weekdays', label: '요일' },
  { kind: 'dates', label: '날짜 고르기' },
  { kind: 'range', label: '기간' },
]

interface Draft {
  movieMode: 'list' | 'all_new'
  movies: Map<string, string> // 코드 → 이름
  theaters: Map<string, string>
  screens: Set<string>
  date: DateCond
  timeFrom: string | null
  timeTo: string | null // 웹·봇에서는 새로 만들지 않지만, 이관된 규칙의 값은 그대로 지킨다
  notify: 'once' | 'every'
}

const DRAFT_KEY = 'cgvw.newRuleDraft'

function loadDraft(): { draft: Draft; step: number } | null {
  try {
    const raw = sessionStorage.getItem(DRAFT_KEY)
    if (!raw) return null
    const j = JSON.parse(raw)
    return {
      step: j.step,
      draft: { ...j.draft, movies: new Map(j.draft.movies), theaters: new Map(j.draft.theaters), screens: new Set(j.draft.screens) },
    }
  } catch {
    return null
  }
}

function storeDraft(draft: Draft, step: number) {
  try {
    sessionStorage.setItem(
      DRAFT_KEY,
      JSON.stringify({ step, draft: { ...draft, movies: [...draft.movies], theaters: [...draft.theaters], screens: [...draft.screens] } }),
    )
  } catch {
    /* 저장 못 해도 입력은 계속된다 */
  }
}

function clearDraft() {
  try {
    sessionStorage.removeItem(DRAFT_KEY)
  } catch {
    /* 무시 */
  }
}

const hm = (t: string) => `${t.slice(0, 2)}:${t.slice(2, 4)}`

const empty = (): Draft => ({
  movieMode: 'list',
  movies: new Map(),
  theaters: new Map(),
  screens: new Set(),
  date: { kind: 'all' },
  timeFrom: null,
  timeTo: null,
  notify: 'once',
})

export function RuleEditor() {
  const { id } = useParams()
  const editing = id !== undefined
  const nav = useNavigate()
  const existing = useApi<Rule>(editing ? `/rules/${id}` : null)
  const [saved] = useState(() => (editing ? null : loadDraft()))
  const [draft, setDraft] = useState<Draft>(() => saved?.draft ?? empty())
  const [step, setStep] = useState(editing ? 5 : (saved?.step ?? 0))
  const loaded = !editing || !!existing.data
  const [resumed, setResumed] = useState(!!saved && (saved.step > 0 || saved.draft.movies.size > 0 || saved.draft.movieMode === 'all_new'))

  useEffect(() => {
    if (!editing) storeDraft(draft, step)
  }, [editing, draft, step])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)

  useEffect(() => {
    const r = existing.data
    if (!r) return
    setDraft({
      movieMode: r.movie_mode,
      movies: new Map(r.movies.map((m, i) => [m, r.movie_names[i] ?? m])),
      theaters: new Map(r.theaters.map((t, i) => [t, r.theater_names[i] ?? t])),
      screens: new Set(r.screen_types),
      date: r.date_cond,
      timeFrom: r.time_from,
      timeTo: r.time_to,
      notify: r.notify_mode,
    })
  }, [existing.data])

  const canNext = [
    draft.movieMode === 'all_new' || draft.movies.size > 0,
    draft.theaters.size > 0,
    draft.screens.size > 0,
    dateValid(draft.date),
    true,
    true,
  ][step]

  async function save() {
    setBusy(true)
    setError(null)
    const body = {
      movie_mode: draft.movieMode,
      movies: draft.movieMode === 'all_new' ? [] : [...draft.movies.keys()],
      theaters: [...draft.theaters.keys()],
      screen_types: [...draft.screens],
      date_cond: draft.date,
      time_from: draft.timeFrom,
      time_to: draft.timeTo,
      notify_mode: draft.notify,
    }
    try {
      if (editing) await api(`/rules/${id}`, { method: 'PATCH', json: body })
      else await api('/rules', { method: 'POST', json: body })
      clearDraft()
      nav('/', { replace: true, state: { flash: editing ? '고친 내용을 저장했어요.' : '규칙을 만들었어요. 몇 분 안에 첫 확인을 해요.' } })
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function setPaused(paused: boolean) {
    setBusy(true)
    try {
      await api(`/rules/${id}`, { method: 'PATCH', json: { status: paused ? 'paused' : 'active' } })
      nav('/', { replace: true, state: { flash: paused ? '감시를 잠시 멈췄어요.' : '감시를 다시 시작했어요.' } })
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (!confirmDelete) return setConfirmDelete(true)
    setBusy(true)
    try {
      await api(`/rules/${id}`, { method: 'DELETE' })
      nav('/', { replace: true, state: { flash: '규칙을 삭제했어요.' } })
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }

  return (
    <div className="editor">
      <PageHeader title={editing ? '규칙 고치기' : '규칙 만들기'} back="/">
        <ol className="steps" aria-label="단계">
          {STEPS.map((s, i) => (
            <li key={s} className={`steps__item${i === step ? ' steps__item--now' : ''}${i < step ? ' steps__item--done' : ''}`} aria-current={i === step ? 'step' : undefined}>
              <span className="visually-hidden">{i + 1}단계 </span>
              {s}
            </li>
          ))}
        </ol>
      </PageHeader>

      {existing.error && <Banner tone="danger" icon="warning">{existing.error}</Banner>}
      {resumed && (
        <p className="resume">
          <span>쓰던 규칙을 이어서 보여 드려요.</span>
          <button
            className="link-btn"
            onClick={() => {
              clearDraft()
              setDraft(empty())
              setStep(0)
              setResumed(false)
            }}
          >
            처음부터
          </button>
        </p>
      )}

      <section className="editor__body" aria-label={STEPS[step]}>
        {step === 0 && <MovieStep draft={draft} setDraft={setDraft} />}
        {step === 1 && <TheaterStep draft={draft} setDraft={setDraft} />}
        {step === 2 && <ScreenStep draft={draft} setDraft={setDraft} />}
        {step === 3 && <DateStep draft={draft} setDraft={setDraft} />}
        {step === 4 && <TimeStep draft={draft} setDraft={setDraft} />}
        {step === 5 && (loaded ? (
            <Summary
              draft={draft}
              goto={setStep}
              ruleDays={existing.data && JSON.stringify(existing.data.date_cond) === JSON.stringify(draft.date) ? existing.data.days : undefined}
            />
          ) : <p className="list-note">규칙을 불러오는 중…</p>)}
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        {step === 5 && editing && existing.data && (
          <div className="editor__danger">
            {existing.data.status === 'paused' ? (
              <button className="btn" onClick={() => setPaused(false)} disabled={busy}>
                <Icon name="play" size={18} />
                감시 다시 시작
              </button>
            ) : (
              <button className="btn" onClick={() => setPaused(true)} disabled={busy}>
                <Icon name="pause" size={18} />
                일시 중지
              </button>
            )}
            <button className="btn btn--danger" onClick={remove} disabled={busy}>
              <Icon name="trash" size={18} />
              {confirmDelete ? '정말 삭제하기' : '규칙 삭제'}
            </button>
          </div>
        )}
      </section>

      <div className="actionbar">
        {step > 0 && !editing && (
          <button className="btn" onClick={() => setStep(step - 1)}>
            이전
          </button>
        )}
        {step < 5 && editing ? (
          <button className="btn btn--primary btn--grow" disabled={!canNext} onClick={() => setStep(5)}>
            확인으로 돌아가기
          </button>
        ) : step < 5 ? (
          <button className="btn btn--primary btn--grow" disabled={!canNext} onClick={() => setStep(step + 1)}>
            다음 · {STEPS[step + 1]}
          </button>
        ) : (
          <button className="btn btn--primary btn--grow" disabled={busy || !loaded} onClick={save}>
            {busy ? '저장하는 중…' : editing ? '고친 내용 저장' : '이 규칙으로 감시 시작'}
          </button>
        )}
      </div>
    </div>
  )
}

type StepProps = { draft: Draft; setDraft: (f: (d: Draft) => Draft) => void }

function toggleMap(m: Map<string, string>, k: string, v: string) {
  const n = new Map(m)
  if (n.has(k)) n.delete(k)
  else n.set(k, v)
  return n
}

function useDebounced(v: string, ms = 250) {
  const [d, setD] = useState(v)
  useEffect(() => {
    const t = setTimeout(() => setD(v), ms)
    return () => clearTimeout(t)
  }, [v, ms])
  return d
}

function SearchBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <label className="search">
      <Icon name="search" size={20} />
      <span className="visually-hidden">{placeholder}</span>
      <input type="search" value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} enterKeyHint="search" />
    </label>
  )
}

function Chips({ items, onRemove }: { items: [string, string][]; onRemove: (k: string) => void }) {
  if (!items.length) return null
  return (
    <ul className="chips" aria-label="고른 항목">
      {items.map(([k, v]) => (
        <li key={k}>
          <button className="chip chip--on" onClick={() => onRemove(k)} aria-label={`${v} 빼기`}>
            {v}
            <Icon name="close" size={16} />
          </button>
        </li>
      ))}
    </ul>
  )
}

function CheckRow({ checked, onChange, title, sub }: { checked: boolean; onChange: () => void; title: string; sub?: string }) {
  return (
    <li>
      <label className={`check${checked ? ' check--on' : ''}`}>
        <input type="checkbox" checked={checked} onChange={onChange} />
        <span className="check__box" aria-hidden>
          {checked && <Icon name="check" size={18} />}
        </span>
        <span className="check__text">
          <span className="check__title">{title}</span>
          {sub && <span className="check__sub">{sub}</span>}
        </span>
      </label>
    </li>
  )
}

function MovieStep({ draft, setDraft }: StepProps) {
  const [q, setQ] = useState('')
  const dq = useDebounced(q)
  const { data, loading } = useApi<Movie[]>(`/catalog/movies${dq ? `?q=${encodeURIComponent(dq)}` : ''}`)
  const types = useApi<ScreenType[]>('/catalog/screen-types')
  const labelOf = (c: string) => types.data?.find((t) => t.code === c)?.label ?? c
  return (
    <>
      <h2 className="step-title">어떤 영화를 볼까요?</h2>
      <ul className="checklist">
        <CheckRow
          checked={draft.movieMode === 'all_new'}
          onChange={() => setDraft((d) => ({ ...d, movieMode: d.movieMode === 'all_new' ? 'list' : 'all_new' }))}
          title="새로 등록되는 특별관 영화 전부"
          sub="앞으로 CGV 특별관 목록에 새로 오르는 영화를 모두 지켜봐요"
        />
      </ul>
      {draft.movieMode === 'list' && (
        <>
          <Chips items={[...draft.movies]} onRemove={(k) => setDraft((d) => ({ ...d, movies: toggleMap(d.movies, k, '') }))} />
          <SearchBox value={q} onChange={setQ} placeholder="영화 이름 검색" />
          <p className="list-note">예매율 순 · CGV 상영 목록</p>
          {loading && !data ? (
            <p className="list-note">불러오는 중…</p>
          ) : data && data.length === 0 ? (
            <p className="list-note">'{dq}'와 맞는 상영 중인 영화가 없어요.</p>
          ) : (
            <ul className="checklist">
              {data?.map((m) => (
                <CheckRow
                  key={m.movie_no}
                  checked={draft.movies.has(m.movie_no)}
                  onChange={() => setDraft((d) => ({ ...d, movies: toggleMap(d.movies, m.movie_no, m.name) }))}
                  title={m.name}
                  sub={m.special_types.length ? m.special_types.map(labelOf).join(' · ') : undefined}
                />
              ))}
            </ul>
          )}
        </>
      )}
    </>
  )
}

function TheaterStep({ draft, setDraft }: StepProps) {
  const regions = useApi<Region[]>('/catalog/regions')
  const [region, setRegion] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const dq = useDebounced(q)
  const regionCode = region ?? regions.data?.[0]?.code ?? null
  const path = dq ? `/catalog/theaters?q=${encodeURIComponent(dq)}` : regionCode ? `/catalog/theaters?region=${regionCode}` : null
  const theaters = useApi<Theater[]>(path)
  return (
    <>
      <h2 className="step-title">어느 극장에서 볼까요?</h2>
      <Chips items={[...draft.theaters]} onRemove={(k) => setDraft((d) => ({ ...d, theaters: toggleMap(d.theaters, k, '') }))} />
      <SearchBox value={q} onChange={setQ} placeholder="극장 이름 검색" />
      {!dq && (
        <div className="segmented segmented--scroll" role="tablist" aria-label="지역">
          {regions.data?.map((r) => (
            <button key={r.code} role="tab" aria-selected={r.code === regionCode} className="segmented__item" onClick={() => setRegion(r.code)}>
              {r.name}
              <span className="segmented__count">{r.theaters}</span>
            </button>
          ))}
        </div>
      )}
      <ul className="checklist checklist--grid">
        {theaters.data?.map((t) => (
          <CheckRow
            key={t.code}
            checked={draft.theaters.has(t.code)}
            onChange={() => setDraft((d) => ({ ...d, theaters: toggleMap(d.theaters, t.code, t.name) }))}
            title={t.name}
            sub={dq && t.region ? t.region : undefined}
          />
        ))}
      </ul>
      {dq && theaters.data?.length === 0 && <p className="list-note">'{dq}'와 맞는 극장이 없어요.</p>}
    </>
  )
}

function ScreenStep({ draft, setDraft }: StepProps) {
  const { data } = useApi<ScreenType[]>('/catalog/screen-types')
  const special = data?.filter((s) => s.special) ?? []
  const standard = data?.filter((s) => !s.special) ?? []
  const toggle = (c: string) =>
    setDraft((d) => {
      const n = new Set(d.screens)
      if (n.has(c)) n.delete(c)
      else n.add(c)
      return { ...d, screens: n }
    })
  return (
    <>
      <h2 className="step-title">어떤 상영관을 원하세요?</h2>
      <p className="list-note">여러 개 고를 수 있어요. 고른 상영관 중 하나라도 열리면 알려 드려요.</p>
      <ul className="checklist checklist--grid">
        {[...special, ...standard].map((s) => (
          <CheckRow key={s.code} checked={draft.screens.has(s.code)} onChange={() => toggle(s.code)} title={s.label} sub={s.verified ? undefined : '아직 확인 덜 된 상영관 · 알림이 틀릴 수 있어요'} />
        ))}
      </ul>
    </>
  )
}

function DateStep({ draft, setDraft }: StepProps) {
  const c = draft.date
  const set = (date: DateCond) => setDraft((d) => ({ ...d, date }))
  const days = next21()
  const today = ymd(todayKst())
  return (
    <>
      <h2 className="step-title">언제 볼 수 있어요?</h2>
      <div className="segmented segmented--wrap" role="radiogroup" aria-label="날짜 조건">
        {DATE_KINDS.map((k) => (
          <button
            key={k.kind}
            role="radio"
            aria-checked={c.kind === k.kind}
            className="segmented__item"
            onClick={() =>
              set(
                k.kind === 'weekdays'
                  ? { kind: 'weekdays', weekdays: c.weekdays ?? [] }
                  : k.kind === 'dates'
                    ? { kind: 'dates', dates: c.dates ?? [] }
                    : k.kind === 'range'
                      ? { kind: 'range', start: c.start ?? today, end: c.end ?? ymd(days[6]) }
                      : { kind: k.kind },
              )
            }
          >
            {k.label}
          </button>
        ))}
      </div>

      {c.kind === 'weekdays' && (
        <div className="weekday-pick" role="group" aria-label="요일">
          {WEEKDAYS.map((w, i) => {
            const on = c.weekdays?.includes(i)
            return (
              <button
                key={w}
                className={`pick${on ? ' pick--on' : ''}`}
                aria-pressed={on}
                onClick={() => set({ kind: 'weekdays', weekdays: on ? c.weekdays!.filter((x) => x !== i) : [...(c.weekdays ?? []), i].sort() })}
              >
                {w}
              </button>
            )
          })}
        </div>
      )}

      {c.kind === 'dates' && (
        <div className="date-pick" role="group" aria-label="날짜">
          {days.map((d, i) => {
            const k = ymd(d)
            const on = c.dates?.includes(k)
            return (
              <button
                key={k}
                className={`pick${on ? ' pick--on' : ''}`}
                style={i === 0 ? { gridColumnStart: weekdayIndex(d) + 1 } : undefined}
                aria-pressed={on}
                aria-label={dateShort(k)}
                onClick={() => set({ kind: 'dates', dates: on ? c.dates!.filter((x) => x !== k) : [...(c.dates ?? []), k].sort() })}
              >
                {d.getDate()}
              </button>
            )
          })}
        </div>
      )}

      {c.kind === 'range' && (
        <div className="range">
          <label className="field">
            <span className="field__label">시작</span>
            <input type="date" value={toInput(c.start)} min={toInput(today)} onChange={(e) => set({ ...c, start: fromInput(e.target.value) })} />
          </label>
          <label className="field">
            <span className="field__label">끝</span>
            <input type="date" value={toInput(c.end)} min={toInput(c.start ?? today)} onChange={(e) => set({ ...c, end: fromInput(e.target.value) })} />
          </label>
        </div>
      )}

      <h3 className="sub-title">감시하는 날</h3>
      <p className="list-note">테두리 칸이 감시하는 날이에요. 열리면 주황으로 칠해져요. 열린 조건은 오늘부터 21일 앞까지 봐요.</p>
      <WeekStrip key={JSON.stringify(c)} days={previewDays(c)} />
    </>
  )
}

function TimeStep({ draft, setDraft }: StepProps) {
  // 프리셋에 없는 시작 시각(이관된 규칙 등)은 지금 값을 선택지로 함께 보여 준다
  const presets: (string | null)[] = TIME_PRESETS.includes(draft.timeFrom as (typeof TIME_PRESETS)[number])
    ? [...TIME_PRESETS]
    : [...TIME_PRESETS, draft.timeFrom].sort((a, b) => (a ?? '').localeCompare(b ?? ''))
  return (
    <>
      <h2 className="step-title">시간대와 알림 방식</h2>
      <h3 className="sub-title">회차 시간</h3>
      <div className="segmented segmented--wrap" role="radiogroup" aria-label="회차 시간">
        {presets.map((t) => (
          <button key={t ?? 'any'} role="radio" aria-checked={draft.timeFrom === t} className="segmented__item" onClick={() => setDraft((d) => ({ ...d, timeFrom: t }))}>
            {t ? (t.slice(2) === '00' ? `${Number(t.slice(0, 2))}시 이후` : `${hm(t)} 이후`) : '상관없음'}
          </button>
        ))}
      </div>
      {draft.timeTo && (
        <p className="list-note list-note--row">
          <span>기존 조건 '{hm(draft.timeTo)} 이전'도 그대로 지켜요.</span>
          <button className="link-btn" onClick={() => setDraft((d) => ({ ...d, timeTo: null }))}>
            이 조건 빼기
          </button>
        </p>
      )}
      <h3 className="sub-title">알림 방식</h3>
      <ul className="checklist" role="radiogroup" aria-label="알림 방식">
        {(
          [
            ['once', '날짜·극장마다 처음 열릴 때만', '영화·극장·날짜·상영관 조합마다 처음 열릴 때 한 번'],
            ['every', '새 회차가 추가될 때마다', '열린 뒤에도 회차가 늘어나면 또 알려요'],
          ] as const
        ).map(([v, title, sub]) => (
          <li key={v}>
            <label className={`check check--radio${draft.notify === v ? ' check--on' : ''}`}>
              <input type="radio" name="notify" checked={draft.notify === v} onChange={() => setDraft((d) => ({ ...d, notify: v }))} />
              <span className="check__box" aria-hidden>
                {draft.notify === v && <span className="check__dot" />}
              </span>
              <span className="check__text">
                <span className="check__title">{title}</span>
                <span className="check__sub">{sub}</span>
              </span>
            </label>
          </li>
        ))}
      </ul>
    </>
  )
}

// 수정 중이고 날짜 조건이 그대로면 규칙 목록과 같은 실제 띠(열린 날 포함)를, 아니면 감시할 날 미리보기를 보여 준다.
function Summary({ draft, goto, ruleDays }: { draft: Draft; goto: (s: number) => void; ruleDays?: Day[] }) {
  const types = useApi<ScreenType[]>('/catalog/screen-types')
  const labelOf = (c: string) => types.data?.find((t) => t.code === c)?.label ?? c
  const rows = useMemo(
    () =>
      [
        ['영화', draft.movieMode === 'all_new' ? '새로 등록되는 특별관 영화 전부' : [...draft.movies.values()].join(', ')],
        ['극장', [...draft.theaters.values()].join(', ')],
        ['상영관', [...draft.screens].map(labelOf).join(', ')],
        ['날짜', describe(draft.date)],
        ['시간·알림', `${timeDesc(draft)} · ${draft.notify === 'once' ? '처음 열릴 때만' : '새 회차마다'}`],
      ] as const,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [draft, types.data],
  )
  return (
    <>
      <h2 className="step-title">이대로 감시할까요?</h2>
      <dl className="summary">
        {rows.map(([k, v], i) => (
          <div className="summary__row" key={k}>
            <dt>{k}</dt>
            <dd>{v || '—'}</dd>
            <button className="link-btn" onClick={() => goto(i)}>
              바꾸기<span className="visually-hidden"> {k}</span>
            </button>
          </div>
        ))}
      </dl>
      {ruleDays ? (
        <>
          <h3 className="sub-title">지금 상태</h3>
          <WeekStrip days={ruleDays} />
        </>
      ) : (
        <>
          <h3 className="sub-title">감시할 날 미리보기</h3>
          <WeekStrip days={previewDays(draft.date)} />
        </>
      )}
    </>
  )
}

function timeDesc(d: Draft): string {
  if (!d.timeFrom && !d.timeTo) return '시간 상관없음'
  return [d.timeFrom && `${hm(d.timeFrom)} 이후`, d.timeTo && `${hm(d.timeTo)} 이전`].filter(Boolean).join(' ')
}

function dateValid(c: DateCond): boolean {
  if (c.kind === 'weekdays') return (c.weekdays?.length ?? 0) > 0
  if (c.kind === 'dates') return (c.dates?.length ?? 0) > 0
  if (c.kind === 'range') return !!c.start && !!c.end && c.start <= c.end
  return true
}

function describe(c: DateCond): string {
  if (c.kind === 'all') return '오늘 이후 전부'
  if (c.kind === 'weekends') return '주말만'
  if (c.kind === 'weekdays') return `매주 ${(c.weekdays ?? []).map((w) => WEEKDAYS[w]).join('·')}`
  if (c.kind === 'range') return `${dateShort(c.start!)} ~ ${dateShort(c.end!)}`
  return (c.dates ?? []).map(dateShort).join(', ')
}

const toInput = (s?: string) => (s ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : '')
const fromInput = (s: string) => s.replaceAll('-', '')
