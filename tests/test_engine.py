"""엔진 통합: 감지 → 이벤트 → 매칭 → 알림, 재시작 후 중복 방지, 극장 코드 보정, once/every, 새 영화 알림."""
from backend.core.db import open_db
from backend.core.store import catalog, crawl
from backend.core.store import events as ev_store
from backend.core.store import users as user_store
from backend.worker.engine import Engine

from .conftest import EMPTY, load_fixture, make_rule, odyssey_payload, ok, seed_catalog, seed_user

KEY = ("30001323", "0013", "20261206")
IMAX = dict(sascnsGradCd="03", sascnsGradNm="IMAX", movkndDsplNm="IMAX 2D")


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
    assert r2["events"] == 2 and r2["notifications"] == 1  # opened + new_movie(알림 끈 사용자라 알림은 1건)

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
    assert conn2.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 2  # opened + new_movie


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


async def test_theater_code_mismatch_corrected(conn, settings, clock, fake_cgv, alerter):
    """0단계 이슈: siteNo=0013 요청에 P013(씨네드쉐프 용산)이 돌아온다."""
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], screen_types=["TEMPUR"])
    fake_cgv.queue(KEY, ok(load_fixture("searchSchByMov_odyssey_0013_20261206_2d_only.json")))
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    await run_until_polled(eng, clock)

    t = catalog.get_theater(conn, "0013")
    assert t["name"] == "씨네드쉐프 용산" and t["resp_site_no"] == "P013"
    assert t["code_mismatch"] == 1 and t["name_verified"] == 1
    assert any(k == "theater_verify:0013" and "용산아이파크몰" in text and "P013" in text for k, text in alerter.sent)
    # 알림에도 등록 이름이 아니라 실제 응답 극장 이름이 나간다
    from backend.core.notify.dispatcher import _names
    from backend.core.notify.message import build_item
    n = ev_store.due_notifications(conn, clock())[0]
    assert "씨네드쉐프 용산" in "\n".join(build_item(n, _names(conn), settings.booking_url_template).lines)


async def test_theater_site_change_is_not_trusted(conn, settings, clock, fake_cgv, alerter):
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], screen_types=["TEMPUR"], notify_mode="every")
    moved = load_fixture("searchSchByMov_odyssey_0013_20261206_2d_only.json")
    for it in moved["data"]:
        it.update(siteNo="0099", siteNm="다른 극장")
    fake_cgv.queue(KEY, ok(load_fixture("searchSchByMov_odyssey_0013_20261206_2d_only.json")), ok(moved))
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    await run_until_polled(eng, clock)
    clock.advance(seconds=settings.interval_max_sec + 1)
    r = (await run_until_polled(eng, clock))[0]
    assert r["outcome"] == "error"
    assert catalog.get_theater(conn, "0013")["resp_site_no"] == "P013"
    assert any(k == "sitechange:0013" for k, _ in alerter.sent)


async def test_new_grade_alert_and_new_movie_event(conn, settings, clock, fake_cgv, alerter):
    seed_catalog(conn)
    u = seed_user(conn, "111", new_movie_alert=True)
    u2 = seed_user(conn, "333", new_movie_alert=False)  # 규칙 없음, 새 영화 알림 끔
    u3 = seed_user(conn, "444", new_movie_alert=True)  # 규칙 없음, 새 영화 알림 켬
    make_rule(conn, u["id"])
    fake_cgv.queue(KEY, ok(odyssey_payload(**IMAX)))
    eng = Engine(conn, settings, fake_cgv, alerter, clock=clock)
    await run_until_polled(eng, clock)
    assert any(k == "grade:03:IMAX 2D" for k, _ in alerter.sent)
    assert ev_store.find_event(conn, "newmovie:30001323")

    def kinds(uid):
        return sorted(r[0] for r in conn.execute(
            "SELECT e.kind FROM notifications n JOIN events e ON e.id = n.event_id WHERE n.user_id = ?", (uid,)))
    assert kinds(u["id"]) == ["new_movie", "opened"]
    assert kinds(u2["id"]) == []
    assert kinds(u3["id"]) == ["new_movie"]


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
