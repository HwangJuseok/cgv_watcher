"""카탈로그: 영화, 극장, 극장별 상영관, 상영관 등급 매핑."""
from __future__ import annotations

from datetime import datetime

from ..db import row, rows
from ..timeutil import to_iso


# ── 영화 ──

def add_movie(conn, movie_no: str, name: str, source: str, now: datetime, created_by: int | None = None) -> tuple[dict, bool]:
    """(영화, 새로 추가됐는지). 이미 있으면 비활성 상태만 되살린다."""
    existing = get_movie(conn, movie_no)
    if existing:
        if not existing["active"]:
            conn.execute(
                "UPDATE movies SET active = 1, inactive_since = NULL, updated_at = ? WHERE movie_no = ?",
                (to_iso(now), movie_no),
            )
        return get_movie(conn, movie_no), False
    conn.execute(
        "INSERT INTO movies (movie_no, name, source, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        (movie_no, name, source, created_by, to_iso(now), to_iso(now)),
    )
    return get_movie(conn, movie_no), True


def get_movie(conn, movie_no: str) -> dict | None:
    return row(conn.execute("SELECT * FROM movies WHERE movie_no = ?", (movie_no,)))


def list_movies(conn, *, q: str | None = None, active_only: bool = False) -> list[dict]:
    sql, args = "SELECT * FROM movies WHERE 1=1", []
    if active_only:
        sql += " AND active = 1"
    if q:
        sql += " AND (name LIKE ? OR eng_name LIKE ? OR movie_no = ?)"
        args += [f"%{q}%", f"%{q}%", q]
    return rows(conn.execute(sql + " ORDER BY active DESC, created_at DESC", args))


def movies_by_no(conn) -> dict[str, dict]:
    return {m["movie_no"]: m for m in list_movies(conn)}


def observe_movie(conn, movie_no: str, name: str | None, scn_date: str, has_showtimes: bool, now: datetime) -> None:
    """응답에서 본 영화 정보로 카탈로그를 보강한다(이름 확인, 마지막 상영일)."""
    if name:
        conn.execute(
            "UPDATE movies SET name = ?, name_verified = 1, updated_at = ? WHERE movie_no = ? AND (name != ? OR name_verified = 0)",
            (name, to_iso(now), movie_no, name),
        )
    if has_showtimes:
        conn.execute(
            "UPDATE movies SET last_seen_at = ?, active = 1, inactive_since = NULL, "
            "last_showtime_date = CASE WHEN last_showtime_date IS NULL OR last_showtime_date < ? THEN ? ELSE last_showtime_date END "
            "WHERE movie_no = ?",
            (to_iso(now), scn_date, scn_date, movie_no),
        )


def mark_first_special(conn, movie_no: str, now: datetime) -> bool:
    """이 영화의 특별관 회차를 처음 본 것이면 True."""
    cur = conn.execute(
        "UPDATE movies SET first_special_seen_at = ? WHERE movie_no = ? AND first_special_seen_at IS NULL",
        (to_iso(now), movie_no),
    )
    return cur.rowcount == 1


def deactivate_movie(conn, movie_no: str, now: datetime) -> None:
    conn.execute(
        "UPDATE movies SET active = 0, inactive_since = ?, updated_at = ? WHERE movie_no = ? AND active = 1",
        (to_iso(now), to_iso(now), movie_no),
    )


# ── 극장 ──

def add_theater(conn, code: str, name: str, region: str | None, now: datetime, created_by: int | None = None) -> tuple[dict, bool]:
    existing = get_theater(conn, code)
    if existing:
        return existing, False
    conn.execute(
        "INSERT INTO theaters (code, name, region, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        (code, name, region, created_by, to_iso(now), to_iso(now)),
    )
    return get_theater(conn, code), True


def update_theater(conn, code: str, now: datetime, *, name: str | None = None, region: str | None = None) -> None:
    if name is not None:
        conn.execute("UPDATE theaters SET name = ?, updated_at = ? WHERE code = ?", (name, to_iso(now), code))
    if region is not None:
        conn.execute("UPDATE theaters SET region = ?, updated_at = ? WHERE code = ?", (region or None, to_iso(now), code))


def get_theater(conn, code: str) -> dict | None:
    return row(conn.execute("SELECT * FROM theaters WHERE code = ?", (code,)))


def list_theaters(conn, *, q: str | None = None, region: str | None = None) -> list[dict]:
    sql, args = "SELECT * FROM theaters WHERE 1=1", []
    if q:
        sql += " AND (name LIKE ? OR resp_site_name LIKE ? OR code = ?)"
        args += [f"%{q}%", f"%{q}%", q]
    if region:
        sql += " AND region = ?"
        args.append(region)
    return rows(conn.execute(sql + " ORDER BY region, name", args))


def verify_theater(conn, code: str, resp_site_no: str, resp_site_name: str, now: datetime) -> dict:
    """응답이 돌려준 극장으로 카탈로그를 바로잡는다.

    돌려주는 dict:
      first_verification: 이번에 처음 확인됨
      mismatch: 요청 코드와 응답 코드가 다름 (예: 0013 → P013)
      name_changed: (old, new) 등록 이름과 응답 이름이 달라 고쳤음
      site_changed: (old, new) 이전에 확인한 응답 코드와 이번 응답 코드가 다름 → 이번 응답은 신뢰하지 않음
    """
    t = get_theater(conn, code)
    result = {"first_verification": False, "mismatch": resp_site_no != code, "name_changed": None, "site_changed": None}
    if t is None:
        return result
    if t["resp_site_no"] and t["resp_site_no"] != resp_site_no:
        result["site_changed"] = (t["resp_site_no"], resp_site_no)
        return result
    if not t["resp_site_no"]:
        result["first_verification"] = True
    if resp_site_name and t["name"] != resp_site_name:
        result["name_changed"] = (t["name"], resp_site_name)
    conn.execute(
        "UPDATE theaters SET resp_site_no = ?, resp_site_name = ?, name = CASE WHEN ? != '' THEN ? ELSE name END, "
        "name_verified = 1, code_mismatch = ?, last_verified_at = ?, updated_at = ? WHERE code = ?",
        (resp_site_no, resp_site_name, resp_site_name, resp_site_name, int(resp_site_no != code), to_iso(now), to_iso(now), code),
    )
    return result


def upsert_screen(conn, theater_code: str, screen_no: str, screen_name: str, screen_type: str, grade_cd, grade_nm, now: datetime) -> None:
    conn.execute(
        "INSERT INTO theater_screens (theater_code, screen_no, screen_name, screen_type, grade_cd, grade_nm, last_seen_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (theater_code, screen_no) DO UPDATE SET "
        "screen_name = excluded.screen_name, screen_type = excluded.screen_type, grade_cd = excluded.grade_cd, "
        "grade_nm = excluded.grade_nm, last_seen_at = excluded.last_seen_at",
        (theater_code, screen_no, screen_name, screen_type, grade_cd, grade_nm, to_iso(now)),
    )


def list_screens(conn, theater_code: str) -> list[dict]:
    return rows(conn.execute("SELECT * FROM theater_screens WHERE theater_code = ? ORDER BY screen_no", (theater_code,)))


# ── 상영관 등급 매핑 ──

def confirmed_grade_map(conn) -> dict[tuple[str, str], str]:
    return {(r["grade_cd"], r["movknd"]): r["screen_type"] for r in rows(conn.execute(
        "SELECT grade_cd, movknd, screen_type FROM screen_grades WHERE confirmed = 1"))}


def observe_grade(conn, grade_cd: str | None, grade_nm: str | None, movknd: str | None, auto_type: str, now: datetime) -> bool:
    """처음 보는 (등급 코드, 상영 포맷) 조합이면 기록하고 True."""
    if not grade_cd:
        return False
    cur = conn.execute(
        "INSERT INTO screen_grades (grade_cd, movknd, grade_nm, screen_type, confirmed, first_seen_at, updated_at) "
        "VALUES (?, ?, ?, ?, 0, ?, ?) ON CONFLICT (grade_cd, movknd) DO NOTHING",
        (grade_cd, movknd or "", grade_nm, auto_type, to_iso(now), to_iso(now)),
    )
    return cur.rowcount == 1


def list_grades(conn) -> list[dict]:
    return rows(conn.execute("SELECT * FROM screen_grades ORDER BY grade_cd, movknd"))


def confirm_grade(conn, grade_cd: str, movknd: str, screen_type: str, now: datetime) -> bool:
    cur = conn.execute(
        "UPDATE screen_grades SET screen_type = ?, confirmed = 1, updated_at = ? WHERE grade_cd = ? AND movknd = ?",
        (screen_type, to_iso(now), grade_cd, movknd),
    )
    return cur.rowcount == 1
