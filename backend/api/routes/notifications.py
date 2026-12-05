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
def history(limit: int = Query(50, ge=1, le=200), before: int | None = None, user=Depends(current_user),
            conn=Depends(get_conn), settings=Depends(get_settings)):
    """알림 내역. 화면에서 바로 쓰도록 영화·극장 이름, 상영관 표시명, 예매 링크를 채워 보낸다."""
    from ...core.notify.message import booking_url
    from ...core.screens import label
    from ...core.store import catalog

    movies = catalog.movies_by_no(conn)
    theaters = catalog.theaters_by_code(conn)
    out = ev_store.history(conn, user["id"], limit=limit, before_id=before)
    for e in out:
        p = e["payload"]
        m, t = p.get("movie_no"), p.get("theater_code")
        e["movie_name"] = movies.get(m, {}).get("name", p.get("movie_name") or m) if m else None
        e["theater_name"] = theaters.get(t, {}).get("name", t) if t else None
        e["screen_label"] = label(p["screen_type"]) if p.get("screen_type") else None
        e["booking_url"] = booking_url(settings.booking_url_template, m, t, p.get("scn_date")) if t else None
    return out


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
