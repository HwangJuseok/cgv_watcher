"""카탈로그: 지역, 극장, 영화, 극장별 상영관, 관측된 상영관 등급 조합, 동기화 이력.

극장·영화는 CGV 목록(카탈로그 동기화)에서만 들어온다(source='cgv'). 사용자가 코드를 직접 넣는 경로는 없다.
이관 스크립트가 만든 항목 중 목록과 맞지 않는 것은 source='legacy', needs_review=1 로 남긴다.
회차 응답의 극장명·영화명으로 카탈로그 이름을 바꾸지 않는다(카탈로그 = CGV 공식 목록).
"""
from __future__ import annotations

import json
from datetime import datetime

from ..db import row, rows
from ..timeutil import to_iso


# ── 지역 ──

def upsert_regions(conn, regions, now: datetime) -> None:
    for r in regions:
        conn.execute(
            "INSERT INTO regions (code, name, sort_order, last_synced_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (code) DO UPDATE SET name = excluded.name, sort_order = excluded.sort_order, "
            "last_synced_at = excluded.last_synced_at",
            (r.code, r.name, r.order, to_iso(now)),
        )


def list_regions(conn) -> list[dict]:
    return rows(conn.execute(
        "SELECT r.code, r.name, COUNT(t.code) AS theaters FROM regions r "
        "LEFT JOIN theaters t ON t.region_cd = r.code AND t.active = 1 "
        "GROUP BY r.code ORDER BY r.sort_order"))


# ── 극장 ──

def sync_theaters(conn, items, regions_by_cd: dict[str, str], now: datetime) -> dict:
    """CGV 극장 목록 반영. 목록에서 빠진 극장은 비활성(이력 유지)."""
    out = {"added": [], "renamed": [], "deactivated": [], "reviewed_ok": []}
    seen = set()
    for it in items:
        seen.add(it.code)
        cur = get_theater(conn, it.code)
        region = regions_by_cd.get(it.region_cd)
        if cur is None:
            conn.execute(
                "INSERT INTO theaters (code, name, region, region_cd, source, active, name_verified, last_synced_at, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, 'cgv', 1, 1, ?, ?, ?)",
                (it.code, it.name, region, it.region_cd, to_iso(now), to_iso(now), to_iso(now)),
            )
            out["added"].append(it.code)
            continue
        if cur["source"] == "cgv" and cur["name"] != it.name:
            out["renamed"].append((it.code, cur["name"], it.name))
        if cur["source"] != "cgv":
            # 이관 등으로 먼저 들어온 극장: 코드가 목록에 있으면 목록 기준으로 확정(이름은 목록 이름)
            out["reviewed_ok"].append((it.code, cur["name"], it.name))
        conn.execute(
            "UPDATE theaters SET name = ?, region = ?, region_cd = ?, source = 'cgv', active = 1, needs_review = 0, "
            "name_verified = 1, last_synced_at = ?, updated_at = ? WHERE code = ?",
            (it.name, region, it.region_cd, to_iso(now), to_iso(now), it.code),
        )
    for t in rows(conn.execute("SELECT code FROM theaters WHERE source = 'cgv' AND active = 1")):
        if t["code"] not in seen:
            conn.execute("UPDATE theaters SET active = 0, updated_at = ? WHERE code = ?", (to_iso(now), t["code"]))
            out["deactivated"].append(t["code"])
    return out


def add_theater(conn, code: str, name: str, region: str | None, now: datetime, *, source: str = "legacy",
                needs_review: bool = True) -> tuple[dict, bool]:
    """동기화 밖에서 극장을 만드는 유일한 경로(이관 스크립트, 테스트). 기본은 '확인 필요'."""
    existing = get_theater(conn, code)
    if existing:
        return existing, False
    conn.execute(
        "INSERT INTO theaters (code, name, region, source, active, needs_review, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (code, name, region, source, int(not needs_review), int(needs_review), to_iso(now), to_iso(now)),
    )
    return get_theater(conn, code), True


def get_theater(conn, code: str) -> dict | None:
    return row(conn.execute("SELECT * FROM theaters WHERE code = ?", (code,)))


def list_theaters(conn, *, q: str | None = None, region_cd: str | None = None, active_only: bool = True) -> list[dict]:
    sql, args = "SELECT * FROM theaters WHERE 1=1", []
    if active_only:
        sql += " AND active = 1 AND needs_review = 0"
    if q:
        sql += " AND name LIKE ?"
        args.append(f"%{q}%")
    if region_cd:
        sql += " AND region_cd = ?"
        args.append(region_cd)
    return rows(conn.execute(sql + " ORDER BY region_cd, name", args))


def theaters_by_code(conn) -> dict[str, dict]:
    return {t["code"]: t for t in rows(conn.execute("SELECT * FROM theaters"))}


# ── 영화 ──

def sync_movies(conn, items, special: dict[str, set[str]], now: datetime) -> dict:
    """CGV 영화 목록 반영. special: 특별관 필터별 목록에서 확인된 {movie_no: {종류…}}.
    목록에서 빠진 영화는 비활성. 특별관이 처음 확인된 영화는 new_special로 돌려준다."""
    out = {"added": [], "deactivated": [], "new_special": [], "reviewed_ok": []}
    seen = set()
    for it in items:
        seen.add(it.movie_no)
        types = sorted(special.get(it.movie_no, set()))
        cur = get_movie(conn, it.movie_no)
        if cur is None:
            conn.execute(
                "INSERT INTO movies (movie_no, name, source, active, name_verified, special_types, booking_rate, "
                "last_synced_at, created_at, updated_at) VALUES (?, ?, 'cgv', 1, 1, ?, ?, ?, ?, ?)",
                (it.movie_no, it.name, json.dumps(types), it.booking_rate, to_iso(now), to_iso(now), to_iso(now)),
            )
            out["added"].append(it.movie_no)
        else:
            if cur["source"] != "cgv":
                out["reviewed_ok"].append((it.movie_no, cur["name"], it.name))
            conn.execute(
                "UPDATE movies SET name = ?, source = 'cgv', active = 1, needs_review = 0, inactive_since = NULL, "
                "name_verified = 1, special_types = ?, booking_rate = ?, last_synced_at = ?, updated_at = ? WHERE movie_no = ?",
                (it.name, json.dumps(types), it.booking_rate, to_iso(now), to_iso(now), it.movie_no),
            )
        if types:
            cur2 = conn.execute(
                "UPDATE movies SET first_special_seen_at = ? WHERE movie_no = ? AND first_special_seen_at IS NULL",
                (to_iso(now), it.movie_no))
            if cur2.rowcount == 1:
                out["new_special"].append((it.movie_no, it.name, types))
    for m in rows(conn.execute("SELECT movie_no FROM movies WHERE source = 'cgv' AND active = 1")):
        if m["movie_no"] not in seen:
            conn.execute("UPDATE movies SET active = 0, inactive_since = ?, updated_at = ? WHERE movie_no = ?",
                         (to_iso(now), to_iso(now), m["movie_no"]))
            out["deactivated"].append(m["movie_no"])
    return out


def add_movie_from_list(conn, item, types: list[str], now: datetime) -> None:
    """특별관 목록에서 처음 본 영화(전체 목록 동기화 전)를 카탈로그에 추가. 다음 본 동기화가 전체 목록과 맞춘다."""
    conn.execute(
        "INSERT INTO movies (movie_no, name, source, active, name_verified, special_types, booking_rate, first_special_seen_at, "
        "last_synced_at, created_at, updated_at) VALUES (?, ?, 'cgv', 1, 1, ?, ?, ?, ?, ?, ?) ON CONFLICT (movie_no) DO NOTHING",
        (item.movie_no, item.name, json.dumps(types), item.booking_rate, to_iso(now), to_iso(now), to_iso(now), to_iso(now)),
    )


def add_movie(conn, movie_no: str, name: str, source: str, now: datetime, created_by: int | None = None, *,
              needs_review: bool = True) -> tuple[dict, bool]:
    """동기화 밖에서 영화를 만드는 유일한 경로(이관 스크립트, 테스트). 기본은 '확인 필요'."""
    existing = get_movie(conn, movie_no)
    if existing:
        return existing, False
    conn.execute(
        "INSERT INTO movies (movie_no, name, source, active, needs_review, created_by, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (movie_no, name, source, int(not needs_review), int(needs_review), created_by, to_iso(now), to_iso(now)),
    )
    return get_movie(conn, movie_no), True


def get_movie(conn, movie_no: str) -> dict | None:
    return row(conn.execute("SELECT * FROM movies WHERE movie_no = ?", (movie_no,)))


def list_movies(conn, *, q: str | None = None, active_only: bool = False, special: str | None = None) -> list[dict]:
    sql, args = "SELECT * FROM movies WHERE 1=1", []
    if active_only:
        sql += " AND active = 1 AND needs_review = 0"
    if q:
        sql += " AND (name LIKE ? OR movie_no = ?)"
        args += [f"%{q}%", q]
    out = rows(conn.execute(sql + " ORDER BY active DESC, booking_rate IS NULL, booking_rate DESC, name", args))
    if special:
        out = [m for m in out if special in json.loads(m["special_types"] or "[]")]
    return out


def movies_by_no(conn) -> dict[str, dict]:
    return {m["movie_no"]: m for m in rows(conn.execute("SELECT * FROM movies"))}


def observe_movie(conn, movie_no: str, scn_date: str, has_showtimes: bool, now: datetime) -> None:
    """회차 응답으로 '마지막으로 회차를 본 날짜'만 기록한다(이름·활성 여부는 목록 동기화가 정한다)."""
    if has_showtimes:
        conn.execute(
            "UPDATE movies SET last_seen_at = ?, "
            "last_showtime_date = CASE WHEN last_showtime_date IS NULL OR last_showtime_date < ? THEN ? ELSE last_showtime_date END "
            "WHERE movie_no = ?",
            (to_iso(now), scn_date, scn_date, movie_no),
        )


# ── 극장별 상영관, 관측된 등급 조합 ──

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


def observe_grade(conn, st, screen_type: str, now: datetime) -> bool:
    """처음 보는 (기술 등급, 판매 등급, 포맷) 조합이면 기록하고 True."""
    cur = conn.execute(
        "INSERT INTO screen_grades (tc_grade_cd, grade_cd, movknd, tc_grade_nm, grade_nm, screen_type, sample_screen, first_seen_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
        (st.tc_grade_cd or "", st.grade_cd or "", st.movknd or "", st.tc_grade_nm, st.grade_nm, screen_type,
         st.screen_name, to_iso(now)),
    )
    return cur.rowcount == 1


def list_grades(conn) -> list[dict]:
    return rows(conn.execute("SELECT * FROM screen_grades ORDER BY tc_grade_cd, grade_cd, movknd"))


# ── 동기화 이력 ──

def record_sync(conn, started: datetime, finished: datetime, ok: bool, detail: dict) -> None:
    conn.execute("INSERT INTO catalog_syncs (started_at, finished_at, ok, detail) VALUES (?, ?, ?, ?)",
                 (to_iso(started), to_iso(finished), int(ok), json.dumps(detail, ensure_ascii=False)))


def last_syncs(conn, limit: int = 5) -> list[dict]:
    out = rows(conn.execute("SELECT * FROM catalog_syncs ORDER BY id DESC LIMIT ?", (limit,)))
    for r in out:
        r["detail"] = json.loads(r["detail"])
    return out


def last_successful_sync(conn) -> dict | None:
    return row(conn.execute("SELECT * FROM catalog_syncs WHERE ok = 1 ORDER BY id DESC LIMIT 1"))


# ── 예매 가능 날짜 ──

def save_bookable_dates(conn, movie_no: str, theater_code: str, dates: list[str], now: datetime) -> None:
    conn.execute(
        "INSERT INTO bookable_dates (movie_no, theater_code, dates, synced_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (movie_no, theater_code) DO UPDATE SET dates = excluded.dates, synced_at = excluded.synced_at",
        (movie_no, theater_code, json.dumps(dates), to_iso(now)),
    )


def fresh_bookable_dates(conn, now: datetime, max_age_hours: float) -> dict[tuple[str, str], set[str]]:
    """너무 오래되지 않은 (영화, 극장)별 예매 가능 날짜. 정보가 없거나 오래된 쌍은 빠진다(= 모름)."""
    from datetime import timedelta

    cutoff = to_iso(now - timedelta(hours=max_age_hours))
    return {(r["movie_no"], r["theater_code"]): set(json.loads(r["dates"]))
            for r in rows(conn.execute("SELECT * FROM bookable_dates WHERE synced_at > ?", (cutoff,)))}
