"""관리자 텔레그램 경고.

같은 종류(key)의 경고는 throttle_sec 안에 한 번만 보낸다. 마지막 발송 시각은 DB(kv)에 남겨
worker가 재시작해도 경고가 쏟아지지 않게 한다. 관리자 ID가 없거나 토큰이 없으면 로그만 남긴다.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from .db import tx
from .store import kv
from .timeutil import from_iso, to_iso

log = logging.getLogger("cgv.alert")


class AdminAlerter:
    def __init__(self, settings, telegram_notifier=None):
        self._s = settings
        self._tg = telegram_notifier
        self.sent: list[tuple[str, str]] = []  # 테스트·디버깅용 기록

    async def alert(self, conn, key: str, text: str, now: datetime, throttle_sec: int = 1800) -> bool:
        with tx(conn):
            last = from_iso(kv.get(conn, f"alert:{key}"))
            if last and now - last < timedelta(seconds=throttle_sec):
                return False
            kv.put(conn, f"alert:{key}", to_iso(now), now)
        log.warning("[관리자 경고] %s", text)
        self.sent.append((key, text))
        if not self._tg or not self._s.admin_telegram_ids:
            return True
        for admin_id in self._s.admin_telegram_ids:
            try:
                await self._tg.send_text(admin_id, f"⚠️ [CGV Watcher 관리자]\n{text}")
            except Exception as e:  # 경고 실패가 감시를 멈추게 하면 안 된다
                log.error("관리자 경고 발송 실패(%s): %s", admin_id, e)
        return True
