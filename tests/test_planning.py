"""요청 계획(합치기·제외·우선순위)과 전체 속도 상한."""
from datetime import date, timedelta

import pytest

from backend.core import planner
from backend.core.ratelimit import RateLimiter
from backend.core.store import rules as rule_store
from backend.worker.engine import Engine

from .conftest import make_rule, odyssey_payload, ok, seed_catalog, seed_user

TODAY = date(2026, 12, 5)


def test_targets_are_deduplicated_across_rules(conn, settings):
    seed_catalog(conn)
    u1, u2 = seed_user(conn, "1"), seed_user(conn, "2")
    make_rule(conn, u1["id"], screen_types=["IMAX"], date_cond={"kind": "dates", "dates": ["20261206", "20261207"]})
    make_rule(conn, u2["id"], screen_types=["SCREENX"], theaters=["0013", "0059"], date_cond={"kind": "dates", "dates": ["20261206"]})
    from backend.core.store import catalog
    targets = planner.compute_targets(rule_store.list_active(conn), catalog.movies_by_no(conn), catalog.theaters_by_code(conn), TODAY, 21, [])
    assert sorted(targets) == [("30001323", "0013", "20261206"), ("30001323", "0013", "20261207"), ("30001323", "0059", "20261206")]
    assert targets[("30001323", "0013", "20261206")].screen_types == {"IMAX", "SCREENX"}


def test_past_dates_excluded(conn, settings):
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], date_cond={"kind": "dates", "dates": ["20261204", "20261205"]})
    from backend.core.store import catalog
    targets = planner.compute_targets(rule_store.list_active(conn), catalog.movies_by_no(conn), catalog.theaters_by_code(conn), TODAY, 21, [])
    assert sorted(targets) == [("30001323", "0013", "20261205")]


def _open(typ, start="1900", d="20261206"):
    return {"movie_no": "30001323", "theater_code": "0013", "scn_date": d, "screen_type": typ, "start_tm": start}


def test_fully_open_once_target_excluded_but_every_kept(conn, settings):
    seed_catalog(conn)
    u = seed_user(conn)
    r = make_rule(conn, u["id"], screen_types=["IMAX"])
    from backend.core.store import catalog
    movies = catalog.movies_by_no(conn)
    theaters = catalog.theaters_by_code(conn)
    assert planner.compute_targets([r], movies, theaters, TODAY, 21, [_open("IMAX")]) == {}
    # 시간대 조건을 못 맞추면 아직 볼 이유가 있다
    r2 = make_rule(conn, u["id"], screen_types=["IMAX"], time_from="2000")
    assert list(planner.compute_targets([r2], movies, theaters, TODAY, 21, [_open("IMAX", "1900")]))
    # every 규칙은 새 회차를 봐야 하므로 남긴다
    r3 = make_rule(conn, u["id"], screen_types=["IMAX"], notify_mode="every")
    assert list(planner.compute_targets([r3], movies, theaters, TODAY, 21, [_open("IMAX")]))
    # 다른 종류만 열렸으면 남긴다
    assert list(planner.compute_targets([r], movies, theaters, TODAY, 21, [_open("SCREENX")]))


def test_paused_rule_not_planned(conn, settings, clock):
    seed_catalog(conn)
    u = seed_user(conn)
    r = make_rule(conn, u["id"])
    rule_store.set_status(conn, r.id, "paused", clock())
    from backend.core.store import catalog
    assert planner.compute_targets(rule_store.list_active(conn), catalog.movies_by_no(conn), catalog.theaters_by_code(conn), TODAY, 21, []) == {}


def test_all_new_mode_only_new_special_movies_after_baseline(conn, settings, clock):
    """'새로 등록되는 특별관 영화 전부': 기준선(첫 동기화) 이후, 규칙 생성 이후 카탈로그에 들어왔고
    CGV 특별관 목록에서 규칙이 고른 종류가 확인된 영화만 조회한다."""
    from backend.core.cgv.catalog_parser import MovieItem
    from backend.core.store import catalog, kv
    seed_catalog(conn, special={"30001790": {"IMAX"}})  # 기준선 때 이미 있던 IMAX 영화(듄-파트 3)
    u = seed_user(conn)
    clock.advance(minutes=1)
    r = make_rule(conn, u["id"], now=clock(), movie_mode="all_new", movies=[], screen_types=["IMAX"], date_cond={"kind": "all"})
    th = catalog.theaters_by_code(conn)
    base = kv.get(conn, "catalog_baseline_at")
    assert planner.compute_targets([r], catalog.movies_by_no(conn), th, TODAY, 3, [], base) == {}

    clock.advance(minutes=1)
    items = [MovieItem("30009999", "새 IMAX 영화", None, 0), MovieItem("30008888", "새 일반 영화", None, 1)]
    catalog.sync_movies(conn, items, {"30009999": {"IMAX"}}, clock())
    targets = planner.compute_targets([r], catalog.movies_by_no(conn), th, TODAY, 3, [], base)
    assert {k[0] for k in targets} == {"30009999"} and len(targets) == 3


def test_inactive_or_review_items_not_planned(conn, settings, clock):
    from backend.core.store import catalog
    seed_catalog(conn)
    u = seed_user(conn)
    r = make_rule(conn, u["id"], theaters=["0013", "0059"])
    conn.execute("UPDATE theaters SET active = 0 WHERE code = '0059'")
    targets = planner.compute_targets([r], catalog.movies_by_no(conn), catalog.theaters_by_code(conn), TODAY, 21, [])
    assert {k[1] for k in targets} == {"0013"}
    conn.execute("UPDATE movies SET active = 0 WHERE movie_no = '30001323'")
    assert planner.compute_targets([r], catalog.movies_by_no(conn), catalog.theaters_by_code(conn), TODAY, 21, []) == {}


def test_priority_levels():
    f = {("m", "t"): "20261210"}
    sched = {("m", "t", "20261210")}
    assert planner.priority_for(("m", "t", "20261211"), TODAY, f, sched) == "hot"
    assert planner.priority_for(("m", "t", "20261212"), TODAY, f, sched) == "hot"
    assert planner.priority_for(("m", "t", "20261210"), TODAY, f, sched) == "cold"  # 이미 일정 공개
    assert planner.priority_for(("m", "t", "20261208"), TODAY, f, sched) == "cold"  # 공개 범위 안의 빈 날
    assert planner.priority_for(("m", "t", "20261215"), TODAY, f, sched) == "cold"
    assert planner.priority_for(("m", "t", "20261225"), TODAY, f, sched) == "far"
    # 회차 정보가 없는 조합은 날짜 거리로
    assert planner.priority_for(("x", "t", "20261208"), TODAY, f, sched) == "warm"
    assert planner.priority_for(("x", "t", "20261215"), TODAY, f, sched) == "cold"
    assert planner.priority_for(("x", "t", "20261231"), TODAY, f, sched) == "far"


def test_priority_uses_bookable_dates():
    """예매 가능 날짜(하루 1회 동기화)가 있으면 스냅샷이 없어도: 공개된 날짜는 cold, 그 다음 1~2일은 hot."""
    bookable = {("30001790", "0013"): {"20261216", "20261217", "20261218"}}
    pr = lambda d: planner.priority_for(("30001790", "0013", d), TODAY, {}, set(), bookable)
    assert [pr(d) for d in ("20261208", "20261216", "20261218", "20261219", "20261220", "20261223", "20261230")] == \
        ["cold", "cold", "cold", "hot", "hot", "cold", "far"]
    # 날짜 정보가 없을 때(이전 방식)와 비교: 12/08은 warm(7일 이내), 12/16은 cold(8~14일)
    assert planner.priority_for(("30001790", "0013", "20261208"), TODAY, {}, set()) == "warm"


def test_interval_backoff_for_unchanged(settings):
    assert planner.interval_for("hot", 0, settings) == settings.interval_hot_sec
    assert planner.interval_for("hot", 100, settings) == settings.interval_hot_sec * 2
    assert planner.interval_for("far", 100, settings) == settings.interval_max_sec


def test_rate_limiter_never_exceeds():
    rl = RateLimiter(min_interval=3.0, max_per_hour=10)
    t, sent = 0.0, []
    while t < 7200:
        if rl.wait_time(t) == 0:
            rl.record(t)
            sent.append(t)
        t += 0.5
    for a, b in zip(sent, sent[1:]):
        assert b - a >= 3.0
    for i in range(len(sent)):
        assert sum(1 for x in sent if sent[i] - 3600 < x <= sent[i]) <= 10
    with pytest.raises(RuntimeError):
        rl.record(sent[-1] + 0.1)


def test_rate_limiter_restored_from_history():
    rl = RateLimiter(3.0, 5, history=[100.0, 200.0, 300.0, 400.0, 500.0])
    assert rl.wait_time(600.0) == pytest.approx(100.0 + 3600 - 600.0)


def test_min_interval_cannot_be_lower_than_legacy():
    from backend.core.config import load_settings
    with pytest.raises(ValueError):
        load_settings({"CGV_REQUEST_MIN_INTERVAL_SEC": "1.0"}, dotenv=False)


async def test_engine_requests_obey_limits(conn, settings, clock, fake_cgv, alerter):
    """대상이 많아도 실제 요청 간격·시간당 건수가 설정을 넘지 않는다."""
    from dataclasses import replace
    s = replace(settings, max_requests_per_hour=20, request_min_interval_sec=3.0)
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], theaters=["0013", "0059"], movies=["30001323", "30001192"], date_cond={"kind": "all"})
    eng = Engine(conn, s, fake_cgv, alerter, clock=clock)
    times = []
    for _ in range(3000):  # 2시간 남짓을 1초 단위로 시뮬레이션
        eng.replan(clock())
        if await eng.poll_once():
            times.append(clock().timestamp())
        clock.advance(seconds=1)
    assert times, "요청이 없음"
    assert all(b - a >= 3.0 for a, b in zip(times, times[1:]))
    assert max(sum(1 for x in times if t - 3600 < x <= t) for t in times) <= 20


async def test_block_backoff_and_alert(conn, settings, clock, fake_cgv, alerter):
    from .conftest import blocked
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], date_cond={"kind": "dates", "dates": ["20261206", "20261207"]})
    fake_cgv.default = blocked()
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    eng.replan(clock())
    r = await eng.poll_once()
    assert r["outcome"] == "blocked"
    until = eng.blocked_until(clock())
    assert until and (until - clock()).total_seconds() == settings.block_backoff_base_sec
    assert any(k.startswith("block:") for k, _ in alerter.sent)

    # 백오프 동안은 어떤 요청도 보내지 않는다 (규칙이 새로 생겨도)
    calls = len(fake_cgv.calls)
    make_rule(conn, u["id"], date_cond={"kind": "dates", "dates": ["20261208"]})
    for _ in range(60):
        clock.advance(seconds=25)
        eng.replan(clock())
        assert await eng.poll_once() is None
    assert len(fake_cgv.calls) == calls

    # 백오프 뒤 다시 차단되면 대기 시간이 두 배
    clock.t = until + timedelta(seconds=1)
    eng.replan(clock())
    r = await eng.poll_once()
    assert r["outcome"] == "blocked" and len(fake_cgv.calls) == calls + 1
    until2 = eng.blocked_until(clock())
    assert (until2 - clock()).total_seconds() == settings.block_backoff_base_sec * 2

    # 복구되면 해제 알림, 단계 초기화
    fake_cgv.default = ok(odyssey_payload())
    clock.t = until2 + timedelta(seconds=1)
    for _ in range(100):
        eng.replan(clock())
        r = await eng.poll_once()
        if r:
            break
        clock.advance(seconds=5)
    assert r["outcome"] == "ok" and eng.blocked_until(clock()) is None
    assert any(k == "block:cleared" for k, _ in alerter.sent)
    assert eng.block_state() is None


async def test_error_streak_triggers_backoff(conn, settings, clock, fake_cgv, alerter):
    from backend.core.cgv.client import FetchResult, Outcome
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], date_cond={"kind": "all"})
    fake_cgv.default = FetchResult(Outcome.ERROR, 200, {"statusCode": 99}, 30, "statusCode=99")
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    for _ in range(500):
        eng.replan(clock())
        await eng.poll_once()
        if eng.blocked_until(clock()):
            break
        clock.advance(seconds=5)
    assert eng.blocked_until(clock()), "연속 오류인데 백오프하지 않음"
    assert len(fake_cgv.calls) == settings.error_streak_block_threshold


async def test_replan_keeps_error_backoff(conn, settings, clock, fake_cgv, alerter):
    from backend.core.cgv.client import FetchResult, Outcome
    from backend.core.store import crawl
    from backend.core.timeutil import from_iso
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"])
    fake_cgv.default = FetchResult(Outcome.ERROR, 500, None, 30, "HTTP 500")
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    eng.replan(clock())
    await eng.poll_once()
    key = ("30001323", "0013", "20261206")
    due_after_error = crawl.get_target(conn, key)["next_due_at"]
    clock.advance(minutes=6)
    eng.replan(clock(), force=True)
    assert crawl.get_target(conn, key)["next_due_at"] == due_after_error
    t = crawl.get_target(conn, key)
    assert (from_iso(t["next_due_at"]) - from_iso(t["last_polled_at"])).total_seconds() == t["interval_sec"] * 2


def test_overload_scheduling_prefers_hot_without_starving_others():
    """수요가 상한을 넘을 때(6시간, 시간당 120건): hot이 훨씬 자주 조회되지만 far도 굶지 않는다."""
    from datetime import datetime, timezone

    from backend.core.timeutil import to_iso
    t0 = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    intervals = {"hot": 60, "warm": 180, "cold": 600, "far": 1800}
    targets = [{"key": f"{p}{i}", "priority": p, "interval_sec": intervals[p], "next_due_at": to_iso(t0)}
               for p, n in (("hot", 6), ("cold", 49), ("far", 8)) for i in range(n)]
    polls = {t["key"]: [] for t in targets}
    fq = planner.FairQueue()
    for step in range(6 * 120):  # 30초마다 1건 = 시간당 120건
        now = t0 + timedelta(seconds=30 * step)
        due = [t for t in targets if t["next_due_at"] <= to_iso(now)]
        t = fq.pick(due, lambda x: x["key"])
        if t:
            polls[t["key"]].append(now)
            t["next_due_at"] = to_iso(now + timedelta(seconds=t["interval_sec"]))
    per = {p: [len(v) for k, v in polls.items() if k.startswith(p)] for p in intervals if p != "warm"}
    assert min(per["hot"]) >= 6 * max(per["cold"])  # hot이 훨씬 자주 (가중치 16:2)
    assert min(per["cold"]) >= 1 and min(per["far"]) >= 1  # 굶지 않음
    assert sum(len(v) for v in polls.values()) <= 6 * 120


def test_default_cap_is_120():
    from backend.core.config import load_settings
    assert load_settings({}, dotenv=False).max_requests_per_hour == 120
