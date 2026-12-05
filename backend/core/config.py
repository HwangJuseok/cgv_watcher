"""환경변수 기반 설정.

api / worker / bot 세 프로세스가 모두 이 모듈로 설정을 읽는다.
비밀값(봇 토큰, APNs 키, VAPID 개인키)은 .env 또는 실제 환경변수로만 주입하고 커밋하지 않는다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

# CGV 접근 원칙: 기존 크롤러의 요청 간격(1.5초)보다 공격적으로 설정할 수 없다.
MIN_ALLOWED_REQUEST_INTERVAL_SEC = 1.5

REPO_ROOT = Path(__file__).resolve().parents[2]


def _env(env: dict, key: str, default: str | None = None) -> str | None:
    v = env.get(key)
    if v is None or v.strip() == "":
        return default
    return v.strip()


def _float(env, key, default):
    return float(_env(env, key, str(default)))


def _int(env, key, default):
    return int(_env(env, key, str(default)))


def _bool(env, key, default=False):
    v = _env(env, key)
    if v is None:
        return default
    return v.lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    db_path: str = str(REPO_ROOT / "data" / "cgv_watcher.db")
    tz_name: str = "Asia/Seoul"

    # ── 텔레그램 ──
    telegram_bot_token: str | None = None
    admin_telegram_ids: frozenset[str] = field(default_factory=frozenset)

    # ── CGV 요청 (보수적 기본값) ──
    cgv_enabled: bool = True
    cgv_impersonate: str = "chrome110"
    request_timeout_sec: float = 10.0
    request_min_interval_sec: float = 3.0  # 전체 요청 사이 최소 간격
    max_requests_per_hour: int = 120  # 전체 요청 속도 상한 (슬라이딩 1시간, 목록 요청 포함)
    interval_hot_sec: int = 60  # 오픈 임박 조합
    interval_warm_sec: int = 180
    interval_cold_sec: int = 600
    interval_far_sec: int = 1800
    interval_max_sec: int = 3600
    horizon_days: int = 21  # "오늘 이후 전부"/요일 조건이 내다보는 일수
    block_backoff_base_sec: int = 1800  # 차단 감지 시 첫 대기 (30분)
    block_backoff_max_sec: int = 6 * 3600
    error_streak_block_threshold: int = 5  # 연속 오류가 이만큼이면 차단 의심으로 보고 백오프
    target_error_alert_threshold: int = 5  # 한 조합이 연속 실패하면 관리자 경고
    # 카탈로그 동기화(지역·극장·영화·특별관 목록): 하루 최대 2회, 한국 시간 "HH:MM"
    catalog_sync_times: tuple[str, ...] = ("06:10",)
    catalog_min_gap_hours: float = 6.0  # 재시작·실패 재시도를 포함해 동기화 시도 사이 최소 간격
    special_sync_times: tuple[str, ...] = ("11:10", "15:10", "19:10")  # 특별관 영화 목록만 추가로 받는 시각(최대 3)
    # 날짜 목록 신호 방식
    signal_enabled: bool = True
    schedule_max_per_hour: int = 60  # 회차 조회(searchSchByMov) 전용 상한. 전체 상한 안에서 따로 강제
    date_signal_min_interval_min: float = 5.0  # 쌍별 날짜 목록 확인 최소 간격
    date_signal_budget_per_hour: int = 60  # 날짜 목록 확인에 쓰는 최대 요청/시간 (간격 = max(최소, 쌍 수 × 60 / 예산))
    sweep_interval_sec: int = 1800  # 일정이 공개된 날짜의 전체 점검 간격(특별관 나중 추가·새 회차 대비)
    date_list_max_pairs: int = 30  # 동기화 1회에 예매 가능 날짜를 받아 올 (영화, 극장) 쌍 최대 수
    date_list_max_age_hours: float = 36.0  # 이보다 오래된 날짜 정보는 우선순위 계산에 쓰지 않음

    # ── 알림 ──
    batch_window_sec: float = 5.0  # 이 시간 안에 쌓인 알림은 한 메시지로 묶음
    notify_max_attempts: int = 3
    booking_url_template: str = "https://cgv.co.kr/"
    apns_enabled: bool = False
    apns_key_path: str | None = None
    apns_key_id: str | None = None
    apns_team_id: str | None = None
    apns_topic: str | None = None  # 앱 번들 ID
    apns_sandbox: bool = True
    webpush_enabled: bool = False
    vapid_private_key_path: str | None = None
    vapid_public_key: str | None = None
    vapid_subject: str | None = None  # "mailto:..." 형식

    # ── API ──
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    web_dist_dir: str = str(REPO_ROOT / "web" / "dist")
    link_code_ttl_sec: int = 300
    # 웹 앱 주소(예: https://이름.tailnet.ts.net). 있으면 봇 /link 답장에 원탭 로그인 링크를 붙인다. 없으면 코드만.
    web_base_url: str = ""

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.tz_name)


def load_settings(env: dict | None = None, *, dotenv: bool = True) -> Settings:
    if env is None:
        if dotenv:
            load_dotenv(REPO_ROOT / ".env")
        env = dict(os.environ)

    admin_ids = frozenset(
        x.strip() for x in (_env(env, "ADMIN_TELEGRAM_IDS", "") or "").split(",") if x.strip()
    )
    min_interval = _float(env, "CGV_REQUEST_MIN_INTERVAL_SEC", 3.0)
    if min_interval < MIN_ALLOWED_REQUEST_INTERVAL_SEC:
        raise ValueError(
            f"CGV_REQUEST_MIN_INTERVAL_SEC={min_interval}는 허용 최소값 "
            f"{MIN_ALLOWED_REQUEST_INTERVAL_SEC}초보다 작습니다."
        )
    sync_times = tuple(x.strip() for x in (_env(env, "CATALOG_SYNC_TIMES", "06:10") or "").split(",") if x.strip())
    if not 1 <= len(sync_times) <= 2:
        raise ValueError("CATALOG_SYNC_TIMES는 하루 1~2개 시각이어야 합니다 (예: 06:10 또는 06:10,18:10)")
    for t in sync_times:
        hh, _, mm = t.partition(":")
        if not (hh.isdigit() and mm.isdigit() and int(hh) < 24 and int(mm) < 60):
            raise ValueError(f"CATALOG_SYNC_TIMES 형식 오류: {t}")
    special_times = tuple(x.strip() for x in (_env(env, "SPECIAL_SYNC_TIMES", "11:10,15:10,19:10") or "").split(",") if x.strip())
    if len(special_times) > 3 or len(sync_times) + len(special_times) > 4:
        raise ValueError("특별관 목록 동기화는 하루 3~4회까지입니다 (CATALOG_SYNC_TIMES + SPECIAL_SYNC_TIMES ≤ 4)")
    for t in special_times:
        hh, _, mm = t.partition(":")
        if not (hh.isdigit() and mm.isdigit() and int(hh) < 24 and int(mm) < 60):
            raise ValueError(f"SPECIAL_SYNC_TIMES 형식 오류: {t}")
    token = _env(env, "TELEGRAM_BOT_TOKEN")
    if token and token.startswith("여기에"):
        token = None

    return Settings(
        db_path=_env(env, "DB_PATH", Settings.db_path),
        tz_name=_env(env, "TZ_NAME", "Asia/Seoul"),
        telegram_bot_token=token,
        admin_telegram_ids=admin_ids,
        cgv_enabled=_bool(env, "CGV_ENABLED", True),
        cgv_impersonate=_env(env, "CGV_IMPERSONATE", "chrome110"),
        request_timeout_sec=_float(env, "CGV_REQUEST_TIMEOUT_SEC", 10.0),
        request_min_interval_sec=min_interval,
        max_requests_per_hour=_int(env, "CGV_MAX_REQUESTS_PER_HOUR", 120),
        interval_hot_sec=_int(env, "CGV_INTERVAL_HOT_SEC", 60),
        interval_warm_sec=_int(env, "CGV_INTERVAL_WARM_SEC", 180),
        interval_cold_sec=_int(env, "CGV_INTERVAL_COLD_SEC", 600),
        interval_far_sec=_int(env, "CGV_INTERVAL_FAR_SEC", 1800),
        interval_max_sec=_int(env, "CGV_INTERVAL_MAX_SEC", 3600),
        horizon_days=_int(env, "WATCH_HORIZON_DAYS", 21),
        block_backoff_base_sec=_int(env, "CGV_BLOCK_BACKOFF_BASE_SEC", 1800),
        block_backoff_max_sec=_int(env, "CGV_BLOCK_BACKOFF_MAX_SEC", 6 * 3600),
        error_streak_block_threshold=_int(env, "CGV_ERROR_STREAK_BLOCK_THRESHOLD", 5),
        target_error_alert_threshold=_int(env, "CGV_TARGET_ERROR_ALERT_THRESHOLD", 5),
        catalog_sync_times=sync_times,
        catalog_min_gap_hours=max(4.0, _float(env, "CATALOG_MIN_GAP_HOURS", 6.0)),
        special_sync_times=special_times,
        signal_enabled=_bool(env, "DATE_SIGNAL_ENABLED", True),
        schedule_max_per_hour=_int(env, "CGV_SCHEDULE_MAX_PER_HOUR", 60),
        date_signal_min_interval_min=max(3.0, _float(env, "DATE_SIGNAL_MIN_INTERVAL_MIN", 5.0)),
        date_signal_budget_per_hour=_int(env, "DATE_SIGNAL_BUDGET_PER_HOUR", 60),
        sweep_interval_sec=_int(env, "SWEEP_INTERVAL_SEC", 1800),
        date_list_max_pairs=max(0, _int(env, "DATE_LIST_MAX_PAIRS", 30)),
        date_list_max_age_hours=_float(env, "DATE_LIST_MAX_AGE_HOURS", 36.0),
        batch_window_sec=_float(env, "NOTIFY_BATCH_WINDOW_SEC", 5.0),
        notify_max_attempts=_int(env, "NOTIFY_MAX_ATTEMPTS", 3),
        booking_url_template=_env(env, "BOOKING_URL_TEMPLATE", "https://cgv.co.kr/"),
        apns_enabled=_bool(env, "APNS_ENABLED", False),
        apns_key_path=_env(env, "APNS_KEY_PATH"),
        apns_key_id=_env(env, "APNS_KEY_ID"),
        apns_team_id=_env(env, "APNS_TEAM_ID"),
        apns_topic=_env(env, "APNS_TOPIC"),
        apns_sandbox=_bool(env, "APNS_SANDBOX", True),
        webpush_enabled=_bool(env, "WEBPUSH_ENABLED", False),
        vapid_private_key_path=_env(env, "VAPID_PRIVATE_KEY_PATH"),
        vapid_public_key=_env(env, "VAPID_PUBLIC_KEY"),
        vapid_subject=_env(env, "VAPID_SUBJECT"),
        api_host=_env(env, "API_HOST", "127.0.0.1"),
        api_port=_int(env, "API_PORT", 8000),
        web_dist_dir=_env(env, "WEB_DIST_DIR", Settings.web_dist_dir),
        link_code_ttl_sec=_int(env, "LINK_CODE_TTL_SEC", 300),
        web_base_url=(_env(env, "WEB_BASE_URL", "") or "").rstrip("/"),
    )
