"""APNs 발송 (토큰 기반 인증, .p8 키).

APPLE Developer Program 가입·키 발급 여부를 아직 확인하지 않았으므로 APNS_ENABLED 플래그 뒤에 둔다.
꺼져 있으면 NotifierUnavailable → 알림은 skipped로 기록되고 다른 채널은 영향받지 않는다.
실제 Apple 서버로는 아직 발송 검증을 하지 못했다(3단계에서 확인).
"""
from __future__ import annotations

import time

import httpx
import jwt

from .base import DeliveryError, NotifierUnavailable
from .message import Message

PROD = "https://api.push.apple.com"
SANDBOX = "https://api.sandbox.push.apple.com"
TOKEN_TTL = 50 * 60  # Apple 권장: 20~60분 사이에 갱신


class ApnsNotifier:
    kind = "apns"

    def __init__(self, settings, client: httpx.AsyncClient | None = None):
        self._s = settings
        self._client = client
        self._jwt: tuple[str, float] | None = None
        self._key: str | None = None

    def _ready(self) -> bool:
        s = self._s
        return bool(s.apns_enabled and s.apns_key_path and s.apns_key_id and s.apns_team_id and s.apns_topic)

    def _token(self) -> str:
        now = time.time()
        if self._jwt and now - self._jwt[1] < TOKEN_TTL:
            return self._jwt[0]
        if self._key is None:
            with open(self._s.apns_key_path) as f:
                self._key = f.read()
        tok = jwt.encode({"iss": self._s.apns_team_id, "iat": int(now)}, self._key, algorithm="ES256",
                         headers={"kid": self._s.apns_key_id})
        self._jwt = (tok, now)
        return tok

    async def send(self, channel: dict, message: Message) -> None:
        if not self._ready():
            raise NotifierUnavailable("APNs 미설정(APNS_ENABLED/키)")
        if self._client is None:
            self._client = httpx.AsyncClient(http2=True, timeout=15)
        base = SANDBOX if self._s.apns_sandbox else PROD
        payload = {"aps": {"alert": {"title": message.title, "body": message.short}, "sound": "default"}}
        if message.url:
            payload["url"] = message.url
        try:
            r = await self._client.post(
                f"{base}/3/device/{channel['address']}",
                json=payload,
                headers={
                    "authorization": f"bearer {self._token()}",
                    "apns-topic": self._s.apns_topic,
                    "apns-push-type": "alert",
                    "apns-priority": "10",
                },
            )
        except httpx.HTTPError as e:
            raise DeliveryError(f"네트워크 오류: {type(e).__name__}") from e
        if r.status_code == 200:
            return
        reason = ""
        try:
            reason = r.json().get("reason", "")
        except ValueError:
            pass
        if r.status_code == 410 or reason in ("BadDeviceToken", "Unregistered", "DeviceTokenNotForTopic"):
            raise DeliveryError(f"{r.status_code} {reason}", permanent=True, disable_channel=True)
        if r.status_code in (400, 403):
            raise DeliveryError(f"{r.status_code} {reason}", permanent=True)
        raise DeliveryError(f"{r.status_code} {reason}")
