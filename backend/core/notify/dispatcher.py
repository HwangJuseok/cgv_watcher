"""알림 팬아웃·묶음·재시도.

- 대기 중(pending) 알림을 채널별로 묶어 한 메시지로 보낸다. 가장 오래된 알림이 batch_window_sec 이상
  기다렸을 때 보낸다(그 사이 추가로 열린 건을 같이 묶기 위해).
- 채널마다 독립적으로 동시에 보낸다. 한 채널의 실패·지연이 다른 채널을 막지 않는다.
- 실패하면 30초 → 2분 → (최대 시도 초과 시) failed. 영구 실패는 바로 failed, 죽은 채널은 끈다.
"""
from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from datetime import datetime, timedelta

from ..db import rows, tx
from ..store import events as ev_store
from ..store import users as user_store
from ..timeutil import from_iso
from .base import DeliveryError, NotifierUnavailable
from .message import build_item, build_message

log = logging.getLogger("cgv.notify")

RETRY_BACKOFF_SEC = [30, 120, 600]


def _names(conn) -> dict:
    return {
        "movies": {r["movie_no"]: r["name"] for r in rows(conn.execute("SELECT movie_no, name FROM movies"))},
        "theaters": {r["code"]: r["name"] for r in rows(conn.execute("SELECT code, name FROM theaters"))},
    }


async def dispatch_once(conn, notifiers: dict, settings, now: datetime) -> dict:
    due = ev_store.due_notifications(conn, now)
    if not due:
        return {"sent": 0, "retry": 0, "failed": 0, "skipped": 0}
    by_channel: dict[int, list[dict]] = defaultdict(list)
    for n in due:
        by_channel[n["channel_id"]].append(n)

    window = timedelta(seconds=settings.batch_window_sec)
    names = _names(conn)
    jobs = []
    for channel_id, group in by_channel.items():
        oldest = min(from_iso(n["created_at"]) for n in group)
        retrying = any(n["attempts"] > 0 for n in group)
        if not retrying and now - oldest < window:
            continue  # 묶음 대기
        channel = user_store.get_channel(conn, channel_id)
        jobs.append((channel, group))

    async def send(channel, group):
        ids = [n["id"] for n in group]
        if channel is None or not channel["enabled"]:
            return ids, "skip", "채널이 꺼져 있음"
        notifier = notifiers.get(channel["kind"])
        if notifier is None:
            return ids, "skip", f"{channel['kind']} 발송기 없음"
        items = [build_item(n, names, settings.booking_url_template) for n in group]
        try:
            await notifier.send(channel, build_message(items))
            return ids, "sent", None
        except NotifierUnavailable as e:
            return ids, "skip", str(e)
        except DeliveryError as e:
            return ids, ("dead" if e.disable_channel else "perm" if e.permanent else "retry"), str(e)
        except Exception as e:  # 발송기 버그도 다른 채널에 영향 주지 않게
            log.exception("발송 중 예외 (channel=%s)", channel["id"])
            return ids, "retry", f"{type(e).__name__}: {e}"

    results = await asyncio.gather(*(send(c, g) for c, g in jobs))

    stats = {"sent": 0, "retry": 0, "failed": 0, "skipped": 0}
    with tx(conn):
        for (channel, _), (ids, status, err) in zip(jobs, results):
            if status == "sent":
                ev_store.mark_sent(conn, ids, now)
                user_store.mark_channel_result(conn, channel["id"], now, None)
                stats["sent"] += len(ids)
            elif status == "skip":
                ev_store.mark_skipped(conn, ids, err)
                stats["skipped"] += len(ids)
            elif status in ("perm", "dead"):
                ev_store.mark_failed(conn, ids, err)
                user_store.mark_channel_result(conn, channel["id"], now, err)
                if status == "dead":
                    user_store.set_channel_enabled(conn, channel["id"], False, error=err)
                stats["failed"] += len(ids)
            else:
                failed = ev_store.mark_retry(conn, ids, now, err, settings.notify_max_attempts, RETRY_BACKOFF_SEC)
                user_store.mark_channel_result(conn, channel["id"], now, err)
                stats["failed"] += len(failed)
                stats["retry"] += len(ids) - len(failed)
            if status != "sent":
                log.warning("알림 %s (channel=%s %s): %s", status, channel and channel["id"], channel and channel["kind"], err)
    return stats
