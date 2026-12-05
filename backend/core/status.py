"""규칙 상태 요약 (API·봇 공용). 어느 채널에서 봐도 같은 결과가 나오도록 한 곳에서 계산한다.

state:
  watching      감시 중
  partial_open  조건에 맞는 열린 회차가 하나 이상 있음
  expired       만료
  paused        일시 중지
  blocked       CGV 차단 백오프 중이라 조회를 멈춘 상태
  needs_review  이관된 규칙인데 영화·극장 코드가 CGV 목록과 맞지 않아 확인이 필요함(감시하지 않음)
  code_mismatch 일부 조회 대상에서 요청한 극장이 아닌 다른 극장 회차만 돌아옴(warnings 참고)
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
    theaters = theaters if theaters is not None else catalog.theaters_by_code(conn)
    dates = [ymd(d) for d in expand(rule.date_cond, today, settings.horizon_days)]
    mv = rule_movies(rule, movies, kv.get(conn, "catalog_baseline_at"))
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
    key_set = set(keys)
    mismatches = [r for r in crawl.mismatched_targets(conn) if (r["movie_no"], r["theater_code"], r["scn_date"]) in key_set]
    warnings = []
    for r in mismatches:
        warnings.append({"type": "code_mismatch", "movie_no": r["movie_no"], "theater_code": r["theater_code"],
                         "scn_date": r["scn_date"],
                         "message": f"{movies.get(r['movie_no'], {}).get('name', r['movie_no'])} / "
                                    f"{theaters.get(r['theater_code'], {}).get('name', r['theater_code'])}: "
                                    f"요청한 극장이 아닌 {r['site_mismatch']} 회차만 응답됨"})
    for code in rule.theaters:
        t = theaters.get(code)
        if not t or t["needs_review"] or not t["active"]:
            warnings.append({"type": "theater_review", "theater_code": code,
                             "message": f"극장 {code}: CGV 극장 목록과 맞지 않음(확인 필요)" if not t or t["needs_review"]
                             else f"극장 {t['name']}: CGV 목록에서 빠짐"})
    for code in rule.movies:
        m = movies.get(code)
        if not m or m["needs_review"]:
            warnings.append({"type": "movie_review", "movie_no": code, "message": f"영화 {code}: CGV 영화 목록과 맞지 않음(확인 필요)"})

    if rule.status == "expired":
        state = "expired"
    elif rule.status == "needs_review":
        state = "needs_review"
    elif rule.status == "paused":
        state = "paused"
    elif block:
        state = "blocked"
    elif groups:
        state = "partial_open"
    elif mismatches:
        state = "code_mismatch"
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
        "warnings": warnings,
        "open": [
            {"movie_no": m, "theater_code": t, "scn_date": d, "screen_type": s,
             "showtimes": [{"start_tm": r["start_tm"], "screen_name": r["screen_name"], "free_seats": r["free_seats"]}
                           for r in sorted(rs, key=lambda x: x["start_tm"])]}
            for (m, t, d, s), rs in sorted(groups.items())
        ],
    }
