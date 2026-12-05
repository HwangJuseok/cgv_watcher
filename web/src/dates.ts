// 날짜 조건 미리보기용(backend/core/dates.py와 같은 규칙). 오늘은 한국 날짜 기준.
import type { DateCond, Day } from './types'
import { parseYmd, ymd } from './format'

export const HORIZON = 21
const WEEKDAY_KO = ['월', '화', '수', '목', '금', '토', '일']

export function todayKst(): Date {
  const s = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul' }).format(new Date())
  return parseYmd(s.replaceAll('-', ''))
}

function addDays(d: Date, n: number): Date {
  const x = new Date(d)
  x.setDate(x.getDate() + n)
  return x
}

/** 월=0 … 일=6 (백엔드와 같은 요일 번호) */
export function weekdayIndex(d: Date): number {
  return (d.getDay() + 6) % 7
}

export function expand(cond: DateCond, today = todayKst()): Set<string> {
  const out = new Set<string>()
  const horizon = Array.from({ length: HORIZON }, (_, i) => addDays(today, i))
  const t = ymd(today)
  if (cond.kind === 'dates') {
    for (const s of cond.dates ?? []) {
      if (s >= t) out.add(s)
    }
    return out
  }
  if (cond.kind === 'range') {
    if (!cond.start || !cond.end) return out
    for (let d = parseYmd(cond.start < t ? t : cond.start); ymd(d) <= cond.end; d = addDays(d, 1)) out.add(ymd(d))
    return out
  }
  for (const d of horizon) {
    const w = weekdayIndex(d)
    if (cond.kind === 'all' || (cond.kind === 'weekends' && w >= 5) || (cond.kind === 'weekdays' && cond.weekdays?.includes(w))) {
      out.add(ymd(d))
    }
  }
  return out
}

/** 미리보기 띠: 이번 주 월요일부터 감시 기간 끝 주까지. 감시하는 날은 '대기'로 그린다. */
export function previewDays(cond: DateCond, today = todayKst()): Day[] {
  const watched = expand(cond, today)
  const start = addDays(today, -weekdayIndex(today))
  const last = addDays(today, HORIZON - 1)
  const end = addDays(last, 6 - weekdayIndex(last))
  const out: Day[] = []
  for (let d = start; d <= end; d = addDays(d, 1)) {
    const key = ymd(d)
    out.push({
      date: key,
      weekday: WEEKDAY_KO[weekdayIndex(d)],
      state: d < today ? 'past' : watched.has(key) ? 'wait' : 'unwatched',
      open_count: 0,
      today: key === ymd(today),
    })
  }
  return out
}

export function next21(today = todayKst()): Date[] {
  return Array.from({ length: HORIZON }, (_, i) => addDays(today, i))
}
