"""웹 푸시 발송 (VAPID).

WEBPUSH_ENABLED와 VAPID 키가 있어야 동작한다. 꺼져 있으면 NotifierUnavailable → skipped.
브라우저 구독은 2단계(웹)에서 만들어지므로 실제 발송 검증은 2단계에서 한다.
"""
from __future__ import annotations

import asyncio
import json

from .base import DeliveryError, NotifierUnavailable
from .message import Message


OPEN_PATH = "/open"


class WebPushNotifier:
    kind = "webpush"

    def __init__(self, settings):
        self._s = settings

    def _ready(self) -> bool:
        s = self._s
        return bool(s.webpush_enabled and s.vapid_private_key_path and s.vapid_subject)

    async def send(self, channel: dict, message: Message) -> None:
        if not self._ready():
            raise NotifierUnavailable("웹 푸시 미설정(WEBPUSH_ENABLED/VAPID)")
        from pywebpush import WebPushException, webpush

        sub = json.loads(channel["config"] or "{}")
        # 누르면 앱의 '지금 열린 회차' 화면을 연다. CGV 예매는 그 화면의 'CGV에서 예매'로 넘어간다.
        data = json.dumps({"title": message.title, "body": message.short, "url": OPEN_PATH}, ensure_ascii=False)

        def _send():
            webpush(
                subscription_info=sub,
                data=data,
                vapid_private_key=self._s.vapid_private_key_path,
                vapid_claims={"sub": self._s.vapid_subject},
                ttl=3600,
            )

        try:
            await asyncio.to_thread(_send)
        except WebPushException as e:
            status = getattr(e.response, "status_code", None)
            if status in (404, 410):
                raise DeliveryError(f"{status} 구독 만료", permanent=True, disable_channel=True) from e
            if status in (400, 401, 403, 413):
                raise DeliveryError(f"{status} {e}", permanent=True) from e
            raise DeliveryError(f"{status} {e}") from e
