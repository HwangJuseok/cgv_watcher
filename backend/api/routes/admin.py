"""관리자 API: 통계, 상영관 등급 매핑 확인."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException

from ...core.status import block_info
from ...core.store import catalog, crawl, kv
from ...core.store import events as ev_store
from ...core.timeutil import utcnow
from ..deps import admin_user, get_conn, get_settings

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
            "by_endpoint_24h": crawl.metric_by_endpoint(conn, now - timedelta(hours=24)),
        },
        "catalog": {
            "sync_times": list(settings.catalog_sync_times),
            "baseline_at": kv.get(conn, "catalog_baseline_at"),
            "fail_streak": kv.get(conn, "catalog_fail_streak", 0),
            "recent_syncs": catalog.last_syncs(conn, 5),
        },
        # 참고: 요청 극장 회차는 없고 다른 극장 회차만 온 조회 대상(정상 대기 상태, 경고 아님)
        "other_site_only_targets": crawl.mismatched_targets(conn),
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
