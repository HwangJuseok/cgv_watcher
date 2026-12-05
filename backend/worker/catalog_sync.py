"""카탈로그 동기화: CGV 목록 요청으로 지역·극장·영화·특별관별 영화를 가져와 DB에 캐시한다.

쓰는 요청 (2026-12-05 CGV 예매 페이지 프론트 코드와 실제 응답으로 확인, Turnstile 처리 없음)
  1. GET /api/v1/booking/searchRegnList?coCd=A420                                 지역 + 극장 목록
  2. GET /api/v1/booking/searchAtktTopPostrList?coCd=A420&movNm=&div=&attrCd=     전체 영화 목록
  3. 같은 요청에 div=CUST_EXPO_MOVTYP_CD, attrCd=04/08/03/06                      IMAX/SCREENX/4DX/DOLBY 상영 영화
  4. GET /api/v1/booking/searchSiteScnscYmdListByMov?coCd=A420&movNo=…&siteNo=…   활성 규칙의 (영화, 극장)별 예매 가능 날짜
  → 동기화 1회 = 요청 6건 + 감시 중인 (영화, 극장) 쌍 수(최대 DATE_LIST_MAX_PAIRS).
    하루 1~2회(CATALOG_SYNC_TIMES), 시도 사이 최소 CATALOG_MIN_GAP_HOURS.
- 4번은 1~3번을 반영한 뒤에 따로 돈다. 일부가 실패해도 카탈로그는 유지되고, 그 쌍은 이전 날짜 정보를 쓴다.

- 요청은 회차 조회와 같은 RateLimiter·차단 백오프를 따른다.
- 하나라도 실패하면 이번 동기화 전체를 버리고 마지막 성공 데이터를 그대로 쓴다. 2회 연속 실패하면 관리자 경고.
- 첫 성공 동기화는 기준선: 그때 목록에 있던 영화는 '새 영화'로 보지 않는다(새 영화 알림·all_new 규칙 대상 아님).
- 이후 특별관 목록에 처음 나타난 영화는 new_movie 이벤트 → '새 영화 알림'을 켠 사용자에게 알림.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

from ..core import matcher
from ..core import planner
from ..core.cgv.catalog_parser import parse_dates, parse_movies, parse_regions
from ..core.cgv.client import Outcome
from ..core.cgv.parser import ParseError
from ..core.db import tx
from ..core.screens import MOVIE_FILTERS
from ..core.store import catalog, crawl, kv
from ..core.store import events as ev_store
from ..core.store import rules as rule_store
from ..core.timeutil import from_iso, to_iso

log = logging.getLogger("cgv.catalog")


class SyncAborted(Exception):
    pass


def last_slot(now: datetime, settings) -> datetime:
    """now 이전(포함) 가장 최근의 예정 동기화 시각."""
    local = now.astimezone(settings.tz)
    best = None
    for day_offset in (0, -1):
        base = (local + timedelta(days=day_offset)).replace(second=0, microsecond=0)
        for t in settings.catalog_sync_times:
            hh, mm = (int(x) for x in t.split(":"))
            slot = base.replace(hour=hh, minute=mm)
            if slot <= local and (best is None or slot > best):
                best = slot
    return best


def is_due(conn, settings, now: datetime) -> bool:
    last_attempt = from_iso(kv.get(conn, "catalog_last_attempt"))
    if catalog.last_successful_sync(conn) is None:
        # 아직 한 번도 성공 못 함: 카탈로그가 없으면 규칙을 만들 수 없으므로 1시간 간격으로 재시도
        return last_attempt is None or now - last_attempt >= timedelta(hours=1)
    if last_attempt and now - last_attempt < timedelta(hours=settings.catalog_min_gap_hours):
        return False
    return last_attempt is None or last_attempt < last_slot(now, settings)


async def run(engine, now: datetime | None = None) -> dict:
    conn, s = engine.conn, engine.s
    started = now or engine.clock()
    with tx(conn):
        kv.put(conn, "catalog_last_attempt", to_iso(started), started)
    detail: dict = {"requests": []}

    async def request(endpoint: str, label: str, fn):
        await engine.wait_for_slot()
        t = engine.clock()
        engine.limiter.record(t.timestamp())
        res = await fn()
        with tx(conn):
            crawl.record_metric(conn, t, None, res.outcome.value, res.http_status, res.latency_ms, None,
                                False, res.error, endpoint=endpoint)
        detail["requests"].append({"endpoint": endpoint, "label": label, "outcome": res.outcome.value,
                                   "http_status": res.http_status, "latency_ms": res.latency_ms, "error": res.error})
        if res.outcome == Outcome.BLOCKED:
            await engine._enter_block(engine.clock(), f"카탈로그 {label}: {res.error}")
            raise SyncAborted(f"{label} 차단")
        if res.outcome != Outcome.OK:
            raise SyncAborted(f"{label} 오류: {res.error}")
        return res.payload

    try:
        regions, theaters = parse_regions(await request("searchRegnList", "지역·극장", engine.client.region_list))
        detail["regions"], detail["theaters"] = len(regions), len(theaters)
        movies = parse_movies(await request("searchAtktTopPostrList", "전체 영화", engine.client.movie_list), require_min=True)
        detail["movies"] = len(movies)
        special: dict[str, set[str]] = {}
        extra = {}
        for div, attr, typ in MOVIE_FILTERS:
            items = parse_movies(await request("searchAtktTopPostrList", f"{typ} 영화",
                                               lambda d=div, a=attr: engine.client.movie_list(d, a)), require_min=False)
            detail[f"movies_{typ}"] = len(items)
            for it in items:
                special.setdefault(it.movie_no, set()).add(typ)
                extra.setdefault(it.movie_no, it)
    except (SyncAborted, ParseError) as e:
        return await _fail(engine, started, detail, str(e))

    all_items = {m.movie_no: m for m in movies}
    for no, it in extra.items():  # 특별관 목록에만 있는 영화도 포함
        all_items.setdefault(no, it)

    finished = engine.clock()
    new_events = []
    with tx(conn):
        baseline = kv.get(conn, "catalog_baseline_at")
        catalog.upsert_regions(conn, regions, finished)
        t_res = catalog.sync_theaters(conn, theaters, {r.code: r.name for r in regions}, finished)
        m_res = catalog.sync_movies(conn, list(all_items.values()), special, finished)
        if baseline is None:
            kv.put(conn, "catalog_baseline_at", to_iso(finished), finished)
        else:
            for no, name, types in m_res["new_special"]:
                eid = ev_store.create_event(conn, kind="new_movie", dedup_key=f"newmovie:{no}",
                                            payload={"movie_no": no, "movie_name": name, "screen_types": types},
                                            now=finished, movie_no=no)
                if eid:
                    new_events.append(eid)
        kv.put(conn, "catalog_version", int(kv.get(conn, "catalog_version", 0)) + 1, finished)
        kv.put(conn, "catalog_fail_streak", 0, finished)
        detail.update(
            theaters_added=len(t_res["added"]), theaters_deactivated=t_res["deactivated"], theaters_renamed=t_res["renamed"],
            movies_added=len(m_res["added"]), movies_deactivated=m_res["deactivated"],
            new_special=[(no, name, types) for no, name, types in m_res["new_special"]] if baseline else [],
            baseline=baseline is None,
        )
        catalog.record_sync(conn, started, finished, True, detail)
        if new_events:
            rules = rule_store.list_active(conn)
            movies_map = catalog.movies_by_no(conn)
            for eid in new_events:
                matcher.match_event(conn, ev_store.get_event(conn, eid), rules, movies_map, s, finished)
    # 신호 방식이 켜져 있으면 날짜 목록은 엔진이 쌍별로 자주 확인하므로 여기서는 생략
    detail["date_lists"] = {"skipped": "신호 방식"} if s.signal_enabled else await _sync_dates(engine, request)
    with tx(conn):
        conn.execute("UPDATE catalog_syncs SET detail = ? WHERE id = (SELECT MAX(id) FROM catalog_syncs)",
                     (json.dumps(detail, ensure_ascii=False),))
    log.info("카탈로그 동기화 완료: 지역 %d, 극장 %d(추가 %d, 비활성 %d), 영화 %d(추가 %d, 비활성 %d), 새 특별관 영화 %d%s",
             len(regions), len(theaters), len(t_res["added"]), len(t_res["deactivated"]), len(all_items),
             len(m_res["added"]), len(m_res["deactivated"]), len(new_events), " (기준선)" if baseline is None else "")
    return {"ok": True, **detail}


def special_last_slot(now: datetime, settings) -> datetime | None:
    local = now.astimezone(settings.tz)
    best = None
    for day_offset in (0, -1):
        base = (local + timedelta(days=day_offset)).replace(second=0, microsecond=0)
        for t in settings.special_sync_times:
            hh, mm = (int(x) for x in t.split(":"))
            slot = base.replace(hour=hh, minute=mm)
            if slot <= local and (best is None or slot > best):
                best = slot
    return best


def special_due(conn, settings, now: datetime) -> bool:
    """특별관 영화 목록만 다시 받을 때인지 (본 동기화 06:10 외 하루 최대 3회, 시도 간 최소 3시간)."""
    if not settings.special_sync_times or catalog.last_successful_sync(conn) is None:
        return False
    last = max(filter(None, (from_iso(kv.get(conn, "special_last_attempt")), from_iso(kv.get(conn, "catalog_last_attempt")))),
               default=None)
    slot = special_last_slot(now, settings)
    if slot is None or (last and now - last < timedelta(hours=3)):
        return False
    return last is None or last < slot


async def run_special(engine) -> dict:
    """특별관 필터 목록(IMAX/SCREENX/4DX/DOLBY)만 받아 영화의 특별관 종류를 갱신한다. 요청 4건.
    낮에 특별관 목록에 새로 추가된 영화가 다음 날까지 점검에서 빠지지 않게 하기 위함."""
    conn, s = engine.conn, engine.s
    now = engine.clock()
    with tx(conn):
        kv.put(conn, "special_last_attempt", to_iso(now), now)
    detail: dict = {"requests": []}

    async def request(label, fn):
        await engine.wait_for_slot()
        t = engine.clock()
        engine.limiter.record(t.timestamp())
        res = await fn()
        with tx(conn):
            crawl.record_metric(conn, t, None, res.outcome.value, res.http_status, res.latency_ms, None, False, res.error,
                                endpoint="searchAtktTopPostrList")
        detail["requests"].append({"label": label, "outcome": res.outcome.value, "http_status": res.http_status})
        if res.outcome == Outcome.BLOCKED:
            await engine._enter_block(engine.clock(), f"특별관 목록 {label}: {res.error}")
            raise SyncAborted(f"{label} 차단")
        if res.outcome != Outcome.OK:
            raise SyncAborted(f"{label} 오류: {res.error}")
        return res.payload

    special: dict[str, set[str]] = {}
    items = {}
    try:
        for div, attr, typ in MOVIE_FILTERS:
            for it in parse_movies(await request(f"{typ} 영화", lambda d=div, a=attr: engine.client.movie_list(d, a)),
                                   require_min=False):
                special.setdefault(it.movie_no, set()).add(typ)
                items[it.movie_no] = it
    except (SyncAborted, ParseError) as e:
        log.warning("특별관 목록 갱신 실패: %s — 이전 목록을 계속 씁니다", e)
        with tx(conn):  # 관리자 화면에서 마지막 결과를 보이게
            kv.put(conn, "special_last_result", {"at": to_iso(engine.clock()), "ok": False, "error": str(e)}, engine.clock())
        return {"ok": False, "error": str(e), **detail}

    finished = engine.clock()
    from ..core.store import signal as sig_store
    new_events, changes = [], []
    with tx(conn):
        baseline = kv.get(conn, "catalog_baseline_at")
        for m in catalog.list_movies(conn):
            before = set(json.loads(m["special_types"] or "[]"))
            after = special.get(m["movie_no"], set())
            if before == after:
                continue
            conn.execute("UPDATE movies SET special_types = ?, updated_at = ? WHERE movie_no = ?",
                         (json.dumps(sorted(after)), to_iso(finished), m["movie_no"]))
            if after - before:
                sig_store.observe(conn, finished, "special_added", m["movie_no"], None, None, types=sorted(after - before))
            if before - after:
                sig_store.observe(conn, finished, "special_removed", m["movie_no"], None, None, types=sorted(before - after))
            changes.append((m["movie_no"], sorted(before), sorted(after)))
            if after and not before and m["first_special_seen_at"] is None:
                conn.execute("UPDATE movies SET first_special_seen_at = ? WHERE movie_no = ?", (to_iso(finished), m["movie_no"]))
                if baseline:
                    eid = ev_store.create_event(conn, kind="new_movie", dedup_key=f"newmovie:{m['movie_no']}",
                                                payload={"movie_no": m["movie_no"], "movie_name": m["name"],
                                                         "screen_types": sorted(after)}, now=finished, movie_no=m["movie_no"])
                    if eid:
                        new_events.append(eid)
        # 카탈로그에 아직 없는 영화가 특별관 목록에 나타나면 추가(다음 본 동기화에서 전체 목록과 맞춤)
        known = {m["movie_no"] for m in catalog.list_movies(conn)}
        for no, it in items.items():
            if no not in known:
                catalog.add_movie_from_list(conn, it, sorted(special[no]), finished)
                sig_store.observe(conn, finished, "special_added", no, None, None, types=sorted(special[no]), new_movie=True)
                if baseline:
                    eid = ev_store.create_event(conn, kind="new_movie", dedup_key=f"newmovie:{no}",
                                                payload={"movie_no": no, "movie_name": it.name,
                                                         "screen_types": sorted(special[no])}, now=finished, movie_no=no)
                    if eid:
                        new_events.append(eid)
        if changes:
            kv.put(conn, "catalog_version", int(kv.get(conn, "catalog_version", 0)) + 1, finished)
        kv.put(conn, "special_last_result",
               {"at": to_iso(finished), "ok": True, "changed": len(changes), "new_special": len(new_events)}, finished)
        if new_events:
            rules = rule_store.list_active(conn)
            movies_map = catalog.movies_by_no(conn)
            for eid in new_events:
                matcher.match_event(conn, ev_store.get_event(conn, eid), rules, movies_map, s, finished)
    log.info("특별관 목록 갱신: 바뀐 영화 %d편, 새 특별관 영화 %d편", len(changes), len(new_events))
    return {"ok": True, "changes": changes, "new_special": len(new_events), **detail}


def watched_pairs(conn, settings) -> list[tuple[str, str]]:
    """활성 규칙이 실제로 조회하는 (영화, 극장) 쌍."""
    rules = rule_store.list_active(conn)
    movies = catalog.movies_by_no(conn)
    theaters = catalog.theaters_by_code(conn)
    baseline = kv.get(conn, "catalog_baseline_at")
    pairs = set()
    for r in rules:
        for m in planner.rule_movies(r, movies, baseline):
            for t in r.theaters:
                if planner.theater_usable(theaters.get(t)):
                    pairs.add((m, t))
    return sorted(pairs)


async def _sync_dates(engine, request) -> dict:
    """감시 중인 (영화, 극장) 쌍의 예매 가능 날짜. 우선순위 계산에만 쓴다."""
    conn, s = engine.conn, engine.s
    pairs = watched_pairs(conn, s)
    todo = pairs[: s.date_list_max_pairs]
    out = {"pairs": len(pairs), "requested": 0, "ok": 0, "failed": 0, "skipped_over_cap": len(pairs) - len(todo)}
    for m, t in todo:
        out["requested"] += 1
        try:
            payload = await request("searchSiteScnscYmdListByMov", f"예매 가능 날짜 {m}/{t}",
                                    lambda m=m, t=t: engine.client.date_list(m, t))
            dates = parse_dates(payload)
        except (SyncAborted, ParseError) as e:
            out["failed"] += 1
            if engine.blocked_until(engine.clock()):
                out["aborted"] = str(e)
                break
            continue
        with tx(conn):
            catalog.save_bookable_dates(conn, m, t, dates, engine.clock())
        out["ok"] += 1
    if out["skipped_over_cap"]:
        log.warning("예매 가능 날짜: 감시 쌍 %d개 중 %d개만 받음(DATE_LIST_MAX_PAIRS)", len(pairs), len(todo))
    return out


async def _fail(engine, started, detail, reason: str) -> dict:
    conn = engine.conn
    now = engine.clock()
    with tx(conn):
        streak = int(kv.get(conn, "catalog_fail_streak", 0)) + 1
        kv.put(conn, "catalog_fail_streak", streak, now)
        detail["error"] = reason
        catalog.record_sync(conn, started, now, False, detail)
    log.warning("카탈로그 동기화 실패(%d회 연속): %s — 마지막 성공 데이터를 계속 씁니다", streak, reason)
    if streak >= 2:
        await engine.alerter.alert(conn, "catalog_fail", f"카탈로그 동기화 {streak}회 연속 실패: {reason}\n"
                                   "마지막으로 성공한 극장·영화 목록을 계속 씁니다.", now, throttle_sec=12 * 3600)
    return {"ok": False, **detail}
