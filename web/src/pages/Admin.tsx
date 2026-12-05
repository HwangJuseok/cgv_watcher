import type { ReactNode } from 'react'
import { useApi } from '../hooks'
import type { AdminStats, MetricSummary } from '../types'
import { ago, clock } from '../format'
import { Banner, PageHeader } from '../components/Layout'
import { Icon } from '../components/Icon'

// 운영 지표(관리자 전용): 1~2주 검증 기간에 매일 한 번 보는 화면. 위에는 판정, 아래는 근거 숫자.
// 데이터는 /admin/stats 하나. 1분마다 새로고침(화면이 보일 때만).

const ENDPOINT: Record<string, string> = {
  searchSchByMov: '회차 조회',
  searchSiteScnscYmdListByMov: '예매 가능 날짜 목록',
  searchRegnList: '지역·극장 목록',
  searchAtktTopPostrList: '영화·특별관 목록',
}
const PRIORITY: Record<string, string> = { trigger: '새 날짜', hot: '곧 열릴 날', warm: '보통', sweep: '열린 날 점검', cold: '먼 날', far: '아주 먼 날', signal: '날짜 목록이 지켜봄' }
const PAIR: Record<string, string> = { ok: '정상', new: '첫 목록 대기', failed: '목록 실패(대체 방식)', mixed: '섞임(대체 방식)' }
const OBS: Record<string, string> = {
  date_initial: '첫 날짜 목록',
  date_added: '새 날짜 등장',
  date_removed: '날짜 사라짐',
  detected: '열림 감지',
  mixed: '섞임 판정',
  special_added: '특별관 목록 추가',
  special_removed: '특별관 목록 제외',
}
const RULE: Record<string, string> = { active: '감시 중', paused: '일시 중지', expired: '만료', needs_review: '확인 필요' }
const CHANNEL: Record<string, string> = { telegram: '텔레그램', webpush: '웹 푸시', apns: 'iOS' }

type Check = { ok: boolean; label: string; value: string; note?: string }

export function Admin() {
  const { data: s, error } = useApi<AdminStats>('/admin/stats', 60_000)
  const checks = s ? judge(s) : []
  const bad = checks.filter((c) => !c.ok).length

  return (
    <>
      <PageHeader title="운영 지표" back="/settings" backLabel="설정">
        <p className="page-head__sub">{s ? `관리자 전용 · ${clock(s.now)} 기준 · 1분마다 새로고침` : '관리자 전용'}</p>
      </PageHeader>
      {error && !s && <Banner tone="danger" icon="warning">{error}</Banner>}
      {!s && !error && <p className="list-note admin__loading">불러오는 중…</p>}
      {s && (
        <>
          <Section title={bad ? `오늘 확인할 것 · 살펴볼 항목 ${bad}개` : '오늘 확인할 것 · 모두 정상'}>
            {checks.map((c) => (
              <Row
                key={c.label}
                label={
                  <span className={`admin__judge${c.ok ? '' : ' admin__judge--bad'}`}>
                    <Icon name={c.ok ? 'check' : 'warning'} size={18} />
                    {c.label}
                  </span>
                }
                value={c.value}
                note={c.note}
              />
            ))}
          </Section>

          <Section title="CGV 요청">
            <Row label="지난 1시간" value={reqLine(s.requests.last_1h)} note={`상한 시간당 ${s.limits.max_requests_per_hour}건 · 최소 간격 ${s.limits.request_min_interval_sec}초`} />
            <Row label="지난 24시간" value={reqLine(s.requests.last_24h)} />
            <Row label="지난 7일" value={reqLine(s.requests.last_7d)} />
            {Object.entries(s.requests.by_endpoint_24h).map(([ep, m]) => (
              <Row key={ep} label={`24시간 · ${ENDPOINT[ep] ?? ep}`} value={reqLine(m)} note={m.avg_latency_ms != null ? `평균 응답 ${Math.round(m.avg_latency_ms)}ms · 최대 ${m.max_latency_ms}ms` : undefined} />
            ))}
          </Section>

          <Section title="날짜 목록 신호 방식">
            <Row label="상태" value={s.signal.enabled ? '켜짐' : '꺼짐'} note={`회차 조회 상한 시간당 ${s.signal.schedule_max_per_hour}건`} />
            <Row
              label="영화×극장 조합"
              value={`${s.signal.pairs}개`}
              note={Object.entries(s.signal.pair_states).map(([k, n]) => `${PAIR[k] ?? k} ${n}`).join(' · ') || undefined}
            />
            <Row label="확인 주기" value={`날짜 목록 ${s.signal.date_check_interval_min}분 · 열린 날 점검 ${s.signal.sweep_interval_min}분`} />
            <Row
              label="관측(24시간)"
              value={Object.values(s.signal.observations_24h).reduce((a, b) => a + b, 0) + '건'}
              note={Object.entries(s.signal.observations_24h).map(([k, n]) => `${OBS[k] ?? k} ${n}`).join(' · ') || undefined}
            />
            {s.signal.mixed.map((m) => (
              <Row key={`${m.movie_no}-${m.theater_code}`} label={`섞임 ${m.movie_no} × ${m.theater_code}`} value={m.until ? `${ago(m.until)}까지` : ''} note={m.reason ?? undefined} />
            ))}
          </Section>

          <Section title="감시 대상">
            <Row label="회차 조회 대상" value={`${s.targets.total}개`} note={Object.entries(s.targets.by_priority).map(([k, n]) => `${PRIORITY[k] ?? k} ${n}`).join(' · ') || undefined} />
            <Row label="다른 극장 회차만 온 대상" value={`${s.other_site_only_targets.length}개`} note="정상 대기 상태(경고 아님)" />
          </Section>

          <Section title="카탈로그">
            <Row label="전체 동기화 시각" value={s.catalog.sync_times.join(', ')} note={`특별관 목록 갱신 ${s.catalog.special_sync_times.join(', ')}`} />
            {s.catalog.recent_syncs.slice(0, 3).map((x) => (
              <Row key={x.id} label={`전체 동기화 ${ago(x.started_at)}`} value={x.ok ? '성공' : '실패'} bad={!x.ok} />
            ))}
            <Row
              label="특별관 목록 마지막 갱신"
              value={s.catalog.special_last_result ? (s.catalog.special_last_result.ok ? '성공' : '실패') : '아직 없음'}
              bad={s.catalog.special_last_result?.ok === false}
              note={
                s.catalog.special_last_result
                  ? `${ago(s.catalog.special_last_result.at)}${
                      s.catalog.special_last_result.ok
                        ? ` · 바뀐 영화 ${s.catalog.special_last_result.changed ?? 0}편 · 새 특별관 영화 ${s.catalog.special_last_result.new_special ?? 0}편`
                        : ` · ${s.catalog.special_last_result.error ?? ''}`
                    }`
                  : undefined
              }
            />
            <Row label="연속 실패" value={`${s.catalog.fail_streak}회`} bad={s.catalog.fail_streak > 0} />
          </Section>

          <Section title="감지와 알림">
            <Row label="사건(24시간)" value={Object.values(s.events_24h).reduce((a, b) => a + b, 0) + '건'} note={Object.entries(s.events_24h).map(([k, n]) => `${KIND[k] ?? k} ${n}`).join(' · ') || undefined} />
            <Row
              label="알림(24시간)"
              value={`보냄 ${s.notifications_24h.sent} · 실패 ${s.notifications_24h.failed}`}
              bad={s.notifications_24h.failed > 0}
              note={`보내는 중 ${s.notifications_24h.pending} · 보내지 않음 ${s.notifications_24h.skipped}`}
            />
            <Row label="발송 지연(7일)" value={sec(s.latency_7d.delivery.p95_sec, 'p95')} note={`감지 ~ 발송 완료 · ${s.latency_7d.delivery.count}건 · 평균 ${sec(s.latency_7d.delivery.avg_sec)}`} />
            <Row label="감지 지연(7일)" value={sec(s.latency_7d.detection.p95_sec, 'p95')} note={`직전 정상 조회 ~ 감지(상한 추정) · ${s.latency_7d.detection.count}건`} />
          </Section>

          <Section title="사용자·규칙·채널">
            <Row label="사용자" value={`${s.overview.users}명`} />
            <Row label="규칙" value={`${Object.values(s.overview.rules).reduce((a, b) => a + b, 0)}개`} note={Object.entries(s.overview.rules).map(([k, n]) => `${RULE[k] ?? k} ${n}`).join(' · ') || undefined} />
            {Object.entries(s.overview.channels).map(([k, c]) => (
              <Row
                key={k}
                label={`채널 · ${CHANNEL[k] ?? k}`}
                value={`켬 ${c.enabled} · 끔 ${c.disabled}`}
                bad={c.with_error > 0}
                note={`${c.with_error ? `최근 실패 ${c.with_error}곳 · ` : ''}마지막 성공 ${c.last_success_at ? ago(c.last_success_at) : '없음'}`}
              />
            ))}
          </Section>

          <Section title="최근 오류">
            {s.recent_errors.length === 0 ? (
              <Row label="없음" value="" />
            ) : (
              s.recent_errors.map((e, i) => (
                <Row
                  key={i}
                  label={`${ago(e.ts)} · ${ENDPOINT[e.endpoint] ?? e.endpoint}`}
                  value={e.outcome === 'blocked' ? '차단' : '오류'}
                  bad
                  note={[e.movie_no, e.theater_code, e.scn_date].filter(Boolean).join(' / ') + (e.error ? ` · ${e.error}` : '')}
                />
              ))
            )}
          </Section>
        </>
      )}
    </>
  )
}

const KIND: Record<string, string> = { opened: '예매 오픈', new_showtime: '회차 추가', new_movie: '새 특별관 영화', rule_expired: '규칙 만료', test: '테스트' }

function judge(s: AdminStats): Check[] {
  const now = Date.parse(s.now)
  const hb = s.overview.worker_heartbeat ? (now - Date.parse(s.overview.worker_heartbeat)) / 1000 : null
  const last = s.catalog.recent_syncs[0]
  const sp = s.catalog.special_last_result
  const h1 = s.requests.last_1h
  const rules = Object.values(s.overview.rules).reduce((a, b) => a + b, 0)
  return [
    {
      ok: hb !== null && hb < 120,
      label: 'worker',
      value: hb === null ? '기록 없음' : hb < 120 ? '살아 있음' : '응답 없음',
      note: hb === null ? '새 버전 worker가 아직 한 번도 돌지 않았어요' : `마지막 신호 ${Math.round(hb)}초 전`,
    },
    {
      ok: !s.block.active,
      label: 'CGV 차단',
      value: s.block.active ? `차단 중 · ${clock(s.block.active.until)}까지 쉼` : '없음',
      note: s.block.active?.reason,
    },
    {
      ok: h1.errors + h1.blocked === 0 && h1.requests <= s.limits.max_requests_per_hour,
      label: '요청(지난 1시간)',
      value: `${h1.requests}건 / 상한 ${s.limits.max_requests_per_hour}`,
      note: `오류 ${h1.errors} · 차단 ${h1.blocked}${s.overview.last_request_at ? ` · 마지막 요청 ${ago(s.overview.last_request_at)}` : ''}`,
    },
    {
      ok: !!last?.ok && s.catalog.fail_streak === 0 && sp?.ok !== false,
      label: '카탈로그',
      value: last ? `전체 ${last.ok ? '성공' : '실패'} · ${ago(last.started_at)}` : '동기화 기록 없음',
      note: sp ? `특별관 목록 ${sp.ok ? '성공' : '실패'} · ${ago(sp.at)}` : '특별관 목록 갱신 기록 없음',
    },
    {
      ok: s.notifications_24h.failed === 0,
      label: '알림(24시간)',
      value: `보냄 ${s.notifications_24h.sent} · 실패 ${s.notifications_24h.failed}`,
    },
    {
      ok: rules > 0 && !(s.signal.pair_states.failed || s.signal.pair_states.mixed),
      label: '감시',
      value: rules ? `규칙 ${rules}개 · 조합 ${s.signal.pairs}개` : '규칙 없음(감시 멈춤)',
      note: s.signal.pair_states.failed || s.signal.pair_states.mixed ? '날짜 목록 대체 방식으로 도는 조합이 있어요' : undefined,
    },
  ]
}

function reqLine(m: MetricSummary): string {
  return `${m.requests}건 · 오류 ${m.errors} · 차단 ${m.blocked}`
}

function sec(v: number | null, prefix = ''): string {
  if (v == null) return '—'
  const t = v < 90 ? `${Math.round(v)}초` : `${Math.round(v / 60)}분`
  return prefix ? `${prefix} ${t}` : t
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="group" aria-label={title}>
      <h2 className="group__title">{title}</h2>
      <ul className="group__list">{children}</ul>
    </section>
  )
}

function Row({ label, value, note, bad }: { label: ReactNode; value: string; note?: string; bad?: boolean }) {
  return (
    <li className="group__row admin__row">
      <span className="group__text">
        <span className="group__label">{label}</span>
        {note && <span className="group__sub">{note}</span>}
      </span>
      <span className={`admin__value${bad ? ' admin__value--bad' : ''}`}>{value}</span>
    </li>
  )
}
