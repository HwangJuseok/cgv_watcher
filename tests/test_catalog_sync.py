"""카탈로그 동기화 (CGV 목록 요청: 지역·극장, 영화, 특별관별 영화)."""
import copy
from datetime import timedelta

import pytest

from backend.core.cgv.catalog_parser import parse_movies, parse_regions
from backend.core.cgv.client import FetchResult, Outcome
from backend.core.cgv.parser import ParseError
from backend.core.store import catalog, kv
from backend.core.store import events as ev_store
from backend.worker import catalog_sync
from backend.worker.engine import Engine

from .conftest import MOVIES_ALL, MOVIES_IMAX, REGIONS, blocked, load_fixture, ok, seed_user


def test_parse_real_region_list():
    regions, theaters = parse_regions(load_fixture(REGIONS))
    assert [r.name for r in regions] == ["서울", "경기", "인천", "강원", "대전/충청", "대구", "부산/울산", "경상", "광주/전라/제주"]
    assert len(theaters) == 171
    by = {t.code: t for t in theaters}
    # 0013은 CGV 공식 목록상 용산아이파크몰이고, 씨네드쉐프 용산(P013)은 별도 극장
    assert by["0013"].name == "용산아이파크몰" and by["P013"].name == "씨네드쉐프 용산"
    assert by["0059"].name == "영등포타임스퀘어" and by["0013"].region_cd == "01"


def test_parse_real_movie_lists():
    allm = parse_movies(load_fixture(MOVIES_ALL), require_min=True)
    assert len(allm) == 99 and any(m.movie_no == "30001323" and m.name == "오디세이" for m in allm)
    imax = parse_movies(load_fixture(MOVIES_IMAX), require_min=False)
    assert [m.movie_no for m in imax][:1] == ["30001790"]


def test_suspiciously_small_lists_rejected():
    p = copy.deepcopy(load_fixture(REGIONS))
    for r in p["data"]:
        r["siteList"] = r["siteList"][:2]
    with pytest.raises(ParseError):
        parse_regions(p)
    with pytest.raises(ParseError):
        parse_movies({"statusCode": 0, "data": [{"movNo": "1", "movNm": "x"}]}, require_min=True)


def make_engine(conn, settings, fake_cgv, alerter, clock):
    async def sleep(sec):
        clock.advance(seconds=sec)
    return Engine(conn, settings, fake_cgv, alerter, clock=clock, sleep=sleep)


async def test_first_sync_is_baseline_then_new_special_movie_alert(conn, settings, clock, fake_cgv, alerter):
    u_on = seed_user(conn, "111", new_movie_alert=True)
    u_off = seed_user(conn, "222", new_movie_alert=False)
    eng = make_engine(conn, settings, fake_cgv, alerter, clock)
    assert eng.catalog_due()
    r = await eng.sync_catalog()
    assert r["ok"] and r["baseline"] and r["theaters"] == 171 and r["movies"] == 99 and r["movies_IMAX"] == 5
    assert [c[0] for c in fake_cgv.calls] == ["searchRegnList"] + ["searchAtktTopPostrList"] * 5
    assert catalog.get_theater(conn, "0013")["region"] == "서울"
    assert catalog.get_movie(conn, "30001790")["special_types"] == '["IMAX"]'
    assert ev_store.event_counts(conn, clock() - timedelta(days=1)) == {}  # 기준선: 새 영화 알림 없음
    # 요청 6건 모두 지표에 endpoint별로 기록, 최소 간격 준수
    rows = conn.execute("SELECT endpoint, outcome, ts FROM crawl_metrics ORDER BY id").fetchall()
    assert [x[0] for x in rows] == ["searchRegnList"] + ["searchAtktTopPostrList"] * 5
    assert all(x[1] == "ok" for x in rows)

    # 다음 날: IMAX 목록에 새 영화가 생기고, 전체 목록에서 한 편이 빠짐
    clock.advance(days=1)
    new_imax = copy.deepcopy(load_fixture(MOVIES_IMAX))
    new_imax["data"].append({"coCd": "A420", "movNo": "30009999", "movNm": "새 IMAX 영화", "atktRate": "1.0"})
    allm = copy.deepcopy(load_fixture(MOVIES_ALL))
    removed = allm["data"].pop()["movNo"]
    fake_cgv.catalog = {("CUST_EXPO_MOVTYP_CD", "04"): ok(new_imax), ("", ""): ok(allm)}
    assert eng.catalog_due()
    r = await eng.sync_catalog()
    assert r["ok"] and not r["baseline"] and removed in r["movies_deactivated"]
    assert [x[0] for x in r["new_special"]] == ["30009999"]
    assert catalog.get_movie(conn, removed)["active"] == 0  # 비활성(이력 유지)
    users_notified = {x[0] for x in conn.execute(
        "SELECT n.user_id FROM notifications n JOIN events e ON e.id = n.event_id WHERE e.kind = 'new_movie'")}
    assert users_notified == {u_on["id"]} and u_off["id"] not in users_notified


async def test_sync_schedule_is_low_frequency(conn, settings, clock, fake_cgv, alerter):
    eng = make_engine(conn, settings, fake_cgv, alerter, clock)
    await eng.sync_catalog()  # 12/05 21:00 KST: 카탈로그가 없어서 시작하자마자 1회
    # 다음 예정 시각(12/06 06:10 KST = 12/05 21:10 UTC) 전에는 돌지 않음
    for h in range(1, 10):
        assert not eng.catalog_due(clock() + timedelta(hours=h)), h
    assert eng.catalog_due(clock().replace(hour=21, minute=11))

    # 이틀 동안 10분마다 확인해도 동기화는 하루 1회(예정 시각 06:10)만
    runs = []
    for _ in range(6 * 48):
        clock.advance(minutes=10)
        if eng.catalog_due():
            runs.append(clock().astimezone(settings.tz))
            await eng.sync_catalog()
    assert [f"{t:%m/%d %H:%M}" for t in runs] == ["12/06 06:10", "12/07 06:10"]
    calls_per_sync = 6
    assert len(fake_cgv.calls) == calls_per_sync * 3


async def test_sync_failure_keeps_last_data_and_alerts(conn, settings, clock, fake_cgv, alerter):
    eng = make_engine(conn, settings, fake_cgv, alerter, clock)
    assert (await eng.sync_catalog())["ok"]
    before = len(catalog.list_theaters(conn))
    fake_cgv.catalog = {("", ""): FetchResult(Outcome.ERROR, 500, None, 30, "HTTP 500")}
    for i in range(2):
        clock.advance(days=1)
        r = await eng.sync_catalog()
        assert not r["ok"] and "전체 영화" in r["error"]
    assert len(catalog.list_theaters(conn)) == before  # 마지막 성공 데이터 유지
    assert catalog.get_movie(conn, "30001323")["active"] == 1
    assert [k for k, _ in alerter.sent].count("catalog_fail") == 1  # 2회 연속 실패에서 경고
    assert kv.get(conn, "catalog_fail_streak") == 2


async def test_sync_blocked_enters_backoff(conn, settings, clock, fake_cgv, alerter):
    fake_cgv.catalog = {"regions": blocked()}
    eng = make_engine(conn, settings, fake_cgv, alerter, clock)
    r = await eng.sync_catalog()
    assert not r["ok"] and eng.blocked_until(clock())
    assert len(fake_cgv.calls) == 1  # 차단 뒤 나머지 목록 요청은 보내지 않음
    assert not eng.catalog_due()  # 백오프 중에는 동기화도 하지 않음


async def test_sync_requests_respect_rate_limiter(conn, settings, clock, fake_cgv, alerter):
    eng = make_engine(conn, settings, fake_cgv, alerter, clock)
    await eng.sync_catalog()
    ts = [catalog_sync.from_iso(x[0]).timestamp() for x in conn.execute("SELECT ts FROM crawl_metrics ORDER BY id")]
    assert all(b - a >= settings.request_min_interval_sec - 1e-6 for a, b in zip(ts, ts[1:]))


async def test_theater_removed_from_list_is_deactivated(conn, settings, clock, fake_cgv, alerter):
    eng = make_engine(conn, settings, fake_cgv, alerter, clock)
    await eng.sync_catalog()
    regs = copy.deepcopy(load_fixture(REGIONS))
    regs["data"][0]["siteList"] = [s for s in regs["data"][0]["siteList"] if s["siteNo"] != "0056"]
    fake_cgv.catalog = {"regions": ok(regs)}
    clock.advance(days=1)
    r = await eng.sync_catalog()
    assert r["theaters_deactivated"] == ["0056"]
    assert catalog.get_theater(conn, "0056")["active"] == 0
    assert "0056" not in {t["code"] for t in catalog.list_theaters(conn)}


async def test_date_lists_fetched_per_watched_pair(conn, settings, clock, fake_cgv, alerter):
    from dataclasses import replace

    from .conftest import make_rule, seed_catalog
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], movies=["30001790"], theaters=["0013", "0059"], date_cond={"kind": "all"})
    make_rule(conn, u["id"], movies=["30001790"], theaters=["0013"], date_cond={"kind": "weekends"})  # 같은 쌍은 1번만
    fake_cgv.catalog[("dates", "30001790", "0013")] = ok(load_fixture("searchSiteScnscYmdListByMov_dune3_0013_20261205.json"))
    fake_cgv.catalog[("dates", "30001790", "0059")] = FetchResult(Outcome.ERROR, 500, None, 30, "HTTP 500")
    eng = make_engine(conn, settings, fake_cgv, alerter, clock)
    clock.advance(days=1)
    r = await eng.sync_catalog()
    assert r["ok"] and r["date_lists"] == {"pairs": 2, "requested": 2, "ok": 1, "failed": 1, "skipped_over_cap": 0}
    date_calls = [c for c in fake_cgv.calls if c[0] == "searchSiteScnscYmdListByMov"]
    assert date_calls == [("searchSiteScnscYmdListByMov", "30001790", "0013"), ("searchSiteScnscYmdListByMov", "30001790", "0059")]
    fresh = catalog.fresh_bookable_dates(conn, clock(), settings.date_list_max_age_hours)
    assert fresh == {("30001790", "0013"): {"20261216", "20261217", "20261218", "20261219", "20261220", "20261221", "20261222"}}
    # 오래된 정보는 쓰지 않는다
    assert catalog.fresh_bookable_dates(conn, clock() + timedelta(hours=37), settings.date_list_max_age_hours) == {}
    # 상한: 쌍 수가 많으면 상한까지만 요청
    eng.s = replace(settings, date_list_max_pairs=1)
    clock.advance(days=1)
    r = await eng.sync_catalog()
    assert r["date_lists"]["requested"] == 1 and r["date_lists"]["skipped_over_cap"] == 1


async def test_date_list_lowers_priority_in_engine(conn, settings, clock, fake_cgv, alerter):
    from .conftest import make_rule, seed_catalog
    from backend.core.store import crawl
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], movies=["30001790"], theaters=["0013"], date_cond={"kind": "all"})
    fake_cgv.catalog[("dates", "30001790", "0013")] = ok(load_fixture("searchSiteScnscYmdListByMov_dune3_0013_20261205.json"))
    eng = make_engine(conn, settings, fake_cgv, alerter, clock)
    eng.replan(clock(), force=True)
    before = {k[2]: v["priority"] for k, v in crawl.all_targets(conn).items()}
    clock.advance(days=1)
    await eng.sync_catalog()
    eng.replan(clock(), force=True)
    after = {k[2]: v["priority"] for k, v in crawl.all_targets(conn).items()}
    assert before["20261216"] == "cold" and after["20261216"] == "cold"
    assert after["20261223"] == "hot" and after["20261224"] == "hot"  # 공개된 마지막 날(12/22) 다음 1~2일
    assert after["20261207"] == "cold" and before["20261207"] == "warm"  # 공개 범위 안인데 상영 없는 날


async def test_special_lists_refreshed_three_extra_times_a_day(conn, settings, clock, fake_cgv, alerter):
    """본 동기화(06:10) 외에 11:10·15:10·19:10 특별관 목록만 다시 받는다(요청 4건씩).
    낮에 IMAX 목록에 새로 오른 영화가 그날 바로 반영되고, 새 특별관 영화 알림이 나간다."""
    u = seed_user(conn, "111", new_movie_alert=True)
    eng = make_engine(conn, settings, fake_cgv, alerter, clock)
    await eng.sync_catalog()  # 12/05 21:00 KST 기준선
    runs = []
    for _ in range(6 * 24):  # 하루 동안 10분마다 확인
        clock.advance(minutes=10)
        if eng.catalog_due():
            await eng.sync_catalog()
            runs.append(("full", f"{clock().astimezone(settings.tz):%H:%M}"))
        elif eng.special_due():
            if len([r for r in runs if r[0] == "special"]) == 1:  # 두 번째 특별관 갱신 직전에 IMAX 목록에 새 영화
                p = copy.deepcopy(load_fixture(MOVIES_IMAX))
                p["data"].append({"coCd": "A420", "movNo": "30001943", "movNm": "어벤져스-둠스데이"})
                fake_cgv.catalog[("CUST_EXPO_MOVTYP_CD", "04")] = ok(p)
            r = await eng.sync_special()
            runs.append(("special", f"{clock().astimezone(settings.tz):%H:%M}"))
    assert runs == [("full", "06:10"), ("special", "11:10"), ("special", "15:10"), ("special", "19:10")]
    assert "IMAX" in catalog.get_movie(conn, "30001943")["special_types"]
    from backend.core.store import kv
    last = kv.get(conn, "special_last_result")  # 관리자 화면용 마지막 결과
    assert last["ok"] is True and last["at"].startswith(f"{clock():%Y-%m-%d}")
    # 이 가짜 세계에서는 4DX·SCREENX 목록이 비어 있어 둠스데이는 기준선 때 특별관 영화가 아니었다
    # → 낮에 IMAX 목록에 오른 순간 '새 특별관 영화'. 카탈로그에 없던 영화(30008888)도 마찬가지
    p = copy.deepcopy(load_fixture(MOVIES_IMAX))
    p["data"].append({"coCd": "A420", "movNo": "30008888", "movNm": "새 IMAX 영화"})
    fake_cgv.catalog[("CUST_EXPO_MOVTYP_CD", "04")] = ok(p)
    clock.advance(days=1)
    clock.t = clock.t.replace(hour=2, minute=11)  # 11:11 KST
    assert eng.special_due()
    r = await eng.sync_special()
    assert r["ok"] and catalog.get_movie(conn, "30008888")["special_types"] == '["IMAX"]'
    got = [x[0] for x in conn.execute(
        "SELECT e.movie_no FROM notifications n JOIN events e ON e.id = n.event_id WHERE n.user_id = ? AND e.kind = 'new_movie'",
        (u["id"],))]
    assert sorted(got) == ["30001943", "30008888"]
