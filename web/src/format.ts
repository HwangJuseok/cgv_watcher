// 날짜·시각 표기. 날짜(YYYYMMDD)는 이미 한국 날짜, 시각(ISO)은 한국 시간으로 바꿔 보여 준다.

const WEEKDAY = ['일', '월', '화', '수', '목', '금', '토']

export function parseYmd(ymd: string): Date {
  return new Date(Number(ymd.slice(0, 4)), Number(ymd.slice(4, 6)) - 1, Number(ymd.slice(6, 8)))
}

export function ymd(d: Date): string {
  return `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`
}

/** 12/16 수 */
export function dateShort(s: string): string {
  const d = parseYmd(s)
  return `${d.getMonth() + 1}/${d.getDate()} ${WEEKDAY[d.getDay()]}`
}

/** 12월 16일 수요일 (스크린리더용) */
export function dateLong(s: string): string {
  const d = parseYmd(s)
  return `${d.getMonth() + 1}월 ${d.getDate()}일 ${WEEKDAY[d.getDay()]}요일`
}

/** 24시를 넘는 심야 회차인지(CGV는 다음날 01:10을 2510으로 준다) */
export function isNextDay(t: string): boolean {
  return Number(t.slice(0, 2)) >= 24
}

/** 다음 날 YYYYMMDD */
export function nextYmd(s: string): string {
  const d = parseYmd(s)
  d.setDate(d.getDate() + 1)
  return ymd(d)
}

/** 심야 회차의 실제 날짜 표기: CGV 상영표 날짜(s)의 다음 날 새벽. '17일 새벽' */
export function dawnOf(s: string): string {
  return `${parseYmd(nextYmd(s)).getDate()}일 새벽`
}

/** HHMM → HH:MM. 24시 넘는 심야(2510)는 01:10 (isNextDay로 '다음날' 표시를 함께) */
export function hhmm(t: string): string {
  const h = Number(t.slice(0, 2))
  return `${String(h % 24).padStart(2, '0')}:${t.slice(2, 4)}`
}

const kst = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', hour12: false })
const kstDay = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', weekday: 'short' })

/** ISO 시각 → 12:04 (한국 시간) */
export function clock(iso: string | null): string {
  return iso ? kst.format(new Date(iso)) : '—'
}

/** ISO 시각 → '방금', '3분 전', '오늘 12:04', '12/4 (목) 18:20' */
export function ago(iso: string | null, now = Date.now()): string {
  if (!iso) return '아직 확인 전'
  const t = new Date(iso).getTime()
  const min = Math.round((now - t) / 60000)
  if (min < 1) return '방금'
  if (min < 60) return `${min}분 전`
  const sameDay = kstDay.format(new Date(iso)) === kstDay.format(new Date(now))
  return sameDay ? `오늘 ${clock(iso)}` : `${kstDay.format(new Date(iso))} ${clock(iso)}`
}

/** ISO 시각 → 한국 날짜 키 YYYYMMDD (묶음용) */
export function kstDayKey(iso: string): string {
  const p = Object.fromEntries(kstYmd.formatToParts(new Date(iso)).map((x) => [x.type, x.value]))
  return `${p.year}${p.month}${p.day}`
}
const kstYmd = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit' })

/** 한국 시간 기준 날짜 머리글: '오늘', '어제', '12월 4일 (목)' */
export function dayHeading(iso: string, now = Date.now()): string {
  const key = (d: Date) => kstDay.format(d)
  const d = new Date(iso)
  if (key(d) === key(new Date(now))) return '오늘'
  if (key(d) === key(new Date(now - 86400000))) return '어제'
  return key(d)
}
