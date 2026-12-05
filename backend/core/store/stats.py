"""관리자 화면용 집계(사용자·규칙·채널 수, 마지막 조회). SQL은 여기에만 둔다."""
from __future__ import annotations

from ..db import row, rows


def overview(conn) -> dict:
    rules: dict[str, int] = {r["status"]: r["n"] for r in rows(conn.execute(
        "SELECT status, COUNT(*) AS n FROM watch_rules GROUP BY status"))}
    channels: dict[str, dict] = {}
    for r in rows(conn.execute(
        "SELECT kind, SUM(CASE WHEN enabled = 1 THEN 1 ELSE 0 END) AS on_n, "
        "SUM(CASE WHEN enabled = 0 THEN 1 ELSE 0 END) AS off_n, "
        "SUM(CASE WHEN last_error IS NOT NULL THEN 1 ELSE 0 END) AS err_n, MAX(last_success_at) AS last_ok "
        "FROM channels GROUP BY kind")):
        channels[r["kind"]] = {"enabled": r["on_n"] or 0, "disabled": r["off_n"] or 0,
                               "with_error": r["err_n"] or 0, "last_success_at": r["last_ok"]}
    last = row(conn.execute("SELECT MAX(ts) AS ts FROM crawl_metrics"))
    return {
        "users": row(conn.execute("SELECT COUNT(*) AS n FROM users"))["n"],
        "rules": rules,
        "channels": channels,
        "last_request_at": last["ts"] if last else None,
    }
