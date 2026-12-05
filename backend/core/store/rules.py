"""감시 규칙."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from ..dates import DateCondition, DateCondError, parse_hhmm
from ..db import row, rows
from ..screens import SCREEN_TYPES
from ..timeutil import from_iso, to_iso

MOVIE_MODES = ("list", "all_new")
NOTIFY_MODES = ("once", "every")


class RuleError(ValueError):
    pass


@dataclass
class Rule:
    id: int
    user_id: int
    movie_mode: str
    movies: list[str]
    theaters: list[str]
    screen_types: list[str]
    date_cond: DateCondition
    time_from: str | None
    time_to: str | None
    notify_mode: str
    status: str
    expired_reason: str | None
    source: str
    initial_checked_at: str | None
    created_at: datetime
    updated_at: datetime

    @staticmethod
    def from_row(r: dict) -> "Rule":
        return Rule(
            id=r["id"],
            user_id=r["user_id"],
            movie_mode=r["movie_mode"],
            movies=json.loads(r["movies"]),
            theaters=json.loads(r["theaters"]),
            screen_types=json.loads(r["screen_types"]),
            date_cond=DateCondition.from_dict(json.loads(r["date_cond"])),
            time_from=r["time_from"],
            time_to=r["time_to"],
            notify_mode=r["notify_mode"],
            status=r["status"],
            expired_reason=r["expired_reason"],
            source=r["source"],
            initial_checked_at=r["initial_checked_at"],
            created_at=from_iso(r["created_at"]),
            updated_at=from_iso(r["updated_at"]),
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "movie_mode": self.movie_mode,
            "movies": self.movies,
            "theaters": self.theaters,
            "screen_types": self.screen_types,
            "date_cond": self.date_cond.to_dict(),
            "time_from": self.time_from,
            "time_to": self.time_to,
            "notify_mode": self.notify_mode,
            "status": self.status,
            "expired_reason": self.expired_reason,
            "source": self.source,
            "created_at": to_iso(self.created_at),
            "updated_at": to_iso(self.updated_at),
        }


def validate(conn, *, movie_mode, movies, theaters, screen_types, date_cond, time_from, time_to, notify_mode) -> dict:
    """입력 검증 후 정규화된 값을 돌려준다. 문제가 있으면 RuleError."""
    if movie_mode not in MOVIE_MODES:
        raise RuleError("movie_mode는 list 또는 all_new")
    movies = sorted(set(movies or []))
    if movie_mode == "list":
        if not movies:
            raise RuleError("영화를 1개 이상 골라야 합니다")
        known = {r["movie_no"] for r in rows(conn.execute(
            f"SELECT movie_no FROM movies WHERE active = 1 AND needs_review = 0 AND movie_no IN ({','.join('?' * len(movies))})",
            movies))}
        missing = [m for m in movies if m not in known]
        if missing:
            raise RuleError(f"CGV 영화 목록에 없거나 상영이 끝난 영화: {', '.join(missing)}")
    else:
        movies = []
    theaters = sorted(set(theaters or []))
    if not theaters:
        raise RuleError("극장을 1개 이상 골라야 합니다")
    known_t = {r["code"] for r in rows(conn.execute(
        f"SELECT code FROM theaters WHERE active = 1 AND needs_review = 0 AND code IN ({','.join('?' * len(theaters))})",
        theaters))}
    missing_t = [t for t in theaters if t not in known_t]
    if missing_t:
        raise RuleError(f"CGV 극장 목록에 없는 극장: {', '.join(missing_t)}")
    screen_types = sorted(set(screen_types or []))
    if not screen_types:
        raise RuleError("상영관 종류를 1개 이상 골라야 합니다")
    bad = [s for s in screen_types if s not in SCREEN_TYPES]
    if bad:
        raise RuleError(f"알 수 없는 상영관 종류: {', '.join(bad)}")
    try:
        cond = date_cond if isinstance(date_cond, DateCondition) else DateCondition.from_dict(date_cond or {})
        tf, tt = parse_hhmm(time_from), parse_hhmm(time_to)
    except DateCondError as e:
        raise RuleError(str(e)) from e
    if tf and tt and int(tf) > int(tt):
        raise RuleError("시간대의 시작이 끝보다 늦습니다")
    if notify_mode not in NOTIFY_MODES:
        raise RuleError("notify_mode는 once 또는 every")
    return dict(movie_mode=movie_mode, movies=movies, theaters=theaters, screen_types=screen_types,
                date_cond=cond, time_from=tf, time_to=tt, notify_mode=notify_mode)


def create(conn, user_id: int, source: str, now: datetime, *, status: str = "active", skip_validation: bool = False,
           **fields) -> Rule:
    """skip_validation은 이관 스크립트가 '확인 필요' 규칙(카탈로그와 안 맞는 코드)을 그대로 보존할 때만 쓴다."""
    v = _loose(fields) if skip_validation else validate(conn, **fields)
    r = row(conn.execute(
        "INSERT INTO watch_rules (user_id, movie_mode, movies, theaters, screen_types, date_cond, time_from, time_to, "
        "notify_mode, status, source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
        (user_id, v["movie_mode"], json.dumps(v["movies"]), json.dumps(v["theaters"]), json.dumps(v["screen_types"]),
         json.dumps(v["date_cond"].to_dict()), v["time_from"], v["time_to"], v["notify_mode"], status, source,
         to_iso(now), to_iso(now)),
    ))
    return get(conn, r["id"])


def _loose(f: dict) -> dict:
    cond = f["date_cond"] if isinstance(f["date_cond"], DateCondition) else DateCondition.from_dict(f["date_cond"])
    return dict(movie_mode=f["movie_mode"], movies=sorted(set(f["movies"])), theaters=sorted(set(f["theaters"])),
                screen_types=sorted(set(f["screen_types"])), date_cond=cond, time_from=f.get("time_from"),
                time_to=f.get("time_to"), notify_mode=f["notify_mode"])


def update(conn, rule_id: int, now: datetime, **fields) -> Rule:
    """조건을 바꾸면 처음 확인(initial check)부터 다시 한다. 만료된 규칙도 조건을 고치면 다시 active."""
    v = validate(conn, **fields)
    conn.execute(
        "UPDATE watch_rules SET movie_mode = ?, movies = ?, theaters = ?, screen_types = ?, date_cond = ?, time_from = ?, "
        "time_to = ?, notify_mode = ?, status = CASE WHEN status IN ('expired', 'needs_review') THEN 'active' ELSE status END, "
        "expired_reason = NULL, initial_checked_at = NULL, updated_at = ? WHERE id = ?",
        (v["movie_mode"], json.dumps(v["movies"]), json.dumps(v["theaters"]), json.dumps(v["screen_types"]),
         json.dumps(v["date_cond"].to_dict()), v["time_from"], v["time_to"], v["notify_mode"], to_iso(now), rule_id),
    )
    return get(conn, rule_id)


def set_status(conn, rule_id: int, status: str, now: datetime, reason: str | None = None) -> None:
    if status not in ("active", "paused", "expired", "needs_review"):
        raise RuleError(status)
    conn.execute(
        "UPDATE watch_rules SET status = ?, expired_reason = ?, updated_at = ?, "
        "initial_checked_at = CASE WHEN ? = 'active' THEN NULL ELSE initial_checked_at END WHERE id = ?",
        (status, reason, to_iso(now), status, rule_id),
    )


def mark_initial_checked(conn, rule_id: int, now: datetime) -> None:
    conn.execute("UPDATE watch_rules SET initial_checked_at = ? WHERE id = ?", (to_iso(now), rule_id))


def delete(conn, rule_id: int) -> None:
    conn.execute("DELETE FROM watch_rules WHERE id = ?", (rule_id,))


def get(conn, rule_id: int) -> Rule | None:
    r = row(conn.execute("SELECT * FROM watch_rules WHERE id = ?", (rule_id,)))
    return Rule.from_row(r) if r else None


def list_for_user(conn, user_id: int) -> list[Rule]:
    return [Rule.from_row(r) for r in rows(conn.execute(
        "SELECT * FROM watch_rules WHERE user_id = ? ORDER BY CASE status WHEN 'needs_review' THEN 0 WHEN 'active' THEN 1 "
        "WHEN 'paused' THEN 2 ELSE 3 END, id DESC",
        (user_id,)))]


def list_active(conn) -> list[Rule]:
    return [Rule.from_row(r) for r in rows(conn.execute("SELECT * FROM watch_rules WHERE status = 'active' ORDER BY id"))]


def change_signature(conn) -> str:
    """규칙이 바뀌었는지 싸게 확인하기 위한 값(worker가 재계획 여부 판단에 사용)."""
    r = row(conn.execute("SELECT COUNT(*) AS n, MAX(updated_at) AS u, MAX(id) AS i FROM watch_rules"))
    return f"{r['n']}|{r['u']}|{r['i']}"


# ── once 모드 중복 방지 ──

def has_hit(conn, rule_id: int, movie_no: str, theater_code: str, scn_date: str, screen_type: str) -> bool:
    return row(conn.execute(
        "SELECT 1 AS x FROM rule_hits WHERE rule_id = ? AND movie_no = ? AND theater_code = ? AND scn_date = ? AND screen_type = ?",
        (rule_id, movie_no, theater_code, scn_date, screen_type),
    )) is not None


def add_hit(conn, rule_id: int, movie_no: str, theater_code: str, scn_date: str, screen_type: str, event_id: int, now: datetime) -> None:
    conn.execute(
        "INSERT INTO rule_hits (rule_id, movie_no, theater_code, scn_date, screen_type, first_event_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
        (rule_id, movie_no, theater_code, scn_date, screen_type, event_id, to_iso(now)),
    )
