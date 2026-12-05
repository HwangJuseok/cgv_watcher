"""날짜 목록 신호 방식: 새 날짜만 즉시 조회, 공개된 날짜만 점검, 섞임·실패 시 현행 방식, 회차 조회 상한."""
from dataclasses import replace
from datetime import timedelta

from backend.core.cgv.client import FetchResult, Outcome
from backend.core.store import crawl
from backend.core.store import signal as sig_store
from backend.worker.engine import Engine

from .conftest import blocked, load_fixture, make_rule, odyssey_payload, ok, own_rows, seed_catalog, seed_user

DUNE, DOOMS = "30001790", "30001943"
IMAX = dict(tcscnsGradCd="03", tcscnsGradNm="아이맥스", sascnsGradCd="01", movkndDsplNm="IMAX LASER 2D")


def dates_payload(*ds):
    return {"statusCode": 0, "statusMessage": "조회 되었습니다.", "data": [{"scnYmd": d, "hldyYn": "N"} for d in ds]}


def dune_imax(d):
    p = odyssey_payload(**IMAX)
    for it in p["data"]:
        it.update(movNo=DUNE, movNm="듄-파트 3", scnYmd=d)
    return ok(p)


def setup(conn, settings, fake_cgv, clock, alerter, **kw):
    s = replace(settings, signal_enabled=True, **kw)
    seed_catalog(conn, special={DUNE: {"IMAX", "4DX"}, DOOMS: {"4DX", "SCREENX"}})
    u = seed_user(conn)
    return s, u, Engine(conn, s, fake_cgv, alerter, clock=clock)


async def run_for(eng, clock, seconds, step=5):
    out = []
    for _ in range(int(seconds / step)):
        eng.replan(clock())
        r = await eng.poll_once()
        if r:
            out.append(r)
        clock.advance(seconds=step)
    return out


def sch_calls(fake):
    return [c for c in fake.calls if len(c) == 3 and c[0].isdigit()]


async def test_only_open_dates_polled_then_new_date_triggers(conn, settings, clock, fake_cgv, alerter):
    s, u, eng = setup(conn, settings, fake_cgv, clock, alerter)
    make_rule(conn, u["id"], movies=[DUNE], theaters=["0013"], date_cond={"kind": "all"}, notify_mode="every")
    fake_cgv.default = own_rows(tcscnsGradCd="01", sascnsGradCd="01", movkndDsplNm="2D")  # 일반관만 열린 상태
    fake_cgv.catalog[("dates", DUNE, "0013")] = ok(dates_payload("20261216", "20261217"))
    fake_cgv.queue((DUNE, "0013", "20261218"), dune_imax("20261218"))
    await run_for(eng, clock, 600)
    # 21일 중 일정이 공개된 2일만 회차 조회(첫 조회 = trigger), 나머지 19일은 날짜 목록이 지켜봄
    assert sorted({c[2] for c in sch_calls(fake_cgv)}) == ["20261216", "20261217"]
    assert {t[2] for t in crawl.all_targets(conn)} == {"20261216", "20261217"}

    # 새 날짜(12/18)가 목록에 나타나면 그 날짜만 바로 조회
    fake_cgv.catalog[("dates", DUNE, "0013")] = ok(dates_payload("20261216", "20261217", "20261218"))
    n_before = len(sch_calls(fake_cgv))
    out = await run_for(eng, clock, 600)
    new_calls = sch_calls(fake_cgv)[n_before:]
    assert [c[2] for c in new_calls][:1] == ["20261218"]
    obs = sig_store.list_observations(conn, clock() - timedelta(days=1))
    assert any(o["kind"] == "date_added" and o["scn_date"] == "20261218" for o in obs)
    det = [o for o in obs if o["kind"] == "detected" and o["scn_date"] == "20261218"]
    assert det and det[0]["detail"]["path"] == "trigger" and det[0]["detail"]["since_listed_sec"] < 60
    assert any(r.get("kind") == "date_list" for r in out)


async def test_implausible_special_not_swept(conn, settings, clock, fake_cgv, alerter):
    """둠스데이는 CGV IMAX 목록에 없음 → IMAX 규칙의 공개 날짜도 회차 조회하지 않는다."""
    s, u, eng = setup(conn, settings, fake_cgv, clock, alerter)
    make_rule(conn, u["id"], movies=[DOOMS], theaters=["0013"], screen_types=["IMAX"], date_cond={"kind": "all"})
    fake_cgv.default = own_rows(tcscnsGradCd="01", sascnsGradCd="01", movkndDsplNm="2D")
    fake_cgv.catalog[("dates", DOOMS, "0013")] = ok(dates_payload("20261206", "20261207"))
    await run_for(eng, clock, 900)
    assert sch_calls(fake_cgv) == []
    # 같은 영화라도 4DX 규칙(목록에 있음)이면 점검한다
    make_rule(conn, u["id"], movies=[DOOMS], theaters=["0013"], screen_types=["4DX"], date_cond={"kind": "all"})
    await run_for(eng, clock, 300)
    assert sorted({c[2] for c in sch_calls(fake_cgv)}) == ["20261206", "20261207"]


async def test_mixed_date_list_falls_back(conn, settings, clock, fake_cgv, alerter):
    """실제 사례: 오디세이×0013 날짜 목록 = P013 날짜 목록, 0013 회차는 P013 행뿐 → 섞임 → 현행 방식."""
    s, u, eng = setup(conn, settings, fake_cgv, clock, alerter)
    make_rule(conn, u["id"], movies=["30001323"], theaters=["0013"], screen_types=["TEMPUR"], date_cond={"kind": "all"})
    fake_cgv.catalog[("dates", "30001323", "0013")] = ok(dates_payload("20261206"))
    fake_cgv.queue(("30001323", "0013", "20261206"), ok(load_fixture("searchSchByMov_odyssey_0013_20261206_2d_only.json")))
    await run_for(eng, clock, 300)
    row = sig_store.get(conn, "30001323", "0013")
    assert row["mixed_until"] and "P013" in row["mixed_reason"]
    eng.replan(clock(), force=True)
    # 섞인 쌍은 현행 방식: 공개 안 된 날짜까지 우선순위 조회 대상
    assert len(crawl.all_targets(conn)) == 21
    assert alerter.sent == []  # 섞임은 경고 대상 아님(정상 대기 상태 처리와 같은 원칙)


async def test_date_list_failure_falls_back_and_recovers(conn, settings, clock, fake_cgv, alerter):
    s, u, eng = setup(conn, settings, fake_cgv, clock, alerter)
    make_rule(conn, u["id"], movies=[DUNE], theaters=["0013"], date_cond={"kind": "all"}, notify_mode="every")
    rows_1216 = own_rows(tcscnsGradCd="01", sascnsGradCd="01", movkndDsplNm="2D")
    empty = ok(load_fixture("searchSchByMov_empty_data.json"))
    fake_cgv.default = lambda key: rows_1216(key) if key[2] == "20261216" else empty  # 실제로 12/16만 일정 있음
    fake_cgv.catalog[("dates", DUNE, "0013")] = FetchResult(Outcome.ERROR, 500, None, 30, "HTTP 500")
    await run_for(eng, clock, 60)
    assert sig_store.get(conn, DUNE, "0013")["status"] == "failed"
    assert any(k == "datelist_fallback" for k, _ in alerter.sent)
    eng.replan(clock(), force=True)
    assert len(crawl.all_targets(conn)) == 21  # 현행 방식으로 전환
    fake_cgv.catalog[("dates", DUNE, "0013")] = ok(dates_payload("20261216"))
    await run_for(eng, clock, 3600)
    assert sig_store.get(conn, DUNE, "0013")["status"] == "ok"
    eng.replan(clock(), force=True)
    assert {t[2] for t in crawl.all_targets(conn)} == {"20261216"}  # 복구 후 신호 방식


async def test_date_list_blocked_enters_backoff(conn, settings, clock, fake_cgv, alerter):
    s, u, eng = setup(conn, settings, fake_cgv, clock, alerter)
    make_rule(conn, u["id"], movies=[DUNE], theaters=["0013"], date_cond={"kind": "all"})
    fake_cgv.catalog[("dates", DUNE, "0013")] = blocked()
    await run_for(eng, clock, 30)
    assert eng.blocked_until(clock()) and any(k.startswith("block:") for k, _ in alerter.sent)


async def test_requests_stay_well_below_caps(conn, settings, clock, fake_cgv, alerter):
    """3쌍 × 21일: 상한(120)을 채우지 않는다. 회차 조회는 60/시간 이하."""
    s, u, eng = setup(conn, settings, fake_cgv, clock, alerter)
    make_rule(conn, u["id"], movies=[DUNE], theaters=["0013"], date_cond={"kind": "all"}, notify_mode="every")
    make_rule(conn, u["id"], movies=[DOOMS], theaters=["0059"], screen_types=["SCREENX"], date_cond={"kind": "all"}, notify_mode="every")
    make_rule(conn, u["id"], movies=[DOOMS], theaters=["0013"], screen_types=["4DX"], date_cond={"kind": "all"}, notify_mode="every")
    fake_cgv.default = own_rows(tcscnsGradCd="01", sascnsGradCd="01", movkndDsplNm="2D")
    week = [f"202612{d:02d}" for d in range(16, 23)]
    for pair in ((DUNE, "0013"), (DOOMS, "0059"), (DOOMS, "0013")):
        fake_cgv.catalog[("dates", *pair)] = ok(dates_payload(*week))
    await run_for(eng, clock, 2 * 3600, step=3)
    last_hour = [c for c in crawl.request_timestamps_since(conn, clock() - timedelta(hours=1))]
    sch = crawl.request_timestamps_since(conn, clock() - timedelta(hours=1), "searchSchByMov")
    dl = crawl.request_timestamps_since(conn, clock() - timedelta(hours=1), "searchSiteScnscYmdListByMov")
    assert len(sch) <= s.schedule_max_per_hour
    assert len(last_hour) < 80  # 3쌍 날짜 목록 5분 간격(36) + 공개 21일 30분 점검(42) 안팎
    assert 30 <= len(dl) <= 40


async def test_schedule_cap_enforced_under_trigger_burst(conn, settings, clock, fake_cgv, alerter):
    s, u, eng = setup(conn, settings, fake_cgv, clock, alerter, schedule_max_per_hour=10)
    make_rule(conn, u["id"], movies=[DUNE], theaters=["0013"], date_cond={"kind": "all"}, notify_mode="every")
    fake_cgv.default = own_rows(tcscnsGradCd="01", sascnsGradCd="01", movkndDsplNm="2D")
    fake_cgv.catalog[("dates", DUNE, "0013")] = ok(dates_payload(*[f"202612{d:02d}" for d in range(6, 26)]))
    await run_for(eng, clock, 3600, step=3)
    assert len(crawl.request_timestamps_since(conn, clock() - timedelta(hours=1), "searchSchByMov")) <= 10
