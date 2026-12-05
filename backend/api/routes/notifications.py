"""알림 내역과 테스트 알림."""
from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Query

from ...core import matcher
from ...core.db import tx
from ...core.store import events as ev_store
from ...core.store import users as user_store
from ...core.timeutil import utcnow
from ..deps import current_user, get_conn, get_settings

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("")
def history(limit: int = Query(50, ge=1, le=200), before: int | None = None, user=Depends(current_user), conn=Depends(get_conn)):
    return ev_store.history(conn, user["id"], limit=limit, before_id=before)


@router.post("/test", status_code=202)
def test(user=Depends(current_user), conn=Depends(get_conn), settings=Depends(get_settings)):
    """켜 둔 모든 채널로 테스트 알림을 예약한다. 실제 발송은 worker가 한다(worker가 꺼져 있으면 나가지 않음)."""
    if not user_store.list_channels(conn, user["id"], enabled_only=True):
        raise HTTPException(400, "켜져 있는 알림 채널이 없습니다")
    now = utcnow()
    with tx(conn):
        eid = ev_store.create_event(conn, kind="test", dedup_key=f"test:{user['id']}:{secrets.token_hex(8)}",
                                    payload={}, now=now, user_id=user["id"])
        n = matcher.match_event(conn, ev_store.get_event(conn, eid), [], {}, settings, now)
    return {"event_id": eid, "queued": n}
