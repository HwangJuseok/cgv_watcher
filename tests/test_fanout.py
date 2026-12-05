"""알림 팬아웃: 채널별 독립 발송, 한 채널 실패가 다른 채널을 막지 않음, 재시도 후 실패 기록, 묶음, 죽은 채널 끄기."""
from datetime import timedelta

import httpx

from backend.core import matcher
from backend.core.db import tx
from backend.core.notify.base import DeliveryError, NotifierUnavailable
from backend.core.notify.dispatcher import dispatch_once
from backend.core.notify.telegram import TelegramNotifier, split_text
from backend.core.store import events as ev_store
from backend.core.store import rules as rule_store
from backend.core.store import users as user_store

from .conftest import KST_BASE, make_rule, seed_catalog, seed_user


class Rec:
    def __init__(self, kind, fail=None):
        self.kind, self.fail, self.sent = kind, fail, []

    async def send(self, channel, message):
        if self.fail:
            raise self.fail
        self.sent.append((channel["address"], message))


def add_channels(conn, user_id, now=KST_BASE):
    user_store.upsert_channel(conn, user_id, "apns", "a" * 64, now)
    user_store.upsert_channel(conn, user_id, "webpush", "https://push.example/abc123456", now,
                              config={"endpoint": "https://push.example/abc123456", "keys": {"p256dh": "x", "auth": "y"}})


def open_event(conn, settings, now, *, screen="IMAX", date="20261206", start="1900", seq="4"):
    payload = {"movie_no": "30001323", "theater_code": "0013", "scn_date": date, "screen_type": screen, "initial": False,
               "showtimes": [{"screen_no": "007", "seq": seq, "screen_name": "IMAX관", "start_tm": start, "end_tm": None,
                              "free_seats": 12, "total_seats": 24, "screen_type": screen}]}
    with tx(conn):
        eid = ev_store.create_event(conn, kind="opened", dedup_key=f"opened:30001323:0013:{date}:{screen}",
                                    payload=payload, now=now, movie_no="30001323", theater_code="0013",
                                    scn_date=date, screen_type=screen)
        n = matcher.match_event(conn, ev_store.get_event(conn, eid), rule_store.list_active(conn), {
            "30001323": {"active": 1, "source": "manual", "created_at": "2026-01-01T00:00:00.000000Z"}}, settings, now)
    return eid, n


async def test_fanout_one_channel_failure_does_not_block_others(conn, settings, clock):
    seed_catalog(conn)
    u = seed_user(conn)
    add_channels(conn, u["id"])
    make_rule(conn, u["id"])
    _, n = open_event(conn, settings, clock())
    assert n == 3  # telegram + apns + webpush

    tg, apns, wp = Rec("telegram"), Rec("apns", fail=DeliveryError("503 일시 오류")), Rec("webpush")
    notifiers = {"telegram": tg, "apns": apns, "webpush": wp}
    assert (await dispatch_once(conn, notifiers, settings, clock()))["sent"] == 0  # 묶음 대기 중
    clock.advance(seconds=settings.batch_window_sec + 0.1)
    stats = await dispatch_once(conn, notifiers, settings, clock())
    assert stats == {"sent": 2, "retry": 1, "failed": 0, "skipped": 0}
    assert len(tg.sent) == 1 and len(wp.sent) == 1
    body = tg.sent[0][1].body
    assert "오디세이" in body and "IMAX" in body and "12/6(일)" in body and "19:00" in body and "예매: https://cgv.co.kr/" in body

    # 재시도: 30초 뒤, 2분 뒤 … 최대 시도 수를 넘기면 failed로 기록
    for wait in (30, 120):
        clock.advance(seconds=wait)
        await dispatch_once(conn, notifiers, settings, clock())
    rows = {r["kind"]: r for r in conn.execute(
        "SELECT c.kind, n.status, n.attempts, n.last_error FROM notifications n JOIN channels c ON c.id = n.channel_id").fetchall()}
    assert rows["apns"]["status"] == "failed" and rows["apns"]["attempts"] == settings.notify_max_attempts
    assert "503" in rows["apns"]["last_error"]
    assert rows["telegram"]["status"] == "sent" and rows["webpush"]["status"] == "sent"


async def test_retry_succeeds_second_time(conn, settings, clock):
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"])
    open_event(conn, settings, clock())
    tg = Rec("telegram", fail=DeliveryError("네트워크 오류"))
    clock.advance(seconds=10)
    await dispatch_once(conn, {"telegram": tg}, settings, clock())
    tg.fail = None
    clock.advance(seconds=31)
    assert (await dispatch_once(conn, {"telegram": tg}, settings, clock()))["sent"] == 1


async def test_dead_channel_disabled_and_unavailable_skipped(conn, settings, clock):
    seed_catalog(conn)
    u = seed_user(conn)
    add_channels(conn, u["id"])
    make_rule(conn, u["id"])
    open_event(conn, settings, clock())
    notifiers = {
        "telegram": Rec("telegram", fail=DeliveryError("403 blocked", permanent=True, disable_channel=True)),
        "apns": Rec("apns", fail=NotifierUnavailable("APNs 미설정")),
        "webpush": Rec("webpush"),
    }
    clock.advance(seconds=10)
    stats = await dispatch_once(conn, notifiers, settings, clock())
    assert stats == {"sent": 1, "retry": 0, "failed": 1, "skipped": 1}
    tg = [c for c in user_store.list_channels(conn, u["id"]) if c["kind"] == "telegram"][0]
    assert tg["enabled"] == 0 and "403" in tg["last_error"]


async def test_batching_multiple_events_into_one_message(conn, settings, clock):
    seed_catalog(conn)
    u = seed_user(conn)
    make_rule(conn, u["id"], screen_types=["IMAX", "SCREENX"], date_cond={"kind": "dates", "dates": ["20261206", "20261207"]})
    open_event(conn, settings, clock())
    clock.advance(seconds=2)
    open_event(conn, settings, clock(), screen="SCREENX")
    open_event(conn, settings, clock(), date="20261207")
    tg = Rec("telegram")
    clock.advance(seconds=settings.batch_window_sec)
    stats = await dispatch_once(conn, {"telegram": tg}, settings, clock())
    assert stats["sent"] == 3 and len(tg.sent) == 1
    msg = tg.sent[0][1]
    assert msg.body.startswith("🎟 알림 3건") and msg.body.count("예매:") == 3


async def test_disabled_channel_gets_no_notification(conn, settings, clock):
    seed_catalog(conn)
    u = seed_user(conn)
    add_channels(conn, u["id"])
    for c in user_store.list_channels(conn, u["id"]):
        if c["kind"] != "telegram":
            user_store.set_channel_enabled(conn, c["id"], False)
    make_rule(conn, u["id"])
    _, n = open_event(conn, settings, clock())
    assert n == 1


async def test_telegram_notifier_error_mapping():
    def handler(request):
        chat = request.read().decode()
        if '"chat_id": "1"' in chat or '"chat_id":"1"' in chat:
            return httpx.Response(200, json={"ok": True})
        if '"2"' in chat:
            return httpx.Response(403, json={"description": "Forbidden: bot was blocked by the user"})
        return httpx.Response(429, json={"description": "Too Many Requests"})

    n = TelegramNotifier("TOKEN", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await n.send_text("1", "hi")
    try:
        await n.send_text("2", "hi")
        raise AssertionError
    except DeliveryError as e:
        assert e.permanent and e.disable_channel
    try:
        await n.send_text("3", "hi")
        raise AssertionError
    except DeliveryError as e:
        assert not e.permanent


def test_split_long_text():
    parts = split_text("\n".join(["x" * 100] * 100), limit=1000)
    assert all(len(p) <= 1000 for p in parts) and sum(p.count("x") for p in parts) == 10000


async def test_admin_alert_throttled(conn, alerter, clock):
    assert await alerter.alert(conn, "k", "first", clock(), throttle_sec=600)
    assert not await alerter.alert(conn, "k", "again", clock() + timedelta(seconds=10), throttle_sec=600)
    assert await alerter.alert(conn, "k", "later", clock() + timedelta(seconds=601), throttle_sec=600)
