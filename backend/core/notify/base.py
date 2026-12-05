"""Notifier 인터페이스."""
from __future__ import annotations

from typing import Protocol

from .message import Message


class DeliveryError(Exception):
    """발송 실패.

    permanent=True  : 재시도해도 소용없음(토큰 만료, 사용자가 봇 차단 등). 바로 failed 처리.
    disable_channel : 채널 자체가 죽었으므로 채널을 끈다(구독 만료, 잘못된 기기 토큰 등).
    """

    def __init__(self, message: str, *, permanent: bool = False, disable_channel: bool = False):
        super().__init__(message)
        self.permanent = permanent
        self.disable_channel = disable_channel


class NotifierUnavailable(Exception):
    """이 종류의 채널이 서버 설정상 꺼져 있음(예: APNs 키 미설정). 알림은 skipped로 기록."""


class Notifier(Protocol):
    kind: str

    async def send(self, channel: dict, message: Message) -> None: ...
