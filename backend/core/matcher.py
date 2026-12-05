"""이벤트 → 규칙 매칭 → 채널별 알림 생성.

알림은 (이벤트, 채널) 쌍마다 한 번만 만든다(notifications UNIQUE). 같은 사용자의 여러 규칙이
같은 이벤트에 걸리면 한 알림으로 합치고, 회차 목록은 규칙들의 시간대 조건을 통과한 것의 합집합이다.
"""
from __future__ import annotations

from datetime import datetime

from .dates import expand, time_ok
from .planner import rule_movies
from .store import events as ev_store
from .store import kv
from .store import rules as rule_store
from .store import users as user_store
from .store.rules import Rule
from .timeutil import local_today, parse_ymd

SCHEDULE_KINDS = ("opened", "new_showtime")


def rule_matches_schedule_event(rule: Rule, event: dict, movies: dict, today, horizon_days: int,
                                baseline_at: str | None = None) -> list[dict]:
    """규칙 조건을 통과한 회차 목록. 안 맞으면 빈 목록."""
    if rule.status != "active":
        return []
    if event["movie_no"] not in rule_movies(rule, movies, baseline_at):
        return []
    if event["theater_code"] not in rule.theaters or event["screen_type"] not in rule.screen_types:
        return []
    day = parse_ymd(event["scn_date"])
    if day < today or day not in set(expand(rule.date_cond, today, horizon_days)):
        return []
    return [s for s in event["payload"]["showtimes"] if time_ok(s["start_tm"], rule.time_from, rule.time_to)]


def _fan_out(conn, user_id: int, event_id: int, rule_id: int | None, detail: dict, now: datetime) -> int:
    n = 0
    for ch in user_store.list_channels(conn, user_id, enabled_only=True):
        if ev_store.create_notification(conn, user_id=user_id, channel_id=ch["id"], event_id=event_id,
                                        rule_id=rule_id, detail=detail, now=now):
            n += 1
    return n


def match_schedule_event(conn, event: dict, rules: list[Rule], movies: dict, settings, now: datetime,
                         only_rule: Rule | None = None, extra_detail: dict | None = None) -> int:
    """일정 이벤트를 규칙과 맞춰 알림을 만든다. 생성한 알림 수를 돌려준다."""
    today = local_today(now, settings.tz)
    baseline_at = kv.get(conn, "catalog_baseline_at")
    per_user: dict[int, tuple[int, dict[tuple, dict]]] = {}
    group = (event["movie_no"], event["theater_code"], event["scn_date"], event["screen_type"])
    for rule in ([only_rule] if only_rule else rules):
        shows = rule_matches_schedule_event(rule, event, movies, today, settings.horizon_days, baseline_at)
        if not shows:
            continue
        # once: 이 조합에서 이미 알림을 받은 규칙이면 건너뛴다(opened를 시간대 조건 때문에 못 받은 경우엔 new_showtime으로 받음)
        if rule.notify_mode == "once" and rule_store.has_hit(conn, rule.id, *group):
            continue
        rule_store.add_hit(conn, rule.id, *group, event["id"], now)
        first_rule, acc = per_user.setdefault(rule.user_id, (rule.id, {}))
        for s in shows:
            acc[(s["screen_no"], s["seq"])] = s
    total = 0
    for user_id, (rule_id, acc) in per_user.items():
        detail = {"showtimes": sorted(acc.values(), key=lambda s: s["start_tm"]), **(extra_detail or {})}
        total += _fan_out(conn, user_id, event["id"], rule_id, detail, now)
    return total


def queue_test(conn, user_id: int, settings, now: datetime) -> tuple[int, int]:
    """켜 둔 모든 채널로 테스트 알림을 예약한다(API '테스트 알림'과 봇 /test가 함께 쓴다).
    실제 발송은 worker의 발송 루프가 한다. (event_id, 예약된 알림 수)를 돌려준다."""
    import secrets

    from .db import tx

    with tx(conn):
        eid = ev_store.create_event(conn, kind="test", dedup_key=f"test:{user_id}:{secrets.token_hex(8)}",
                                    payload={}, now=now, user_id=user_id)
        n = match_event(conn, ev_store.get_event(conn, eid), [], {}, settings, now)
    return eid, n


def match_event(conn, event: dict, rules: list[Rule], movies: dict, settings, now: datetime) -> int:
    kind = event["kind"]
    if kind in SCHEDULE_KINDS:
        n = match_schedule_event(conn, event, rules, movies, settings, now)
    elif kind == "new_movie":
        n = 0
        for u in user_store.list_users(conn):
            if u["new_movie_alert"]:
                n += _fan_out(conn, u["id"], event["id"], None, {}, now)
    elif kind in ("rule_expired", "test"):
        n = _fan_out(conn, event["user_id"], event["id"], event.get("rule_id"), {}, now)
    else:
        n = 0
    ev_store.mark_matched(conn, event["id"], now)
    return n
