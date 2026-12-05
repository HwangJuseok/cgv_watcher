// 백엔드 /api/v1 응답 타입 (backend/core/status.py, routes/*.py 기준)

export type DayState = 'past' | 'unwatched' | 'open' | 'listed' | 'wait'

export interface Day {
  date: string // YYYYMMDD (한국 날짜)
  weekday: string
  state: DayState
  open_count: number
  today: boolean
}

export interface Showtime {
  start_tm: string // HHMM (24시 넘는 심야는 2510처럼)
  screen_name: string | null
  free_seats: number
  total_seats: number | null
}

export interface OpenGroup {
  movie_no: string
  theater_code: string
  scn_date: string
  screen_type: string
  movie_name: string
  theater_name: string
  screen_label: string
  booking_url: string
  detected_at: string
  showtimes: Showtime[]
}

export type RuleState = 'watching' | 'partial_open' | 'expired' | 'paused' | 'blocked' | 'needs_review'

export interface DateCond {
  kind: 'all' | 'range' | 'dates' | 'weekends' | 'weekdays'
  start?: string
  end?: string
  dates?: string[]
  weekdays?: number[]
}

export interface Rule {
  id: number
  movie_mode: 'list' | 'all_new'
  movies: string[]
  theaters: string[]
  screen_types: string[]
  date_cond: DateCond
  time_from: string | null
  time_to: string | null
  notify_mode: 'once' | 'every'
  status: 'active' | 'paused' | 'expired' | 'needs_review'
  expired_reason: string | null
  state: RuleState
  date_desc: string
  movie_names: string[]
  theater_names: string[]
  screen_type_labels: string[]
  last_checked_at: string | null
  blocked_until: string | null
  warnings: { type: string; message: string }[]
  open: OpenGroup[]
  days: Day[]
}

export interface Movie {
  movie_no: string
  name: string
  special_types: string[]
  booking_rate: number | null
}

export interface Theater {
  code: string
  name: string
  region_cd: string | null
  region: string | null
}

export interface Region {
  code: string
  name: string
  theaters: number
}

export interface ScreenType {
  code: string
  label: string
  special: boolean
  verified: boolean
}

export interface Me {
  id: number
  telegram_user_id: string
  display_name: string | null
  is_admin: boolean
  new_movie_alert: boolean
}

export interface Channel {
  id: number
  kind: 'telegram' | 'apns' | 'webpush'
  address: string
  label: string | null
  enabled: boolean
  last_success_at: string | null
  last_error: string | null
}

export interface Delivery {
  id: number
  channel_kind: Channel['kind']
  status: 'pending' | 'sent' | 'failed' | 'skipped'
  attempts: number
  last_error: string | null
  sent_at: string | null
}

export interface HistoryItem {
  event_id: number
  kind: 'opened' | 'new_showtime' | 'new_movie' | 'rule_expired' | 'test'
  scn_date: string | null
  screen_type: string | null
  payload: Record<string, unknown>
  detail: { showtimes?: Showtime[]; already_open?: boolean } | null
  created_at: string
  movie_name: string | null
  theater_name: string | null
  screen_label: string | null
  booking_url: string | null
  deliveries: Delivery[]
}

// ── 관리자 운영 지표 (/admin/stats) ──
export interface MetricSummary {
  requests: number
  ok: number
  errors: number
  blocked: number
  changed: number
  error_rate: number
  avg_latency_ms: number | null
  max_latency_ms: number | null
}

export interface LatencySummary {
  count: number
  avg_sec: number | null
  p95_sec: number | null
  max_sec: number | null
}

export interface AdminStats {
  now: string
  overview: {
    users: number
    rules: Record<string, number>
    channels: Record<string, { enabled: number; disabled: number; with_error: number; last_success_at: string | null }>
    last_request_at: string | null
    worker_heartbeat: string | null
  }
  limits: { request_min_interval_sec: number; max_requests_per_hour: number }
  requests: {
    last_1h: MetricSummary
    last_24h: MetricSummary
    last_7d: MetricSummary
    by_endpoint_24h: Record<string, MetricSummary>
  }
  catalog: {
    sync_times: string[]
    special_sync_times: string[]
    special_last_result: { at: string; ok: boolean; changed?: number; new_special?: number; error?: string } | null
    baseline_at: string | null
    fail_streak: number
    recent_syncs: { id: number; started_at: string; finished_at: string | null; ok: number; detail: { kind?: string } & Record<string, unknown> }[]
  }
  signal: {
    enabled: boolean
    schedule_max_per_hour: number
    pairs: number
    pair_states: Record<string, number>
    date_check_interval_min: number
    sweep_interval_min: number
    mixed: { movie_no: string; theater_code: string; reason: string | null; until: string | null }[]
    observations_24h: Record<string, number>
  }
  other_site_only_targets: unknown[]
  block: { active: { until: string; reason?: string } | null; state: unknown }
  targets: { total: number; by_priority: Record<string, number> }
  events_24h: Record<string, number>
  notifications_24h: { pending: number; sent: number; failed: number; skipped: number }
  latency_7d: { detection: LatencySummary; delivery: LatencySummary }
  recent_errors: { ts: string; endpoint: string; movie_no: string | null; theater_code: string | null; scn_date: string | null; outcome: string; http_status: number | null; error: string | null }[]
}
