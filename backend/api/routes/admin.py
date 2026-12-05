"""관리자 API: 통계, 상영관 등급 매핑 확인."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException

from ...core.status import block_info
from ...core.store import catalog, crawl, kv, stats as stats_store
from ...core.store import events as ev_store
from ...core.timeutil import to_iso, utcnow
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
        # 매일 확인용: 사용자·규칙·채널 수, worker 살아 있음(10초마다 갱신), 마지막 CGV 요청 시각
        "overview": {**stats_store.overview(conn), "worker_heartbeat": kv.get(conn, "worker_heartbeat")},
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
            "special_sync_times": list(settings.special_sync_times),
            "special_last_result": kv.get(conn, "special_last_result"),
            "baseline_at": kv.get(conn, "catalog_baseline_at"),
            "fail_streak": kv.get(conn, "catalog_fail_streak", 0),
            "recent_syncs": catalog.last_syncs(conn, 5),
        },
        "signal": _signal_stats(conn, settings, now),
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


def _signal_stats(conn, settings, now):
    from ...core import planner
    from ...core.store import signal as sig_store

    pairs = sig_store.pairs(conn)
    states = {}
    for r in pairs.values():
        st = "mixed" if r.get("mixed_until") and r["mixed_until"] > to_iso(now) else r["status"]
        states[st] = states.get(st, 0) + 1
    return {
        "enabled": settings.signal_enabled,
        "schedule_max_per_hour": settings.schedule_max_per_hour,
        "pairs": len(pairs),
        "pair_states": states,
        "date_check_interval_min": round(planner.date_check_interval_min(len(pairs), settings), 1),
        "sweep_interval_min": settings.sweep_interval_sec // 60,
        "mixed": [{"movie_no": k[0], "theater_code": k[1], "reason": r["mixed_reason"], "until": r["mixed_until"]}
                  for k, r in pairs.items() if r.get("mixed_until")],
        "observations_24h": sig_store.observation_counts(conn, now - timedelta(hours=24)),
    }
