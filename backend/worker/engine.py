"""감지 엔진: 요청 계획 반영, 조회 1건 처리, 차단 백오프, 규칙 만료 등 유지보수.

worker 프로세스가 이 클래스를 루프로 돌린다. 테스트에서는 가짜 CGV 클라이언트와 고정 시각으로 직접 호출한다.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from ..core import matcher, planner
from ..core.cgv.client import FetchResult, Outcome
from ..core.cgv.parser import ParseError, parse_search_sch_by_mov
from ..core.dates import describe, expand, is_expired
from ..core.db import tx
from ..core.detector import diff
from ..core.ratelimit import RateLimiter
from ..core.screens import OTHER, SPECIAL_TYPES, classify
from ..core.store import catalog, crawl, kv
from ..core.store import events as ev_store
from ..core.store import rules as rule_store
from ..core.timeutil import from_iso, local_today, to_iso, utcnow, ymd

log = logging.getLogger("cgv.engine")

BLOCK_KEY = "cgv_block"


class Engine:
    def __init__(self, conn, settings, client, alerter, *, clock=utcnow, limiter: RateLimiter | None = None):
        self.conn = conn
        self.s = settings
        self.client = client
        self.alerter = alerter
        self.clock = clock
        self._rules_sig: str | None = None
        self._last_plan_at: datetime | None = None
        self.error_streak = 0
        if limiter is None:
            now = clock()
            hist = [t.timestamp() for t in crawl.request_timestamps_since(conn, now - timedelta(hours=1))]
            limiter = RateLimiter(settings.request_min_interval_sec, settings.max_requests_per_hour, hist)
        self.limiter = limiter

    # ── 차단 상태 ──

    def block_state(self) -> dict | None:
        st = kv.get(self.conn, BLOCK_KEY)
        if not st or not st.get("until"):
            return None
        return st

    def blocked_until(self, now: datetime) -> datetime | None:
        st = self.block_state()
        if st:
            until = from_iso(st["until"])
            if until > now:
                return until
        return None

    async def _enter_block(self, now: datetime, reason: str) -> datetime:
        with tx(self.conn):
            st = kv.get(self.conn, BLOCK_KEY) or {}
            level = int(st.get("level", 0)) + 1
            backoff = min(self.s.block_backoff_base_sec * 2 ** (level - 1), self.s.block_backoff_max_sec)
            until = now + timedelta(seconds=backoff)
            kv.put(self.conn, BLOCK_KEY, {
                "until": to_iso(until), "level": level, "since": st.get("since") or to_iso(now),
                "reason": reason, "count": int(st.get("count", 0)) + 1,
            }, now)
            crawl.postpone_all(self.conn, until)
        await self.alerter.alert(
            self.conn, f"block:{level}",
            f"CGV 차단 의심: {reason}\n모든 조회를 {backoff // 60}분 멈춥니다 (단계 {level}). "
            f"우회는 하지 않습니다. 재개 예정: {until.astimezone(self.s.tz):%m/%d %H:%M}",
            now, throttle_sec=60,
        )
        return until

    async def _clear_block(self, now: datetime) -> None:
        st = kv.get(self.conn, BLOCK_KEY)
        if not st or not st.get("until"):
            return
        with tx(self.conn):
            kv.put(self.conn, BLOCK_KEY, {"until": None, "level": 0, "last_cleared": to_iso(now), "count": st.get("count", 0)}, now)
        await self.alerter.alert(self.conn, "block:cleared", "CGV 조회가 다시 정상 응답합니다. 감시를 재개했습니다.", now, throttle_sec=60)

    # ── 계획 ──

    def replan(self, now: datetime, force: bool = False) -> dict:
        sig = rule_store.change_signature(self.conn)
        if not force and sig == self._rules_sig and self._last_plan_at and now - self._last_plan_at < timedelta(minutes=5):
            return {"skipped": True}
        today = local_today(now, self.s.tz)
        rules = rule_store.list_active(self.conn)
        movies = catalog.movies_by_no(self.conn)
        open_rows = crawl.open_showtimes(self.conn, min_date=ymd(today))
        targets = planner.compute_targets(rules, movies, today, self.s.horizon_days, open_rows)
        frontiers = crawl.schedule_frontiers(self.conn)
        with_sched = crawl.dates_with_schedule(self.conn)
        existing = crawl.all_targets(self.conn)
        added = removed = 0
        with tx(self.conn):
            for key in targets:
                pr = planner.priority_for(key, today, frontiers, with_sched)
                streak = existing[key]["unchanged_streak"] if key in existing else 0
                interval = planner.interval_for(pr, streak, self.s)
                if key in existing:
                    last = from_iso(existing[key]["last_polled_at"]) or now
                    # 연속 오류 중인 대상은 오류 백오프 간격을 유지한다(재계획이 백오프를 풀지 않도록)
                    due = last + timedelta(seconds=self._error_delay(interval, existing[key]["consecutive_errors"]))
                else:
                    due = now
                    added += 1
                crawl.upsert_target(self.conn, key, pr, interval, due, now)
            for key in existing:
                if key not in targets:
                    crawl.delete_target(self.conn, key)
                    removed += 1
            # 차단 백오프 중이면 새 대상도 백오프 이후로
            until = self.blocked_until(now)
            if until:
                crawl.postpone_all(self.conn, until)
        self._rules_sig = sig
        self._last_plan_at = now
        if added or removed:
            log.info("요청 계획 갱신: 대상 %d개 (추가 %d, 제거 %d)", len(targets), added, removed)
        return {"targets": len(targets), "added": added, "removed": removed}

    # ── 조회 ──

    def seconds_until_next(self, now: datetime) -> float:
        """다음 조회까지 기다릴 초 (대상 마감, 차단, 속도 상한 중 가장 늦은 것)."""
        until = self.blocked_until(now)
        if until:
            return (until - now).total_seconds()
        t = crawl.next_due(self.conn)
        if not t:
            return 30.0
        due_wait = (from_iso(t["next_due_at"]) - now).total_seconds()
        return max(0.0, due_wait, self.limiter.wait_time(now.timestamp()))

    async def poll_once(self) -> dict | None:
        """가능하면 대상 1건을 조회·처리한다. 조회하지 않았으면 None."""
        now = self.clock()
        if self.blocked_until(now):
            return None
        t = crawl.next_due(self.conn)
        if not t or from_iso(t["next_due_at"]) > now:
            return None
        if self.limiter.wait_time(now.timestamp()) > 0:
            return None
        key = (t["movie_no"], t["theater_code"], t["scn_date"])
        self.limiter.record(now.timestamp())
        result = await self.client.search_sch_by_mov(*key)
        return await self.process(key, t, result, self.clock())

    async def process(self, key, target_row: dict, result: FetchResult, now: datetime) -> dict:
        m, th, d = key
        summary = {"key": key, "outcome": result.outcome.value, "events": 0, "notifications": 0}

        if result.outcome == Outcome.BLOCKED:
            with tx(self.conn):
                crawl.record_metric(self.conn, now, key, "blocked", result.http_status, result.latency_ms, None, False, result.error)
            self.error_streak = 0
            await self._enter_block(now, f"{result.error} ({m}/{th}/{d})")
            return summary

        if result.outcome == Outcome.ERROR:
            return await self._handle_error(key, target_row, result, now, result.error or "오류", summary)

        try:
            parsed = parse_search_sch_by_mov(result.payload, movie_no=m, scn_date=d)
        except ParseError as e:
            return await self._handle_error(key, target_row, result, now, f"파싱 실패: {e}", summary)

        alerts: list[tuple[str, str]] = []
        today = local_today(now, self.s.tz)
        with tx(self.conn):
            showtimes, trusted = self._verify_theater(th, parsed, now, alerts)
            if trusted:
                summary.update(self._apply_schedule(key, target_row, parsed, showtimes, result, now, today, alerts))
            else:
                crawl.record_metric(self.conn, now, key, "error", result.http_status, result.latency_ms, 0, False,
                                    "응답 극장 코드 변경")
                crawl.record_poll(self.conn, key, now, ok=False, changed=False,
                                  next_due_at=now + timedelta(seconds=target_row["interval_sec"]))
                summary["outcome"] = "error"

        for k, text in alerts:
            await self.alerter.alert(self.conn, k, text, now, throttle_sec=6 * 3600)
        if summary["outcome"] == "ok":
            self.error_streak = 0
            await self._clear_block(now)
        return summary

    def _verify_theater(self, th: str, parsed, now: datetime, alerts: list) -> tuple[list, bool]:
        """응답 극장 코드로 카탈로그를 바로잡는다. (사용할 회차 목록, 응답을 신뢰하는지)

        0단계에서 확인된 문제: siteNo=0013으로 요청하면 P013(씨네드쉐프 용산) 회차가 돌아온다.
        - 처음 확인할 때: 응답 코드·이름을 극장에 기록하고 등록 이름이 다르면 응답 이름으로 고친다 → 관리자 알림
        - 이후 응답 코드가 처음 확인한 것과 달라지면: 그 응답은 반영하지 않는다 → 관리자 알림
        - 한 응답에 여러 극장이 섞여 있으면: 확인된 코드(없으면 다수결)만 쓴다
        """
        showtimes = parsed.showtimes
        if not parsed.site_nos:
            return showtimes, True
        theater = catalog.get_theater(self.conn, th)
        expected = theater["resp_site_no"] if theater else None
        if len(parsed.site_nos) > 1:
            keep = expected if expected in parsed.site_nos else max(
                parsed.site_nos, key=lambda s: sum(1 for x in showtimes if x.site_no == s))
            alerts.append((f"multisite:{th}", f"극장 {th} 응답에 여러 극장이 섞여 있음: {parsed.site_nos}. {keep}만 사용"))
            showtimes = [x for x in showtimes if x.site_no == keep]
        site_no = showtimes[0].site_no
        site_name = parsed.site_nos.get(site_no, "")
        v = catalog.verify_theater(self.conn, th, site_no, site_name, now)
        if v["site_changed"]:
            old, new = v["site_changed"]
            alerts.append((f"sitechange:{th}", f"극장 {th}의 응답 극장 코드가 바뀜: {old} → {new} ({site_name}). "
                           "이번 응답은 반영하지 않았습니다. 카탈로그 확인 필요."))
            return [], False
        if v["first_verification"] and (v["mismatch"] or v["name_changed"]):
            msg = f"극장 코드 {th} 요청 → 응답 {site_no} {site_name}"
            if v["name_changed"]:
                msg += f"\n등록 이름 '{v['name_changed'][0]}'을 응답 이름 '{v['name_changed'][1]}'(으)로 고쳤습니다."
            alerts.append((f"theater_verify:{th}", msg))
        return showtimes, True

    def _apply_schedule(self, key, target_row, parsed, showtimes, result, now, today, alerts) -> dict:
        """트랜잭션 안에서 호출된다. 스냅샷 비교 → 이벤트 → 매칭 → 카탈로그 보강 → 대상 상태 갱신."""
        m, th, d = key
        grade_map = catalog.confirmed_grade_map(self.conn)
        classified = []
        for st in showtimes:
            typ, confirmed = classify(st.grade_cd, st.grade_nm, st.movknd, grade_map)
            classified.append((st, typ))
            if catalog.observe_grade(self.conn, st.grade_cd, st.grade_nm, st.movknd, typ, now):
                alerts.append((f"grade:{st.grade_cd}:{st.movknd}",
                               f"처음 보는 상영관 등급·포맷: sascnsGradCd={st.grade_cd} sascnsGradNm={st.grade_nm!r} "
                               f"movkndDsplNm={st.movknd!r} (상영관 {st.screen_name!r}) → 자동 분류 {typ}. "
                               "맞는지 확인 후 관리자 API로 확정해 주세요."))
            catalog.upsert_screen(self.conn, th, st.screen_no, st.screen_name, typ, st.grade_cd, st.grade_nm, now)

        prev = crawl.load_snapshot(self.conn, key)
        result_diff = diff(prev, classified, now, self.s.tz, first_poll=not target_row.get("last_ok_at"))
        crawl.save_snapshot(self.conn, key, result_diff.current, result_diff.disappeared, now)

        # 감지 지연 상한 추정: 직전 정상 조회 이후 언제든 열렸을 수 있다
        prev_ok = from_iso(target_row.get("last_ok_at"))
        latency = (now - prev_ok).total_seconds() if prev_ok else None

        new_events = []
        for e in result_diff.events:
            base = {"movie_no": m, "theater_code": th, "scn_date": d, "screen_type": e.screen_type}
            if e.kind == "opened":
                eid = ev_store.create_event(self.conn, kind="opened", dedup_key=f"opened:{m}:{th}:{d}:{e.screen_type}",
                                            payload={**base, "showtimes": e.showtimes, "initial": e.initial},
                                            now=now, detect_latency_sec=None if e.initial else latency, **base)
                if eid is None and e.new_showtimes:
                    # 매진 후 재오픈 등으로 opened가 이미 있었던 조합: 처음 보는 회차만 new_showtime으로
                    e.kind, e.showtimes = "new_showtime", e.new_showtimes
                elif eid is not None:
                    new_events.append(eid)
            if e.kind == "new_showtime":
                keys = ",".join(f"{s['screen_no']}-{s['seq']}" for s in e.showtimes)
                eid = ev_store.create_event(self.conn, kind="new_showtime", dedup_key=f"new:{m}:{th}:{d}:{e.screen_type}:{keys}",
                                            payload={**base, "showtimes": e.showtimes}, now=now,
                                            detect_latency_sec=latency, **base)
                if eid is not None:
                    new_events.append(eid)

        # 카탈로그 보강
        catalog.observe_movie(self.conn, m, parsed.movie_names.get(m), d, bool(showtimes), now)
        specials = sorted({typ for _, typ in classified if typ in SPECIAL_TYPES and typ != OTHER})
        if specials and catalog.mark_first_special(self.conn, m, now):
            movie = catalog.get_movie(self.conn, m)
            theater = catalog.get_theater(self.conn, th)
            eid = ev_store.create_event(self.conn, kind="new_movie", dedup_key=f"newmovie:{m}",
                                        payload={"movie_no": m, "movie_name": movie and movie["name"],
                                                 "screen_type": specials[0], "screen_types": specials,
                                                 "theater_name": theater and theater["name"]},
                                        now=now, movie_no=m)
            if eid:
                new_events.append(eid)

        # 매칭 → 알림 생성 (같은 트랜잭션: 재시작해도 이벤트와 알림이 어긋나지 않는다)
        n_notif = 0
        if new_events:
            rules = rule_store.list_active(self.conn)
            movies = catalog.movies_by_no(self.conn)
            for eid in new_events:
                n_notif += matcher.match_event(self.conn, ev_store.get_event(self.conn, eid), rules, movies, self.s, now)

        # 대상 상태와 다음 조회 시각
        frontiers = crawl.schedule_frontiers(self.conn)
        with_sched = crawl.dates_with_schedule(self.conn)
        pr = planner.priority_for(key, today, frontiers, with_sched)
        streak = 0 if result_diff.changed else target_row["unchanged_streak"] + 1
        interval = planner.interval_for(pr, streak, self.s)
        crawl.record_poll(self.conn, key, now, ok=True, changed=result_diff.changed,
                          next_due_at=now + timedelta(seconds=interval), priority=pr, interval_sec=interval)
        crawl.record_metric(self.conn, now, key, "ok", result.http_status, result.latency_ms, len(showtimes),
                            result_diff.changed, None)
        if new_events:
            self._rules_sig = None  # 열린 조합이 생기면 계획(제외 대상)이 바뀔 수 있다
        return {"events": len(new_events), "notifications": n_notif, "showtimes": len(showtimes),
                "changed": result_diff.changed, "priority": pr, "interval": interval}

    def _error_delay(self, interval: int, errors: int) -> int:
        if errors <= 0:
            return interval
        return int(min(self.s.interval_max_sec, interval * 2 ** min(errors, 5)))

    async def _handle_error(self, key, target_row, result, now, err, summary) -> dict:
        errors = target_row["consecutive_errors"] + 1
        delay = self._error_delay(target_row["interval_sec"], errors)
        with tx(self.conn):
            crawl.record_metric(self.conn, now, key, "error", result.http_status, result.latency_ms, None, False, err)
            crawl.record_poll(self.conn, key, now, ok=False, changed=False, next_due_at=now + timedelta(seconds=delay))
        self.error_streak += 1
        summary["outcome"] = "error"
        summary["error"] = err
        if errors >= self.s.target_error_alert_threshold:
            await self.alerter.alert(self.conn, f"target_err:{'/'.join(key)}",
                                     f"조회 {errors}회 연속 실패 ({'/'.join(key)}): {err}\n마지막 성공 데이터를 계속 사용합니다.", now)
        if self.error_streak >= self.s.error_streak_block_threshold:
            self.error_streak = 0
            await self._enter_block(now, f"전체 연속 오류 {self.s.error_streak_block_threshold}회 (마지막: {err})")
        return summary

    # ── 유지보수 ──

    async def maintenance(self, now: datetime | None = None) -> dict:
        now = now or self.clock()
        today = local_today(now, self.s.tz)
        out = {"matched": 0, "initial": 0, "expired": 0, "deactivated": 0}
        with tx(self.conn):
            rules = rule_store.list_active(self.conn)
            movies = catalog.movies_by_no(self.conn)
            # 1) 매칭이 안 된 이벤트(프로세스 중단 등으로 남은 것)
            for ev in ev_store.unmatched_events(self.conn):
                matcher.match_event(self.conn, ev, rules, movies, self.s, now)
                out["matched"] += 1

            # 2) 새로 만들거나 바꾼 규칙: 이미 열려 있는 조합을 바로 알려준다
            open_rows = crawl.open_showtimes(self.conn, min_date=ymd(today))
            for rule in rules:
                if rule.initial_checked_at:
                    continue
                groups: dict[tuple, list[dict]] = {}
                for r in open_rows:
                    groups.setdefault((r["movie_no"], r["theater_code"], r["scn_date"], r["screen_type"]), []).append(r)
                for (gm, gt, gd, gtyp), rs in groups.items():
                    ev = ev_store.opened_events_for(self.conn, gm, gt, gd, gtyp)
                    if not ev:
                        continue
                    ev["payload"]["showtimes"] = [
                        {k: r[k] for k in ("screen_no", "seq", "screen_name", "start_tm", "end_tm", "free_seats", "total_seats", "screen_type")}
                        for r in rs
                    ]
                    out["initial"] += matcher.match_schedule_event(self.conn, ev, rules, movies, self.s, now,
                                                                   only_rule=rule, extra_detail={"already_open": True})
                rule_store.mark_initial_checked(self.conn, rule.id, now)

            # 3) 규칙 만료: 날짜가 모두 지남 / 고른 영화가 모두 상영 종료
            for rule in rules:
                reason = None
                if is_expired(rule.date_cond, today):
                    reason = "지정한 날짜가 모두 지났습니다"
                elif not expand(rule.date_cond, today, self.s.horizon_days) and rule.date_cond.kind in ("range", "dates"):
                    reason = "지정한 날짜가 모두 지났습니다"
                elif rule.movie_mode == "list" and rule.movies and all(not movies.get(mv, {}).get("active", 1) for mv in rule.movies):
                    reason = "고른 영화의 상영이 모두 끝났습니다"
                if not reason:
                    continue
                rule_store.set_status(self.conn, rule.id, "expired", now, reason)
                names = ", ".join(movies.get(mv, {}).get("name", mv) for mv in rule.movies) or "새 특별관 영화 전부"
                eid = ev_store.create_event(
                    self.conn, kind="rule_expired", dedup_key=f"expired:{rule.id}:{to_iso(rule.updated_at)}",
                    payload={"rule_id": rule.id, "summary": f"{names} · {describe(rule.date_cond)}", "reason": reason},
                    now=now, user_id=rule.user_id, rule_id=rule.id)
                if eid:
                    matcher.match_event(self.conn, ev_store.get_event(self.conn, eid), rules, movies, self.s, now)
                out["expired"] += 1

            # 4) 상영 종료 영화 비활성화(이력은 남김): 회차를 본 적이 있는데 최근 7일 넘게 어떤 날짜에서도 회차가 없고,
            #    그 영화의 대상을 최근 하루 안에 정상 조회한 경우만 (조회를 안 해서 모르는 것과 구분)
            cutoff = ymd(today - timedelta(days=7))
            for mv in movies.values():
                if not mv["active"] or not mv["last_showtime_date"] or mv["last_showtime_date"] >= cutoff:
                    continue
                recent = self.conn.execute(
                    "SELECT 1 FROM crawl_targets WHERE movie_no = ? AND last_ok_at > ? LIMIT 1",
                    (mv["movie_no"], to_iso(now - timedelta(days=1)))).fetchone()
                if recent:
                    catalog.deactivate_movie(self.conn, mv["movie_no"], now)
                    out["deactivated"] += 1

        if out["expired"] or out["initial"]:
            self._rules_sig = None
        return out

    def prune(self, now: datetime) -> dict:
        today = local_today(now, self.s.tz)
        with tx(self.conn):
            a = crawl.prune_metrics(self.conn, now - timedelta(days=30))
            b = crawl.prune_past_snapshots(self.conn, ymd(today - timedelta(days=3)))
        return {"metrics": a, "snapshots": b}


def wall_sleep_seconds(engine: Engine) -> float:
    return min(5.0, max(0.2, engine.seconds_until_next(engine.clock())))
