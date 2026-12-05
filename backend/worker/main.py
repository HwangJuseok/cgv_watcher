"""worker 프로세스: 감시 스케줄러 + 알림 발송 + 유지보수(규칙 만료, 카탈로그 정리).

실행: python -m backend.worker
세 루프는 각자 DB 연결을 쓰고, 한 루프에서 예외가 나도 로그를 남기고 잠시 후 그 루프만 다시 시작한다.
"""
from __future__ import annotations

import asyncio
import logging
import signal
from datetime import timedelta

from ..core.alerts import AdminAlerter
from ..core.cgv.client import CgvClient
from ..core.config import load_settings
from ..core.db import open_db
from ..core.logsetup import setup_logging
from ..core.notify.apns import ApnsNotifier
from ..core.notify.dispatcher import dispatch_once
from ..core.notify.telegram import TelegramNotifier
from ..core.notify.webpush import WebPushNotifier
from ..core.store import kv
from ..core.timeutil import to_iso, utcnow
from .engine import Engine, wall_sleep_seconds

log = logging.getLogger("cgv.worker")


async def supervised(name: str, fn, stop: asyncio.Event):
    while not stop.is_set():
        try:
            await fn(stop)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("[%s] 루프 예외 — 10초 후 다시 시작", name)
            await _sleep(stop, 10)


async def _sleep(stop: asyncio.Event, sec: float):
    try:
        await asyncio.wait_for(stop.wait(), timeout=sec)
    except asyncio.TimeoutError:
        pass


async def main():
    setup_logging("worker")
    settings = load_settings()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    telegram = TelegramNotifier(settings.telegram_bot_token)
    notifiers = {
        "telegram": telegram,
        "apns": ApnsNotifier(settings),
        "webpush": WebPushNotifier(settings),
    }
    if not settings.telegram_bot_token:
        log.warning("TELEGRAM_BOT_TOKEN 없음: 텔레그램 알림과 관리자 경고가 나가지 않습니다")
    if not settings.admin_telegram_ids:
        log.warning("ADMIN_TELEGRAM_IDS 없음: 관리자 경고는 로그로만 남습니다")
    alerter = AdminAlerter(settings, telegram)
    client = CgvClient(settings.cgv_impersonate, settings.request_timeout_sec)

    async def crawl_loop(stop):
        conn = open_db(settings.db_path)
        engine = Engine(conn, settings, client, alerter)
        log.info("감시 시작: 최소 간격 %.1f초, 시간당 상한 %d건", settings.request_min_interval_sec, settings.max_requests_per_hour)
        while not stop.is_set():
            if not settings.cgv_enabled:
                await _sleep(stop, 30)
                continue
            if engine.catalog_due():
                r = await engine.sync_catalog()
                log.log(logging.INFO if r["ok"] else logging.WARNING, "카탈로그 동기화: %s",
                        {k: v for k, v in r.items() if k != "requests"})
            elif engine.special_due():
                r = await engine.sync_special()
                log.log(logging.INFO if r["ok"] else logging.WARNING, "특별관 목록 갱신: %s",
                        {k: v for k, v in r.items() if k != "requests"})
            engine.replan(utcnow())
            r = await engine.poll_once()
            if r:
                lvl = logging.INFO if r["outcome"] == "ok" else logging.WARNING
                log.log(lvl, "조회 %s → %s (회차 %s, 이벤트 %s, 알림 %s)%s", "/".join(r["key"]), r["outcome"],
                        r.get("showtimes"), r.get("events"), r.get("notifications"),
                        f" 오류: {r['error']}" if r.get("error") else "")
                continue
            await _sleep(stop, wall_sleep_seconds(engine))

    async def dispatch_loop(stop):
        conn = open_db(settings.db_path)
        while not stop.is_set():
            stats = await dispatch_once(conn, notifiers, settings, utcnow())
            if any(stats.values()):
                log.info("알림 발송: %s", stats)
            await _sleep(stop, 1.0)

    async def maintenance_loop(stop):
        conn = open_db(settings.db_path)
        engine = Engine(conn, settings, client, alerter)
        last_prune = None
        while not stop.is_set():
            now = utcnow()
            kv.put(conn, "worker_heartbeat", to_iso(now), now)  # 관리자 화면의 'worker 살아 있음' 표시용
            out = await engine.maintenance(now)
            if any(out.values()):
                log.info("유지보수: %s", out)
            if last_prune is None or now - last_prune > timedelta(hours=6):
                log.info("오래된 기록 정리: %s", engine.prune(now))
                last_prune = now
            await _sleep(stop, 10)

    tasks = [
        asyncio.create_task(supervised("crawl", crawl_loop, stop)),
        asyncio.create_task(supervised("dispatch", dispatch_loop, stop)),
        asyncio.create_task(supervised("maintenance", maintenance_loop, stop)),
    ]
    await stop.wait()
    log.info("종료 신호 수신, 정리 중…")
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await client.close()
    await telegram.aclose()


if __name__ == "__main__":
    asyncio.run(main())
