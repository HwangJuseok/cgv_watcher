"""규칙 상태 요약 (API·봇 공용). 어느 채널에서 봐도 같은 결과가 나오도록 한 곳에서 계산한다.

state:
  watching      감시 중
  partial_open  조건에 맞는 열린 회차가 하나 이상 있음
  expired       만료
  paused        일시 중지
  blocked       CGV 차단 백오프 중이라 조회를 멈춘 상태
"""
from __future__ import annotations

from datetime import datetime

from .dates import describe, expand, time_ok
from .planner import rule_movies
from .screens import label
from .store import catalog, crawl, kv
from .store.rules import Rule
from .timeutil import from_iso, local_today, ymd


def block_info(conn, now: datetime) -> dict | None:
    st = kv.get(conn, "cgv_block")
    if st and st.get("until") and from_iso(st["until"]) > now:
        return st
    return None


def rule_view(conn, rule: Rule, settings, now: datetime, *, movies: dict | None = None,
              theaters: dict | None = None, block: dict | None = None, open_rows: list[dict] | None = None) -> dict:
    today = local_today(now, settings.tz)
    movies = movies if movies is not None else catalog.movies_by_no(conn)
    theaters = theaters if theaters is not None else {t["code"]: t for t in catalog.list_theaters(conn)}
    dates = [ymd(d) for d in expand(rule.date_cond, today, settings.horizon_days)]
    mv = rule_movies(rule, movies)
    if open_rows is None:
        open_rows = crawl.open_showtimes(conn, mv, rule.theaters, ymd(today))
    date_set = set(dates)
    groups: dict[tuple, list[dict]] = {}
    for r in open_rows:
        if (r["movie_no"] in mv and r["theater_code"] in rule.theaters and r["scn_date"] in date_set
                and r["screen_type"] in rule.screen_types and time_ok(r["start_tm"], rule.time_from, rule.time_to)):
            groups.setdefault((r["movie_no"], r["theater_code"], r["scn_date"], r["screen_type"]), []).append(r)

    keys = [(m, t, d) for m in mv for t in rule.theaters for d in dates]
    last_checked = crawl.target_last_checked(conn, keys)

    if rule.status == "expired":
        state = "expired"
    elif rule.status == "paused":
        state = "paused"
    elif block:
        state = "blocked"
    elif groups:
        state = "partial_open"
    else:
        state = "watching"

    return {
        **rule.to_dict(),
        "state": state,
        "date_desc": describe(rule.date_cond),
        "movie_names": [movies.get(m, {}).get("name", m) for m in rule.movies],
        "theater_names": [theaters.get(t, {}).get("name", t) for t in rule.theaters],
        "screen_type_labels": [label(s) for s in rule.screen_types],
        "watching_dates": dates,
        "last_checked_at": last_checked,
        "blocked_until": block["until"] if block and state == "blocked" else None,
        "open": [
            {"movie_no": m, "theater_code": t, "scn_date": d, "screen_type": s,
             "showtimes": [{"start_tm": r["start_tm"], "screen_name": r["screen_name"], "free_seats": r["free_seats"]}
                           for r in sorted(rs, key=lambda x: x["start_tm"])]}
            for (m, t, d, s), rs in sorted(groups.items())
        ],
    }
