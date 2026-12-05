"""DB 연결과 스키마.

- SQLite(WAL)로 시작한다. api / worker / bot 세 프로세스가 같은 파일을 공유한다.
- SQL은 모두 backend/core/store/ 안에만 둔다. Postgres로 옮길 때는 이 파일(연결·placeholder)과
  store 모듈만 손보면 된다. 그래서 SQLite 전용 문법(INSERT OR IGNORE 등) 대신
  Postgres도 지원하는 `ON CONFLICT ... DO NOTHING/UPDATE`, `RETURNING`만 쓴다.
- 트랜잭션은 autocommit 연결 + 명시적 BEGIN IMMEDIATE로 관리한다(다중 프로세스 쓰기 경합 시 교착 방지).
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

# 스키마 버전별 마이그레이션. 버전은 PRAGMA user_version에 기록한다. 기존 항목은 수정하지 말고 뒤에 추가한다.
MIGRATIONS: list[str] = [
    # v1: 초기 스키마
    """
    CREATE TABLE users (
        id INTEGER PRIMARY KEY,
        telegram_user_id TEXT NOT NULL UNIQUE,
        display_name TEXT,
        is_admin INTEGER NOT NULL DEFAULT 0,
        new_movie_alert INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    );

    -- 알림 채널. telegram: address=chat_id / apns: address=device token / webpush: address=endpoint, config=구독 JSON
    CREATE TABLE channels (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        address TEXT NOT NULL,
        config TEXT,
        label TEXT,
        enabled INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        last_success_at TEXT,
        last_error TEXT,
        UNIQUE (kind, address)
    );

    CREATE TABLE auth_codes (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        code_hash TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        used_at TEXT,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_auth_codes_hash ON auth_codes(code_hash);

    CREATE TABLE api_tokens (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        token_hash TEXT NOT NULL UNIQUE,
        name TEXT,
        created_at TEXT NOT NULL,
        last_used_at TEXT,
        revoked_at TEXT
    );

    -- 영화. source: manual(직접 추가) / legacy(이전 DB에서 이관) / observed(응답에서 처음 확인)
    CREATE TABLE movies (
        movie_no TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        eng_name TEXT,
        source TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 1,
        name_verified INTEGER NOT NULL DEFAULT 0,
        first_special_seen_at TEXT,
        last_showtime_date TEXT,
        last_seen_at TEXT,
        inactive_since TEXT,
        created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    -- 극장. code = 요청에 쓰는 siteNo. resp_site_no/resp_site_name = 실제 응답이 돌려준 극장.
    -- 요청 코드와 응답 코드가 다르면 code_mismatch=1 (예: 0013 요청 → P013 씨네드쉐프 용산 응답)
    CREATE TABLE theaters (
        code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        region TEXT,
        resp_site_no TEXT,
        resp_site_name TEXT,
        name_verified INTEGER NOT NULL DEFAULT 0,
        code_mismatch INTEGER NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1,
        last_verified_at TEXT,
        created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE TABLE theater_screens (
        theater_code TEXT NOT NULL REFERENCES theaters(code) ON DELETE CASCADE,
        screen_no TEXT NOT NULL,
        screen_name TEXT,
        screen_type TEXT NOT NULL,
        grade_cd TEXT,
        grade_nm TEXT,
        last_seen_at TEXT NOT NULL,
        PRIMARY KEY (theater_code, screen_no)
    );

    -- 상영관 등급(sascnsGradCd) → 상영관 종류 매핑. confirmed=1이면 관리자가 확인한 매핑. (v2에서 키 변경)
    CREATE TABLE screen_grades (
        grade_cd TEXT PRIMARY KEY,
        grade_nm TEXT,
        screen_type TEXT NOT NULL,
        confirmed INTEGER NOT NULL DEFAULT 0,
        sample_movknd TEXT,
        first_seen_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    -- 감시 규칙. 목록형 조건은 JSON 배열(Postgres 이전 시 jsonb).
    -- movie_mode: list(movies 목록) / all_new(규칙 생성 이후 새로 등록된 영화 전부)
    -- notify_mode: once(조합별 첫 오픈만) / every(새 회차가 추가될 때마다)
    -- status: active / paused / expired
    CREATE TABLE watch_rules (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        movie_mode TEXT NOT NULL,
        movies TEXT NOT NULL,
        theaters TEXT NOT NULL,
        screen_types TEXT NOT NULL,
        date_cond TEXT NOT NULL,
        time_from TEXT,
        time_to TEXT,
        notify_mode TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active',
        expired_reason TEXT,
        source TEXT NOT NULL,
        initial_checked_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX idx_rules_user ON watch_rules(user_id);

    -- 규칙이 (영화, 극장, 날짜, 상영관 종류) 조합에 대해 이미 알림을 받았는지. once 모드 중복 방지용.
    CREATE TABLE rule_hits (
        rule_id INTEGER NOT NULL REFERENCES watch_rules(id) ON DELETE CASCADE,
        movie_no TEXT NOT NULL,
        theater_code TEXT NOT NULL,
        scn_date TEXT NOT NULL,
        screen_type TEXT NOT NULL,
        first_event_id INTEGER,
        created_at TEXT NOT NULL,
        PRIMARY KEY (rule_id, movie_no, theater_code, scn_date, screen_type)
    );

    -- 조회 대상 (영화, 극장, 날짜)과 스케줄러 상태
    CREATE TABLE crawl_targets (
        movie_no TEXT NOT NULL,
        theater_code TEXT NOT NULL,
        scn_date TEXT NOT NULL,
        priority TEXT NOT NULL,
        interval_sec INTEGER NOT NULL,
        next_due_at TEXT NOT NULL,
        last_polled_at TEXT,
        last_ok_at TEXT,
        last_change_at TEXT,
        unchanged_streak INTEGER NOT NULL DEFAULT 0,
        consecutive_errors INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        PRIMARY KEY (movie_no, theater_code, scn_date)
    );

    -- 회차 단위 스냅샷. 키 = (영화, 극장(요청 코드), 날짜, 상영관 번호, 회차)
    CREATE TABLE schedule_snapshots (
        movie_no TEXT NOT NULL,
        theater_code TEXT NOT NULL,
        scn_date TEXT NOT NULL,
        screen_no TEXT NOT NULL,
        seq TEXT NOT NULL,
        screen_type TEXT NOT NULL,
        screen_name TEXT,
        start_tm TEXT NOT NULL,
        end_tm TEXT,
        sale_end_tm TEXT,
        free_seats INTEGER NOT NULL,
        total_seats INTEGER,
        grade_cd TEXT,
        grade_nm TEXT,
        movknd TEXT,
        resp_site_no TEXT,
        present INTEGER NOT NULL,
        is_open INTEGER NOT NULL,
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        PRIMARY KEY (movie_no, theater_code, scn_date, screen_no, seq)
    );

    -- 이벤트. dedup_key가 UNIQUE라서 재시작·중복 처리에도 같은 이벤트는 한 번만 생긴다.
    -- kind: opened / new_showtime / new_movie / rule_expired / test
    CREATE TABLE events (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        dedup_key TEXT NOT NULL UNIQUE,
        movie_no TEXT,
        theater_code TEXT,
        scn_date TEXT,
        screen_type TEXT,
        user_id INTEGER,
        rule_id INTEGER,
        payload TEXT NOT NULL,
        detect_latency_sec REAL,
        created_at TEXT NOT NULL,
        matched_at TEXT
    );
    CREATE INDEX idx_events_unmatched ON events(matched_at);

    -- 채널별 알림 발송 기록. (이벤트, 채널) 쌍은 한 번만.
    -- status: pending / sent / failed / skipped
    CREATE TABLE notifications (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        channel_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
        event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
        rule_id INTEGER,
        detail TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt_at TEXT NOT NULL,
        last_error TEXT,
        created_at TEXT NOT NULL,
        sent_at TEXT,
        UNIQUE (event_id, channel_id)
    );
    CREATE INDEX idx_notifications_pending ON notifications(status, next_attempt_at);
    CREATE INDEX idx_notifications_user ON notifications(user_id, created_at);

    -- CGV 요청 1건당 1행. 속도 상한 복원과 관리자 통계에 쓴다.
    -- outcome: ok / blocked / error
    CREATE TABLE crawl_metrics (
        id INTEGER PRIMARY KEY,
        ts TEXT NOT NULL,
        movie_no TEXT,
        theater_code TEXT,
        scn_date TEXT,
        outcome TEXT NOT NULL,
        http_status INTEGER,
        latency_ms INTEGER,
        showtimes INTEGER,
        changed INTEGER NOT NULL DEFAULT 0,
        error TEXT
    );
    CREATE INDEX idx_crawl_metrics_ts ON crawl_metrics(ts);

    -- 프로세스 간 공유 상태(차단 상태, 관리자 경고 쓰로틀 등)
    CREATE TABLE kv (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
    # v2: 상영관 분류 매핑의 키를 등급 코드 단독 → (등급 코드, 상영 포맷 표시명) 쌍으로.
    # 실제 응답에서 등급 08 "프리미엄관"이 ScreenX 등 여러 특별관을 묶는 포괄 등급으로 확인됐기 때문.
    """
    DROP TABLE screen_grades;
    CREATE TABLE screen_grades (
        grade_cd TEXT NOT NULL,
        movknd TEXT NOT NULL,
        grade_nm TEXT,
        screen_type TEXT NOT NULL,
        confirmed INTEGER NOT NULL DEFAULT 0,
        first_seen_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (grade_cd, movknd)
    );
    """,
    # v3: CGV 목록 기반 카탈로그 + 코드 기반 상영관 분류 + 조회 대상 단위 '응답 극장 불일치' 표시
    """
    CREATE TABLE regions (
        code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        sort_order INTEGER NOT NULL,
        last_synced_at TEXT NOT NULL
    );
    ALTER TABLE theaters ADD COLUMN region_cd TEXT;
    -- source: cgv(CGV 극장 목록에서 동기화) / legacy(이관됐지만 목록과 대조 필요)
    ALTER TABLE theaters ADD COLUMN source TEXT NOT NULL DEFAULT 'manual';
    ALTER TABLE theaters ADD COLUMN needs_review INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE theaters ADD COLUMN last_synced_at TEXT;
    -- special_types: CGV 특별관별 영화 목록에서 확인된 상영관 종류 JSON 배열
    ALTER TABLE movies ADD COLUMN special_types TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE movies ADD COLUMN booking_rate REAL;
    ALTER TABLE movies ADD COLUMN needs_review INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE movies ADD COLUMN last_synced_at TEXT;
    -- 요청한 극장과 다른 극장의 회차만 돌아온 조회 대상: "응답 극장 코드 이름" (일치하면 NULL)
    ALTER TABLE crawl_targets ADD COLUMN site_mismatch TEXT;
    ALTER TABLE schedule_snapshots ADD COLUMN tc_grade_cd TEXT;
    ALTER TABLE schedule_snapshots ADD COLUMN tc_grade_nm TEXT;
    ALTER TABLE schedule_snapshots ADD COLUMN movknd_cd TEXT;
    ALTER TABLE crawl_metrics ADD COLUMN endpoint TEXT NOT NULL DEFAULT 'searchSchByMov';
    -- 관측된 상영관 등급 조합(분류 결과 기록·확인용). 매핑의 근거는 core/screens.py의 코드표
    DROP TABLE screen_grades;
    CREATE TABLE screen_grades (
        tc_grade_cd TEXT NOT NULL,
        grade_cd TEXT NOT NULL,
        movknd TEXT NOT NULL,
        tc_grade_nm TEXT,
        grade_nm TEXT,
        screen_type TEXT NOT NULL,
        sample_screen TEXT,
        first_seen_at TEXT NOT NULL,
        PRIMARY KEY (tc_grade_cd, grade_cd, movknd)
    );
    -- 카탈로그 동기화 이력 (목록 요청별 결과)
    CREATE TABLE catalog_syncs (
        id INTEGER PRIMARY KEY,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        ok INTEGER NOT NULL DEFAULT 0,
        detail TEXT NOT NULL DEFAULT '{}'
    );
    """,
    # v4: (영화, 극장)별 예매 가능 날짜 (searchSiteScnscYmdListByMov, 카탈로그 동기화 주기로 갱신)
    """
    CREATE TABLE bookable_dates (
        movie_no TEXT NOT NULL,
        theater_code TEXT NOT NULL,
        dates TEXT NOT NULL,
        synced_at TEXT NOT NULL,
        PRIMARY KEY (movie_no, theater_code)
    );
    """,
    # v5: 날짜 목록 신호 방식 — (영화, 극장)별 날짜 목록 상태, 운영 관측 기록(시뮬레이션 가정 재검증용)
    """
    ALTER TABLE bookable_dates ADD COLUMN status TEXT NOT NULL DEFAULT 'ok';
    ALTER TABLE bookable_dates ADD COLUMN fail_streak INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE bookable_dates ADD COLUMN next_check_at TEXT;
    ALTER TABLE bookable_dates ADD COLUMN mixed_until TEXT;
    ALTER TABLE bookable_dates ADD COLUMN mixed_reason TEXT;
    ALTER TABLE bookable_dates ADD COLUMN empty_hits INTEGER NOT NULL DEFAULT 0;
    -- kind: date_initial / date_added / date_removed / special_added / special_removed / detected / mixed / fallback / recovered
    CREATE TABLE observations (
        id INTEGER PRIMARY KEY,
        ts TEXT NOT NULL,
        kind TEXT NOT NULL,
        movie_no TEXT,
        theater_code TEXT,
        scn_date TEXT,
        detail TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX idx_observations_ts ON observations(ts);
    """,
]


def connect(path: str) -> sqlite3.Connection:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=15, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    """미적용 마이그레이션을 순서대로 적용하고 현재 버전을 돌려준다."""
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for version, sql in enumerate(MIGRATIONS, start=1):
        if version <= current:
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            # executescript는 자체 COMMIT을 하므로 문장 단위로 실행한다.
            for stmt in _split_sql(sql):
                conn.execute(stmt)
            conn.execute(f"PRAGMA user_version={version}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        current = version
    return current


def _split_sql(sql: str) -> list[str]:
    lines = [ln for ln in sql.splitlines() if not ln.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def open_db(path: str) -> sqlite3.Connection:
    conn = connect(path)
    migrate(conn)
    return conn


@contextmanager
def tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """쓰기 트랜잭션. 중첩 호출되면 바깥 트랜잭션에 합류한다."""
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def row(cur) -> dict | None:
    r = cur.fetchone()
    return dict(r) if r is not None else None
