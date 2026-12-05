"""관리자 API: 통계, 상영관 등급 매핑 확인."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException

from ...core.screens import SCREEN_TYPES
from ...core.status import block_info
from ...core.store import catalog, crawl, kv
from ...core.store import events as ev_store
from ...core.timeutil import utcnow
from ..deps import admin_user, get_conn, get_settings
from ..schemas import GradeConfirm

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/stats")
def stats(user=Depends(admin_user), conn=Depends(get_conn), settings=Depends(get_settings)):
    now = utcnow()
    targets = list(crawl.all_targets(conn).values())
    by_pr: dict[str, int] = {}
    for t in targets:
        by_pr[t["priority"]] = by_pr.get(t["priority"], 0) + 1
    return {
        "now": now.isoformat(),
        "limits": {
            "request_min_interval_sec": settings.request_min_interval_sec,
            "max_requests_per_hour": settings.max_requests_per_hour,
        },
        "requests": {
            "last_1h": crawl.metric_summary(conn, now - timedelta(hours=1)),
            "last_24h": crawl.metric_summary(conn, now - timedelta(hours=24)),
            "last_7d": crawl.metric_summary(conn, now - timedelta(days=7)),
        },
        "block": {"active": block_info(conn, now), "state": kv.get(conn, "cgv_block")},
        "targets": {"total": len(targets), "by_priority": by_pr},
        "events_24h": ev_store.event_counts(conn, now - timedelta(hours=24)),
        "notifications_24h": ev_store.notification_summary(conn, now - timedelta(hours=24)),
        "latency_7d": ev_store.latency_stats(conn, now - timedelta(days=7)),
        "recent_errors": crawl.recent_errors(conn, 10),
    }


@router.get("/screen-grades")
def grades(user=Depends(admin_user), conn=Depends(get_conn)):
    return catalog.list_grades(conn)


@router.put("/screen-grades")
def confirm(body: GradeConfirm, user=Depends(admin_user), conn=Depends(get_conn)):
    if body.screen_type not in SCREEN_TYPES:
        raise HTTPException(422, f"상영관 종류는 {', '.join(SCREEN_TYPES)} 중 하나")
    if not catalog.confirm_grade(conn, body.grade_cd, body.movknd, body.screen_type, utcnow()):
        raise HTTPException(404, "아직 응답에서 본 적 없는 (등급 코드, 포맷) 조합입니다")
    return {"ok": True}
