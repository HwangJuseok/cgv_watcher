"""이벤트와 알림 발송 기록."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from ..db import row, rows
from ..timeutil import from_iso, to_iso


def create_event(conn, *, kind: str, dedup_key: str, payload: dict, now: datetime, movie_no=None, theater_code=None,
                 scn_date=None, screen_type=None, user_id=None, rule_id=None, detect_latency_sec=None) -> int | None:
    """새 이벤트면 id, dedup_key가 이미 있으면 None."""
    r = row(conn.execute(
        "INSERT INTO events (kind, dedup_key, movie_no, theater_code, scn_date, screen_type, user_id, rule_id, payload, "
        "detect_latency_sec, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (dedup_key) DO NOTHING RETURNING id",
        (kind, dedup_key, movie_no, theater_code, scn_date, screen_type, user_id, rule_id,
         json.dumps(payload, ensure_ascii=False), detect_latency_sec, to_iso(now)),
    ))
    return r["id"] if r else None


def get_event(conn, event_id: int) -> dict | None:
    r = row(conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)))
    if r:
        r["payload"] = json.loads(r["payload"])
    return r


def find_event(conn, dedup_key: str) -> dict | None:
    r = row(conn.execute("SELECT * FROM events WHERE dedup_key = ?", (dedup_key,)))
    if r:
        r["payload"] = json.loads(r["payload"])
    return r


def unmatched_events(conn) -> list[dict]:
    out = rows(conn.execute("SELECT * FROM events WHERE matched_at IS NULL ORDER BY id"))
    for r in out:
        r["payload"] = json.loads(r["payload"])
    return out


def mark_matched(conn, event_id: int, now: datetime) -> None:
    conn.execute("UPDATE events SET matched_at = ? WHERE id = ?", (to_iso(now), event_id))


def opened_events_for(conn, movie_no: str, theater_code: str, scn_date: str, screen_type: str) -> dict | None:
    r = row(conn.execute(
        "SELECT * FROM events WHERE kind = 'opened' AND movie_no = ? AND theater_code = ? AND scn_date = ? AND screen_type = ? "
        "ORDER BY id LIMIT 1", (movie_no, theater_code, scn_date, screen_type)))
    if r:
        r["payload"] = json.loads(r["payload"])
    return r


# ── 알림 ──

def create_notification(conn, *, user_id: int, channel_id: int, event_id: int, rule_id: int | None, detail: dict, now: datetime) -> int | None:
    r = row(conn.execute(
        "INSERT INTO notifications (user_id, channel_id, event_id, rule_id, detail, status, next_attempt_at, created_at) "
        "VALUES (?, ?, ?, ?, ?, 'pending', ?, ?) ON CONFLICT (event_id, channel_id) DO NOTHING RETURNING id",
        (user_id, channel_id, event_id, rule_id, json.dumps(detail, ensure_ascii=False), to_iso(now), to_iso(now)),
    ))
    return r["id"] if r else None


def due_notifications(conn, now: datetime) -> list[dict]:
    out = rows(conn.execute(
        "SELECT n.*, e.kind AS event_kind, e.payload AS event_payload, e.created_at AS event_created_at "
        "FROM notifications n JOIN events e ON e.id = n.event_id "
        "WHERE n.status = 'pending' AND n.next_attempt_at <= ? ORDER BY n.id",
        (to_iso(now),),
    ))
    for r in out:
        r["detail"] = json.loads(r["detail"])
        r["event_payload"] = json.loads(r["event_payload"])
    return out


def mark_sent(conn, ids: list[int], now: datetime) -> None:
    for i in ids:
        conn.execute("UPDATE notifications SET status = 'sent', sent_at = ?, attempts = attempts + 1, last_error = NULL WHERE id = ?", (to_iso(now), i))


def mark_retry(conn, ids: list[int], now: datetime, error: str, max_attempts: int, backoff_sec: list[int]) -> list[int]:
    """재시도 예약. 최대 시도 횟수를 넘긴 것은 failed로 바꾸고 그 id들을 돌려준다."""
    failed = []
    for i in ids:
        r = row(conn.execute("SELECT attempts FROM notifications WHERE id = ?", (i,)))
        attempts = (r["attempts"] if r else 0) + 1
        if attempts >= max_attempts:
            conn.execute("UPDATE notifications SET status = 'failed', attempts = ?, last_error = ? WHERE id = ?", (attempts, error[:500], i))
            failed.append(i)
        else:
            delay = backoff_sec[min(attempts - 1, len(backoff_sec) - 1)]
            conn.execute(
                "UPDATE notifications SET attempts = ?, last_error = ?, next_attempt_at = ? WHERE id = ?",
                (attempts, error[:500], to_iso(now + timedelta(seconds=delay)), i),
            )
    return failed


def mark_failed(conn, ids: list[int], error: str) -> None:
    for i in ids:
        conn.execute("UPDATE notifications SET status = 'failed', attempts = attempts + 1, last_error = ? WHERE id = ?", (error[:500], i))


def mark_skipped(conn, ids: list[int], reason: str) -> None:
    for i in ids:
        conn.execute("UPDATE notifications SET status = 'skipped', last_error = ? WHERE id = ?", (reason[:500], i))


def history(conn, user_id: int, limit: int = 50, before_id: int | None = None) -> list[dict]:
    """사용자 알림 내역. 이벤트 단위로 묶고 채널별 발송 상태를 함께 준다."""
    sql = (
        "SELECT e.id AS event_id, e.kind, e.movie_no, e.theater_code, e.scn_date, e.screen_type, e.payload, e.created_at, "
        "MIN(n.detail) AS detail FROM notifications n JOIN events e ON e.id = n.event_id WHERE n.user_id = ?"
    )
    args: list = [user_id]
    if before_id:
        sql += " AND e.id < ?"
        args.append(before_id)
    sql += " GROUP BY e.id ORDER BY e.id DESC LIMIT ?"
    args.append(limit)
    out = rows(conn.execute(sql, args))
    for r in out:
        r["payload"] = json.loads(r["payload"])
        r["detail"] = json.loads(r["detail"]) if r["detail"] else None
        r["deliveries"] = rows(conn.execute(
            "SELECT n.id, n.channel_id, c.kind AS channel_kind, n.status, n.attempts, n.last_error, n.sent_at "
            "FROM notifications n JOIN channels c ON c.id = n.channel_id WHERE n.event_id = ? AND n.user_id = ? ORDER BY n.id",
            (r["event_id"], user_id)))
    return out


def latency_stats(conn, since: datetime) -> dict:
    """감지 지연(직전 정상 조회 ~ 감지, 상한 추정치)과 발송 지연(감지 ~ 발송 완료)."""
    det = [r["detect_latency_sec"] for r in rows(conn.execute(
        "SELECT detect_latency_sec FROM events WHERE created_at > ? AND detect_latency_sec IS NOT NULL AND kind IN ('opened','new_showtime')",
        (to_iso(since),)))]
    deliv = []
    for r in rows(conn.execute(
        "SELECT n.sent_at, e.created_at FROM notifications n JOIN events e ON e.id = n.event_id "
        "WHERE n.status = 'sent' AND e.created_at > ? AND e.kind IN ('opened','new_showtime')", (to_iso(since),))):
        deliv.append((from_iso(r["sent_at"]) - from_iso(r["created_at"])).total_seconds())

    def summarize(xs):
        if not xs:
            return {"count": 0, "avg_sec": None, "p95_sec": None, "max_sec": None}
        s = sorted(xs)
        return {"count": len(s), "avg_sec": round(sum(s) / len(s), 1), "p95_sec": round(s[min(len(s) - 1, int(len(s) * 0.95))], 1), "max_sec": round(s[-1], 1)}

    return {"detection": summarize(det), "delivery": summarize(deliv)}


def notification_summary(conn, since: datetime) -> dict:
    out = {"pending": 0, "sent": 0, "failed": 0, "skipped": 0}
    for r in rows(conn.execute("SELECT status, COUNT(*) AS n FROM notifications WHERE created_at > ? GROUP BY status", (to_iso(since),))):
        out[r["status"]] = r["n"]
    return out


def event_counts(conn, since: datetime) -> dict:
    return {r["kind"]: r["n"] for r in rows(conn.execute(
        "SELECT kind, COUNT(*) AS n FROM events WHERE created_at > ? GROUP BY kind", (to_iso(since),)))}
