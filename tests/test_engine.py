"""엔진 통합: 감지 → 이벤트 → 매칭 → 알림, 재시작 후 중복 방지, 응답 극장 불일치, once/every."""
from backend.core.db import open_db
from backend.core.store import catalog, crawl
from backend.core.store import events as ev_store
from backend.core.store import users as user_store
from backend.worker.engine import Engine

from .conftest import EMPTY, load_fixture, make_rule, odyssey_payload, ok, seed_catalog, seed_user

KEY = ("30001323", "0013", "20261206")
# 실제 응답(0013 IMAX관, 2026-12-16 회차)의 필드 값
IMAX = dict(tcscnsGradCd="03", tcscnsGradNm="아이맥스", sascnsGradCd="01", sascnsGradNm="일반", movkndDsplNm="IMAX LASER 2D")


def notif_count(conn):
    return conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0]


async def run_until_polled(engine, clock, n=1):
    out = []
    for _ in range(200):
        engine.replan(clock())
        r = await engine.poll_once()
        if r:
            out.append(r)
            if len(out) >= n:
                return out
        clock.advance(seconds=5)
    raise AssertionError("조회가 일어나지 않음")


async def test_detect_open_creates_event_and_notification(conn, settings, clock, fake_cgv, alerter):
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"])
    fake_cgv.queue(KEY, ok(load_fixture(EMPTY)), ok(odyssey_payload(**IMAX)))
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)

    r1 = (await run_until_polled(eng, clock))[0]
    assert r1["outcome"] == "ok" and r1["events"] == 0
    clock.advance(seconds=settings.interval_max_sec + 1)
    r2 = (await run_until_polled(eng, clock))[0]
    assert r2["events"] == 1 and r2["notifications"] == 1

    ev = ev_store.find_event(conn, "opened:30001323:0013:20261206:IMAX")
    assert ev and ev["payload"]["initial"] is False and ev["detect_latency_sec"] > 0
    n = ev_store.due_notifications(conn, clock())
    assert len(n) == 1 and [s["start_tm"] for s in n[0]["detail"]["showtimes"]] == ["0920", "1620", "1900"]


async def test_restart_does_not_duplicate(conn, settings, clock, fake_cgv, alerter):
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], notify_mode="every")
    fake_cgv.queue(KEY, ok(odyssey_payload(**IMAX)))
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    await run_until_polled(eng, clock)
    assert notif_count(conn) == 1

    # 프로세스 재시작: 새 연결·새 엔진. 같은 응답을 다시 받아도 이벤트·알림이 늘지 않아야 한다.
    conn2 = open_db(settings.db_path)
    eng2 = Engine(conn2, settings, fake_cgv, alerter, clock=clock)
    clock.advance(seconds=settings.interval_max_sec + 1)
    r = (await run_until_polled(eng2, clock))[0]
    assert r["events"] == 0 and notif_count(conn2) == 1
    assert conn2.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1


async def test_time_filter_and_once_mode_then_new_showtime(conn, settings, clock, fake_cgv, alerter):
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], time_from="2000", notify_mode="once")  # 20시 이후만
    base = odyssey_payload(**IMAX)
    later = odyssey_payload(**IMAX)
    later["data"].append(dict(later["data"][0], scnSseq="5", scnsrtTm="2130", scnendTm="2427", salEndTm="2140", frSeatCnt="30"))
    fake_cgv.queue(KEY, ok(base), ok(later))
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)

    await run_until_polled(eng, clock)
    assert notif_count(conn) == 0  # 열렸지만 20시 이후 회차가 없음
    clock.advance(seconds=settings.interval_max_sec + 1)
    r = (await run_until_polled(eng, clock))[0]
    assert r["events"] == 1 and notif_count(conn) == 1  # 21:30 회차 추가 → once 규칙이 처음으로 받음
    n = ev_store.due_notifications(conn, clock())[0]
    assert n["event_kind"] == "new_showtime" and [s["start_tm"] for s in n["detail"]["showtimes"]] == ["2130"]


async def test_once_vs_every(conn, settings, clock, fake_cgv, alerter):
    seed_catalog(conn)
    u1, u2 = seed_user(conn, "111"), seed_user(conn, "222")
    make_rule(conn, u1["id"], notify_mode="once")
    make_rule(conn, u2["id"], notify_mode="every")
    later = odyssey_payload(**IMAX)
    later["data"].append(dict(later["data"][0], scnSseq="5", scnsrtTm="2130", salEndTm="2140", frSeatCnt="30"))
    fake_cgv.queue(KEY, ok(odyssey_payload(**IMAX)), ok(later))
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    await run_until_polled(eng, clock)
    clock.advance(seconds=settings.interval_max_sec + 1)
    await run_until_polled(eng, clock)
    per_user = dict(conn.execute("SELECT n.user_id, COUNT(*) FROM notifications n JOIN events e ON e.id=n.event_id "
                                 "WHERE e.kind IN ('opened','new_showtime') GROUP BY n.user_id").fetchall())
    assert per_user == {u1["id"]: 1, u2["id"]: 2}


async def test_response_theater_mismatch_marked_not_renamed(conn, settings, clock, fake_cgv, alerter):
    """실제 사례: 오디세이를 0013(용산아이파크몰)으로 조회하면 P013(씨네드쉐프 용산) 회차만 온다.
    다른 극장 회차는 버리고, 극장 이름·코드는 그대로 두고, 이 조회 대상을 '코드 불일치'로 표시·알린다."""
    from backend.core.status import rule_view
    seed_catalog(conn)
    u = seed_user(conn)
    rule = make_rule(conn, u["id"], screen_types=["TEMPUR", "IMAX"], notify_mode="every")
    fake_cgv.queue(KEY, ok(load_fixture("searchSchByMov_odyssey_0013_20261206_2d_only.json")), ok(odyssey_payload(**IMAX)))
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    r = (await run_until_polled(eng, clock))[0]
    assert r["outcome"] == "ok" and r["showtimes"] == 0 and r["events"] == 0
    assert r["site_mismatch"] == "P013 씨네드쉐프 용산"

    t = catalog.get_theater(conn, "0013")
    assert t["name"] == "용산아이파크몰" and t["source"] == "cgv"  # CGV 목록 이름 그대로
    assert crawl.get_target(conn, KEY)["site_mismatch"] == "P013 씨네드쉐프 용산"
    assert conn.execute("SELECT COUNT(*) FROM schedule_snapshots").fetchone()[0] == 0
    assert notif_count(conn) == 0
    assert [k for k, _ in alerter.sent] == ["mismatch:30001323:0013"]
    v = rule_view(conn, rule, settings, clock())
    assert v["state"] == "code_mismatch" and "P013 씨네드쉐프 용산" in v["warnings"][0]["message"]

    # 같은 극장 회차가 오면 표시가 지워지고 정상 감지
    clock.advance(seconds=settings.interval_max_sec + 1)
    r = (await run_until_polled(eng, clock))[0]
    assert r["site_mismatch"] is None and r["events"] == 1
    assert crawl.get_target(conn, KEY)["site_mismatch"] is None
    assert rule_view(conn, rule, settings, clock())["state"] == "partial_open"


async def test_mixed_site_rows_are_dropped(conn, settings, clock, fake_cgv, alerter):
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], screen_types=["IMAX", "TEMPUR"], notify_mode="every")
    mixed = odyssey_payload(**IMAX)
    mixed["data"][0].update(siteNo="P013", siteNm="씨네드쉐프 용산", tcscnsGradCd="01", sascnsGradCd="05",
                            movkndDsplNm="2D")
    fake_cgv.queue(KEY, ok(mixed))
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    r = (await run_until_polled(eng, clock))[0]
    assert r["showtimes"] == 2 and r["site_mismatch"] is None
    types = {x[0] for x in conn.execute("SELECT screen_type FROM schedule_snapshots")}
    assert types == {"IMAX"}  # P013의 TEMPUR 회차는 0013 것으로 기록되지 않음
    assert any(k == "mixedsite:30001323:0013" for k, _ in alerter.sent)


async def test_unclassifiable_screen_alerts_admin(conn, settings, clock, fake_cgv, alerter):
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"])
    fake_cgv.queue(KEY, ok(odyssey_payload(tcscnsGradCd="99", tcscnsGradNm="새 등급", sascnsGradCd="01", movkndDsplNm="2D")))
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    await run_until_polled(eng, clock)
    assert any(k.startswith("grade:99:") for k, _ in alerter.sent)
    assert {x[0] for x in conn.execute("SELECT screen_type FROM schedule_snapshots")} == {"OTHER"}
    assert notif_count(conn) == 0


async def test_new_rule_gets_already_open_notification(conn, settings, clock, fake_cgv, alerter):
    seed_catalog(conn)
    u1, u2 = seed_user(conn, "111"), seed_user(conn, "222")
    make_rule(conn, u1["id"])
    fake_cgv.queue(KEY, ok(odyssey_payload(**IMAX)))
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    await run_until_polled(eng, clock)
    await eng.maintenance(clock())
    make_rule(conn, u2["id"])  # 이미 열린 뒤에 만든 규칙
    out = await eng.maintenance(clock())
    assert out["initial"] == 1
    n = [x for x in ev_store.due_notifications(conn, clock()) if x["user_id"] == u2["id"]]
    assert len(n) == 1 and n[0]["detail"]["already_open"] is True
    assert (await eng.maintenance(clock()))["initial"] == 0  # 한 번만


async def test_rule_expiry_notifies_owner(conn, settings, clock, fake_cgv, alerter):
    seed_catalog(conn)
    u = seed_user(conn)
    r = make_rule(conn, u["id"], date_cond={"kind": "dates", "dates": ["20261206"]})
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    clock.advance(days=2)
    out = await eng.maintenance(clock())
    assert out["expired"] == 1
    row = conn.execute("SELECT status, expired_reason FROM watch_rules WHERE id = ?", (r.id,)).fetchone()
    assert row[0] == "expired" and "지났" in row[1]
    n = ev_store.due_notifications(conn, clock())
    assert [x["event_kind"] for x in n] == ["rule_expired"]
    assert (await eng.maintenance(clock()))["expired"] == 0


async def test_crawl_metrics_recorded(conn, settings, clock, fake_cgv, alerter):
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"])
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    await run_until_polled(eng, clock)
    s = crawl.metric_summary(conn, clock().replace(year=2020))
    assert s["requests"] == 1 and s["ok"] == 1 and s["error_rate"] == 0.0
