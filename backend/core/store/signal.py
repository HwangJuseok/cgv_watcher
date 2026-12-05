"""날짜 목록 신호 방식의 상태와 운영 관측 기록.

bookable_dates (영화, 극장)별:
  dates          마지막으로 받은 예매 가능 날짜 목록(JSON)
  status         new(아직 못 받음) / ok / failed
  next_check_at  다음 날짜 목록 확인 시각
  mixed_until    이 시각까지 '섞임'(목록에 다른 극장 날짜가 섞여 신호를 믿을 수 없음) → 현행 방식으로 처리
observations: 날짜 목록 변화·특별관 목록 변화·오픈 감지 시각을 남겨, 1~2주 뒤 시뮬레이션 가정을 실제로 검증한다.
"""
from __future__ import annotations

import json
from datetime import datetime

from ..db import row, rows
from ..timeutil import to_iso

EPOCH = "1970-01-01T00:00:00.000000Z"


def pairs(conn) -> dict[tuple[str, str], dict]:
    out = {}
    for r in rows(conn.execute("SELECT * FROM bookable_dates")):
        r["dates"] = set(json.loads(r["dates"]))
        out[(r["movie_no"], r["theater_code"])] = r
    return out


def get(conn, m: str, t: str) -> dict | None:
    r = row(conn.execute("SELECT * FROM bookable_dates WHERE movie_no = ? AND theater_code = ?", (m, t)))
    if r:
        r["dates"] = set(json.loads(r["dates"]))
    return r


def ensure(conn, watched: set[tuple[str, str]], now: datetime) -> None:
    for m, t in watched:
        conn.execute(
            "INSERT INTO bookable_dates (movie_no, theater_code, dates, synced_at, status, next_check_at) "
            "VALUES (?, ?, '[]', ?, 'new', ?) ON CONFLICT (movie_no, theater_code) DO UPDATE SET "
            "next_check_at = COALESCE(bookable_dates.next_check_at, excluded.next_check_at)",
            (m, t, EPOCH, to_iso(now)),
        )


def save_ok(conn, m: str, t: str, dates: list[str], now: datetime, next_check: datetime) -> dict:
    """날짜 목록 저장. {'initial': bool, 'added': [...], 'removed': [...], 'recovered': bool}"""
    cur = get(conn, m, t)
    before = cur["dates"] if cur else set()
    initial = cur is None or cur["status"] == "new"
    recovered = bool(cur and cur["status"] == "failed")
    conn.execute(
        "UPDATE bookable_dates SET dates = ?, synced_at = ?, status = 'ok', fail_streak = 0, next_check_at = ? "
        "WHERE movie_no = ? AND theater_code = ?",
        (json.dumps(sorted(dates)), to_iso(now), to_iso(next_check), m, t),
    )
    new = set(dates)
    return {"initial": initial, "recovered": recovered,
            "added": [] if initial else sorted(new - before), "removed": [] if initial else sorted(before - new)}


def save_failed(conn, m: str, t: str, now: datetime, next_check: datetime) -> int:
    conn.execute(
        "UPDATE bookable_dates SET status = 'failed', fail_streak = fail_streak + 1, next_check_at = ? "
        "WHERE movie_no = ? AND theater_code = ?",
        (to_iso(next_check), m, t),
    )
    r = row(conn.execute("SELECT fail_streak FROM bookable_dates WHERE movie_no = ? AND theater_code = ?", (m, t)))
    return r["fail_streak"] if r else 1


def mark_mixed(conn, m: str, t: str, until: datetime, reason: str) -> bool:
    """처음 섞임으로 표시하면 True."""
    cur = conn.execute(
        "UPDATE bookable_dates SET mixed_until = ?, mixed_reason = ?, empty_hits = 0 "
        "WHERE movie_no = ? AND theater_code = ? AND (mixed_until IS NULL OR mixed_until < ?)",
        (to_iso(until), reason, m, t, to_iso(until)),
    )
    return cur.rowcount == 1


def add_empty_hit(conn, m: str, t: str) -> int:
    conn.execute("UPDATE bookable_dates SET empty_hits = empty_hits + 1 WHERE movie_no = ? AND theater_code = ?", (m, t))
    r = row(conn.execute("SELECT empty_hits FROM bookable_dates WHERE movie_no = ? AND theater_code = ?", (m, t)))
    return r["empty_hits"] if r else 0


def observe(conn, now: datetime, kind: str, movie_no=None, theater_code=None, scn_date=None, **detail) -> None:
    conn.execute(
        "INSERT INTO observations (ts, kind, movie_no, theater_code, scn_date, detail) VALUES (?, ?, ?, ?, ?, ?)",
        (to_iso(now), kind, movie_no, theater_code, scn_date, json.dumps(detail, ensure_ascii=False)),
    )


def first_listed_at(conn, m: str, t: str, d: str) -> str | None:
    """그 날짜가 날짜 목록에 처음 나타난 시각(관측 기록 기준)."""
    r = row(conn.execute(
        "SELECT MIN(ts) AS ts FROM observations WHERE kind IN ('date_added', 'date_initial') AND movie_no = ? "
        "AND theater_code = ? AND (scn_date = ? OR (scn_date IS NULL AND detail LIKE ?))",
        (m, t, d, f'%"{d}"%')))
    return r["ts"] if r and r["ts"] else None


def observation_counts(conn, since: datetime) -> dict:
    return {r["kind"]: r["n"] for r in rows(conn.execute(
        "SELECT kind, COUNT(*) AS n FROM observations WHERE ts > ? GROUP BY kind", (to_iso(since),)))}


def list_observations(conn, since: datetime, limit: int = 500) -> list[dict]:
    out = rows(conn.execute("SELECT * FROM observations WHERE ts > ? ORDER BY id LIMIT ?", (to_iso(since), limit)))
    for r in out:
        r["detail"] = json.loads(r["detail"])
    return out
