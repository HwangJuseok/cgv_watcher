"""조회 대상(crawl_targets), 회차 스냅샷, 요청 지표."""
from __future__ import annotations

from datetime import datetime, timedelta

from ..db import row, rows
from ..detector import SnapshotRow
from ..timeutil import to_iso

TargetKey = tuple[str, str, str]  # (movie_no, theater_code, scn_date YYYYMMDD)


# ── 조회 대상 ──

def all_targets(conn) -> dict[TargetKey, dict]:
    return {(r["movie_no"], r["theater_code"], r["scn_date"]): r for r in rows(conn.execute("SELECT * FROM crawl_targets"))}


def upsert_target(conn, key: TargetKey, priority: str, interval_sec: int, next_due_at: datetime, now: datetime) -> None:
    conn.execute(
        "INSERT INTO crawl_targets (movie_no, theater_code, scn_date, priority, interval_sec, next_due_at, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (movie_no, theater_code, scn_date) DO UPDATE SET "
        "priority = excluded.priority, interval_sec = excluded.interval_sec, "
        "next_due_at = CASE WHEN excluded.next_due_at < crawl_targets.next_due_at THEN excluded.next_due_at ELSE crawl_targets.next_due_at END",
        (*key, priority, interval_sec, to_iso(next_due_at), to_iso(now)),
    )


def delete_target(conn, key: TargetKey) -> None:
    conn.execute("DELETE FROM crawl_targets WHERE movie_no = ? AND theater_code = ? AND scn_date = ?", key)


def next_due(conn) -> dict | None:
    """마감 시각이 가장 이른 대상 (다음 조회까지 기다릴 시간 계산용)."""
    return row(conn.execute("SELECT * FROM crawl_targets ORDER BY next_due_at LIMIT 1"))


def due_targets(conn, now: datetime) -> list[dict]:
    """지금 조회할 수 있는(마감이 지난) 대상 전부. 무엇을 먼저 볼지는 planner.pick_next가 정한다."""
    return rows(conn.execute("SELECT * FROM crawl_targets WHERE next_due_at <= ?", (to_iso(now),)))


def record_poll(conn, key: TargetKey, now: datetime, *, ok: bool, changed: bool, next_due_at: datetime,
                priority: str | None = None, interval_sec: int | None = None, site_mismatch: str | None = None) -> None:
    if ok:
        conn.execute(
            "UPDATE crawl_targets SET last_polled_at = ?, last_ok_at = ?, consecutive_errors = 0, "
            "unchanged_streak = CASE WHEN ? THEN 0 ELSE unchanged_streak + 1 END, "
            "last_change_at = CASE WHEN ? THEN ? ELSE last_change_at END, next_due_at = ?, "
            "priority = COALESCE(?, priority), interval_sec = COALESCE(?, interval_sec), site_mismatch = ? "
            "WHERE movie_no = ? AND theater_code = ? AND scn_date = ?",
            (to_iso(now), to_iso(now), int(changed), int(changed), to_iso(now), to_iso(next_due_at), priority,
             interval_sec, site_mismatch, *key),
        )
    else:
        conn.execute(
            "UPDATE crawl_targets SET last_polled_at = ?, consecutive_errors = consecutive_errors + 1, next_due_at = ? "
            "WHERE movie_no = ? AND theater_code = ? AND scn_date = ?",
            (to_iso(now), to_iso(next_due_at), *key),
        )


def get_target(conn, key: TargetKey) -> dict | None:
    return row(conn.execute("SELECT * FROM crawl_targets WHERE movie_no = ? AND theater_code = ? AND scn_date = ?", key))


def postpone_all(conn, until: datetime) -> None:
    """차단 백오프 동안 모든 대상의 다음 조회를 미룬다."""
    conn.execute("UPDATE crawl_targets SET next_due_at = ? WHERE next_due_at < ?", (to_iso(until), to_iso(until)))


# ── 스냅샷 ──

def load_snapshot(conn, key: TargetKey) -> list[SnapshotRow]:
    return [
        SnapshotRow(
            screen_no=r["screen_no"], seq=r["seq"], screen_type=r["screen_type"], start_tm=r["start_tm"],
            free_seats=r["free_seats"], present=bool(r["present"]), is_open=bool(r["is_open"]),
            screen_name=r["screen_name"], sale_end_tm=r["sale_end_tm"],
        )
        for r in rows(conn.execute(
            "SELECT * FROM schedule_snapshots WHERE movie_no = ? AND theater_code = ? AND scn_date = ?", key))
    ]


def has_any_snapshot(conn, key: TargetKey) -> bool:
    return row(conn.execute(
        "SELECT 1 AS x FROM schedule_snapshots WHERE movie_no = ? AND theater_code = ? AND scn_date = ? LIMIT 1", key)) is not None


def save_snapshot(conn, key: TargetKey, current, disappeared, now: datetime) -> None:
    """current: [(Showtime, screen_type, is_open)], disappeared: [(screen_no, seq)]"""
    for st, typ, op in current:
        conn.execute(
            "INSERT INTO schedule_snapshots (movie_no, theater_code, scn_date, screen_no, seq, screen_type, screen_name, start_tm, "
            "end_tm, sale_end_tm, free_seats, total_seats, grade_cd, grade_nm, movknd, tc_grade_cd, tc_grade_nm, movknd_cd, "
            "resp_site_no, present, is_open, first_seen_at, last_seen_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?) "
            "ON CONFLICT (movie_no, theater_code, scn_date, screen_no, seq) DO UPDATE SET screen_type = excluded.screen_type, "
            "screen_name = excluded.screen_name, start_tm = excluded.start_tm, end_tm = excluded.end_tm, "
            "sale_end_tm = excluded.sale_end_tm, free_seats = excluded.free_seats, total_seats = excluded.total_seats, "
            "grade_cd = excluded.grade_cd, grade_nm = excluded.grade_nm, movknd = excluded.movknd, "
            "tc_grade_cd = excluded.tc_grade_cd, tc_grade_nm = excluded.tc_grade_nm, movknd_cd = excluded.movknd_cd, "
            "resp_site_no = excluded.resp_site_no, present = 1, is_open = excluded.is_open, last_seen_at = excluded.last_seen_at",
            (*key, st.screen_no, st.seq, typ, st.screen_name, st.start_tm, st.end_tm, st.sale_end_tm, st.free_seats,
             st.total_seats, st.grade_cd, st.grade_nm, st.movknd, st.tc_grade_cd, st.tc_grade_nm, st.movknd_cd,
             st.site_no, int(op), to_iso(now), to_iso(now)),
        )
    for screen_no, seq in disappeared:
        conn.execute(
            "UPDATE schedule_snapshots SET present = 0, is_open = 0 WHERE movie_no = ? AND theater_code = ? AND scn_date = ? "
            "AND screen_no = ? AND seq = ?",
            (*key, screen_no, seq),
        )


def open_showtimes(conn, movie_nos: list[str] | None = None, theater_codes: list[str] | None = None,
                   min_date: str | None = None) -> list[dict]:
    sql, args = "SELECT * FROM schedule_snapshots WHERE present = 1 AND is_open = 1", []
    if movie_nos is not None:
        if not movie_nos:
            return []
        sql += f" AND movie_no IN ({','.join('?' * len(movie_nos))})"
        args += movie_nos
    if theater_codes is not None:
        if not theater_codes:
            return []
        sql += f" AND theater_code IN ({','.join('?' * len(theater_codes))})"
        args += theater_codes
    if min_date:
        sql += " AND scn_date >= ?"
        args.append(min_date)
    return rows(conn.execute(sql + " ORDER BY scn_date, start_tm", args))


def schedule_frontiers(conn) -> dict[tuple[str, str], str]:
    """(영화, 극장)별 회차가 확인된 가장 먼 날짜. 오픈 임박 판단에 쓴다."""
    return {
        (r["movie_no"], r["theater_code"]): r["d"]
        for r in rows(conn.execute(
            "SELECT movie_no, theater_code, MAX(scn_date) AS d FROM schedule_snapshots WHERE present = 1 GROUP BY movie_no, theater_code"))
    }


def dates_with_schedule(conn) -> set[TargetKey]:
    return {
        (r["movie_no"], r["theater_code"], r["scn_date"])
        for r in rows(conn.execute(
            "SELECT DISTINCT movie_no, theater_code, scn_date FROM schedule_snapshots WHERE present = 1"))
    }


# ── 요청 지표 ──

def record_metric(conn, now: datetime, key: TargetKey | None, outcome: str, http_status, latency_ms, showtimes,
                  changed: bool, error, endpoint: str = "searchSchByMov") -> None:
    m, t, d = key if key else (None, None, None)
    conn.execute(
        "INSERT INTO crawl_metrics (ts, endpoint, movie_no, theater_code, scn_date, outcome, http_status, latency_ms, "
        "showtimes, changed, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (to_iso(now), endpoint, m, t, d, outcome, http_status, latency_ms, showtimes, int(changed),
         (error or None) and error[:500]),
    )


def request_timestamps_since(conn, since: datetime, endpoint: str | None = None) -> list[datetime]:
    from ..timeutil import from_iso

    sql, args = "SELECT ts FROM crawl_metrics WHERE ts > ?", [to_iso(since)]
    if endpoint:
        sql += " AND endpoint = ?"
        args.append(endpoint)
    return [from_iso(r["ts"]) for r in rows(conn.execute(sql + " ORDER BY ts", args))]


def metric_summary(conn, since: datetime, endpoint: str | None = None) -> dict:
    """요청 지표. 오류율 = (오류 + 차단) / 전체."""
    sql = ("SELECT COUNT(*) AS total, "
           "SUM(CASE WHEN outcome = 'ok' THEN 1 ELSE 0 END) AS ok, "
           "SUM(CASE WHEN outcome = 'error' THEN 1 ELSE 0 END) AS error, "
           "SUM(CASE WHEN outcome = 'blocked' THEN 1 ELSE 0 END) AS blocked, "
           "SUM(changed) AS changed, AVG(latency_ms) AS avg_latency_ms, MAX(latency_ms) AS max_latency_ms "
           "FROM crawl_metrics WHERE ts > ?")
    args: list = [to_iso(since)]
    if endpoint:
        sql += " AND endpoint = ?"
        args.append(endpoint)
    r = row(conn.execute(sql, args))
    total = r["total"] or 0
    return {
        "requests": total,
        "ok": r["ok"] or 0,
        "errors": r["error"] or 0,
        "blocked": r["blocked"] or 0,
        "changed": r["changed"] or 0,
        "error_rate": round(((r["error"] or 0) + (r["blocked"] or 0)) / total, 4) if total else 0.0,
        "avg_latency_ms": round(r["avg_latency_ms"], 1) if r["avg_latency_ms"] is not None else None,
        "max_latency_ms": r["max_latency_ms"],
    }


def metric_by_endpoint(conn, since: datetime) -> dict:
    eps = [r["endpoint"] for r in rows(conn.execute("SELECT DISTINCT endpoint FROM crawl_metrics WHERE ts > ?", (to_iso(since),)))]
    return {ep: metric_summary(conn, since, ep) for ep in eps}


def mismatched_targets(conn) -> list[dict]:
    return rows(conn.execute(
        "SELECT movie_no, theater_code, scn_date, site_mismatch, last_ok_at FROM crawl_targets WHERE site_mismatch IS NOT NULL"))


def recent_errors(conn, limit: int = 10) -> list[dict]:
    return rows(conn.execute(
        "SELECT ts, endpoint, movie_no, theater_code, scn_date, outcome, http_status, error FROM crawl_metrics "
        "WHERE outcome != 'ok' ORDER BY id DESC LIMIT ?", (limit,)))


def prune_metrics(conn, older_than: datetime) -> int:
    return conn.execute("DELETE FROM crawl_metrics WHERE ts < ?", (to_iso(older_than),)).rowcount


def prune_past_snapshots(conn, before_date: str) -> int:
    return conn.execute("DELETE FROM schedule_snapshots WHERE scn_date < ?", (before_date,)).rowcount


def target_last_checked(conn, keys: list[TargetKey]) -> str | None:
    if not keys:
        return None
    best = None
    # 대상 수가 많지 않으므로 단순 반복 (SQLite 변수 제한 회피)
    for k in keys:
        r = get_target(conn, k)
        if r and r["last_ok_at"] and (best is None or r["last_ok_at"] > best):
            best = r["last_ok_at"]
    return best


def hours_ago(now: datetime, h: float) -> datetime:
    return now - timedelta(hours=h)
