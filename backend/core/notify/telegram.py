"""텔레그램 발송. 봇 프로세스(폴링)와 독립적으로 Bot API의 sendMessage만 쓴다.
그래서 bot 프로세스가 죽거나 재시작 중이어도 worker의 알림은 계속 나간다."""
from __future__ import annotations

import httpx

from .base import DeliveryError, NotifierUnavailable
from .message import Message

API = "https://api.telegram.org/bot{token}/{method}"
MAX_LEN = 4000  # 텔레그램 제한 4096자보다 약간 작게


def split_text(text: str, limit: int = MAX_LEN) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            chunks.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        chunks.append(cur)
    return chunks


class TelegramNotifier:
    kind = "telegram"

    def __init__(self, token: str | None, client: httpx.AsyncClient | None = None):
        self._token = token
        self._client = client or httpx.AsyncClient(timeout=15)

    async def send_text(self, chat_id: str, text: str) -> None:
        if not self._token:
            raise NotifierUnavailable("TELEGRAM_BOT_TOKEN 미설정")
        for chunk in split_text(text):
            try:
                r = await self._client.post(
                    API.format(token=self._token, method="sendMessage"),
                    json={"chat_id": chat_id, "text": chunk, "disable_web_page_preview": True},
                )
            except httpx.HTTPError as e:
                raise DeliveryError(f"네트워크 오류: {type(e).__name__}") from e
            if r.status_code == 200:
                continue
            desc = ""
            try:
                desc = r.json().get("description", "")
            except ValueError:
                pass
            if r.status_code == 403:  # 사용자가 봇을 차단함
                raise DeliveryError(f"403 {desc}", permanent=True, disable_channel=True)
            if r.status_code == 400 and "chat not found" in desc.lower():
                raise DeliveryError(f"400 {desc}", permanent=True, disable_channel=True)
            if r.status_code in (400, 401, 404):
                raise DeliveryError(f"{r.status_code} {desc}", permanent=True)
            raise DeliveryError(f"{r.status_code} {desc}")  # 429, 5xx → 재시도

    async def send(self, channel: dict, message: Message) -> None:
        await self.send_text(channel["address"], message.body)

    async def aclose(self) -> None:
        await self._client.aclose()
