"""감지 엔진: 요청 계획 반영, 조회 1건 처리, 차단 백오프, 규칙 만료 등 유지보수.

worker 프로세스가 이 클래스를 루프로 돌린다. 테스트에서는 가짜 CGV 클라이언트와 고정 시각으로 직접 호출한다.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from ..core import matcher, planner
from ..core.cgv.client import FetchResult, Outcome
from ..core.cgv.parser import ParseError, parse_search_sch_by_mov
from ..core.dates import describe, expand, is_expired
from ..core.db import tx
from ..core.detector import diff
from ..core.ratelimit import RateLimiter
from ..core.screens import OTHER, classify
from ..core.cgv.catalog_parser import parse_dates
from ..core.store import catalog, crawl, kv
from ..core.store import signal as sig_store
from ..core.store import events as ev_store
from ..core.store import rules as rule_store
from ..core.timeutil import from_iso, local_today, to_iso, utcnow, ymd

log = logging.getLogger("cgv.engine")

BLOCK_KEY = "cgv_block"


class Engine:
    def __init__(self, conn, settings, client, alerter, *, clock=utcnow, limiter: RateLimiter | None = None,
                 sleep=asyncio.sleep):
        self.sleep = sleep  # 테스트에서 가짜 시계와 맞추기 위해 주입
        self.conn = conn
        self.s = settings
        self.client = client
        self.alerter = alerter
        self.clock = clock
        self._rules_sig: str | None = None
        self._last_plan_at: datetime | None = None
        self.error_streak = 0
        self._req_ts: datetime | None = None
        self._fair = planner.FairQueue()  # 수요가 상한을 넘을 때 우선순위 가중 공정 분배
        now = clock()
        if limiter is None:
            hist = [t.timestamp() for t in crawl.request_timestamps_since(conn, now - timedelta(hours=1))]
            limiter = RateLimiter(settings.request_min_interval_sec, settings.max_requests_per_hour, hist)
        self.limiter = limiter
        # 회차 조회(searchSchByMov, Turnstile 처리가 붙은 요청) 전용 상한. 전체 상한 안에서 따로 강제한다.
        hist_s = [t.timestamp() for t in crawl.request_timestamps_since(conn, now - timedelta(hours=1), "searchSchByMov")]
        self.sch_limiter = RateLimiter(settings.request_min_interval_sec, settings.schedule_max_per_hour, hist_s)
        self._pairs: set[tuple[str, str]] = set()  # 날짜 목록으로 지켜보는 (영화, 극장)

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

    async def wait_for_slot(self) -> None:
        """차단·속도 상한이 허락할 때까지 기다린다(카탈로그 목록 요청용)."""
        from .catalog_sync import SyncAborted

        while True:
            now = self.clock()
            if self.blocked_until(now):
                raise SyncAborted("차단 백오프 중")
            w = self.limiter.wait_time(now.timestamp())
            if w <= 0:
                return
            await self.sleep(w)

    # ── 카탈로그 ──

    def catalog_due(self, now: datetime | None = None) -> bool:
        from . import catalog_sync

        now = now or self.clock()
        return not self.blocked_until(now) and catalog_sync.is_due(self.conn, self.s, now)

    def special_due(self, now: datetime | None = None) -> bool:
        from . import catalog_sync

        now = now or self.clock()
        return not self.blocked_until(now) and catalog_sync.special_due(self.conn, self.s, now)

    async def sync_special(self) -> dict:
        from . import catalog_sync

        out = await catalog_sync.run_special(self)
        self._rules_sig = None
        return out

    async def sync_catalog(self) -> dict:
        from . import catalog_sync

        out = await catalog_sync.run(self)
        self._rules_sig = None
        return out

    # ── 계획 ──

    def replan(self, now: datetime, force: bool = False) -> dict:
        sig = f"{rule_store.change_signature(self.conn)}|{kv.get(self.conn, 'catalog_version', 0)}"
        if not force and sig == self._rules_sig and self._last_plan_at and now - self._last_plan_at < timedelta(minutes=5):
            return {"skipped": True}
        today = local_today(now, self.s.tz)
        rules = rule_store.list_active(self.conn)
        movies = catalog.movies_by_no(self.conn)
        theaters = catalog.theaters_by_code(self.conn)
        open_rows = crawl.open_showtimes(self.conn, min_date=ymd(today))
        targets = planner.compute_targets(rules, movies, theaters, today, self.s.horizon_days, open_rows,
                                          kv.get(self.conn, "catalog_baseline_at"))
        frontiers = crawl.schedule_frontiers(self.conn)
        with_sched = crawl.dates_with_schedule(self.conn)
        existing = crawl.all_targets(self.conn)
        watched = {(k[0], k[1]) for k in targets}
        added = removed = 0
        active: set = set()
        modes = {"signal": 0, "fallback": 0, "skipped": 0}
        with tx(self.conn):
            if self.s.signal_enabled:
                sig_store.ensure(self.conn, watched, now)
            prows = sig_store.pairs(self.conn)
            bookable = self._fallback_bookable(prows, now)
            for key, tg in targets.items():
                prow = prows.get((key[0], key[1]))
                if self.s.signal_enabled and prow and prow["status"] == "new":
                    modes["skipped"] += 1  # 첫 날짜 목록을 받을 때까지 회차 조회 보류(날짜 목록 확인이 먼저 나감)
                    continue
                if planner.signal_ready(prow, now, self.s, len(watched)):
                    pr = planner.classify_signal(key, tg, prow, existing.get(key), with_sched, movies.get(key[0]))
                    if pr is None:
                        modes["skipped"] += 1  # 날짜 목록이 대신 지켜봄
                        continue
                    modes["signal"] += 1
                else:
                    pr = planner.priority_for(key, today, frontiers, with_sched, bookable)
                    modes["fallback"] += 1
                active.add(key)
                streak = existing[key]["unchanged_streak"] if key in existing else 0
                interval = planner.interval_for(pr, streak, self.s)
                if key in existing and pr != "trigger":
                    last = from_iso(existing[key]["last_polled_at"]) or now
                    # 연속 오류 중인 대상은 오류 백오프 간격을 유지한다(재계획이 백오프를 풀지 않도록)
                    due = last + timedelta(seconds=self._error_delay(interval, existing[key]["consecutive_errors"]))
                else:
                    due = now
                    added += key not in existing
                crawl.upsert_target(self.conn, key, pr, interval, due, now)
            for key in existing:
                if key not in active:
                    crawl.delete_target(self.conn, key)
                    removed += 1
            # 차단 백오프 중이면 새 대상도 백오프 이후로
            until = self.blocked_until(now)
            if until:
                crawl.postpone_all(self.conn, until)
        self._fair.forget(active)
        self._pairs = watched if self.s.signal_enabled else set()
        self._rules_sig = sig
        self._last_plan_at = now
        if added or removed:
            log.info("요청 계획 갱신: 회차 조회 대상 %d개 (추가 %d, 제거 %d) · 신호 %d, 현행 %d, 날짜 목록이 지켜봄 %d · 쌍 %d",
                     len(active), added, removed, modes["signal"], modes["fallback"], modes["skipped"], len(watched))
        return {"targets": len(active), "added": added, "removed": removed, **modes, "pairs": len(watched)}

    def _fallback_bookable(self, prows: dict, now: datetime) -> dict:
        """현행 방식 우선순위에 쓸 예매 가능 날짜. 섞인 쌍(다른 극장 날짜 포함)은 쓰지 않는다."""
        out = {}
        for k, r in prows.items():
            if r["status"] != "ok" or (r.get("mixed_until") and from_iso(r["mixed_until"]) > now):
                continue
            if now - from_iso(r["synced_at"]) <= timedelta(hours=self.s.date_list_max_age_hours):
                out[k] = r["dates"]
        return out

    # ── 조회 ──

    def seconds_until_next(self, now: datetime) -> float:
        """다음 요청까지 기다릴 초 (대상 마감, 날짜 목록 확인, 차단, 속도 상한 중)."""
        until = self.blocked_until(now)
        if until:
            return (until - now).total_seconds()
        waits = []
        t = crawl.next_due(self.conn)
        if t:
            waits.append(max((from_iso(t["next_due_at"]) - now).total_seconds(),
                             self.sch_limiter.wait_time(now.timestamp())))
        p = self._due_pair_row(None)
        if p and p.get("next_check_at"):
            waits.append((from_iso(p["next_check_at"]) - now).total_seconds())
        if not waits:
            return 30.0
        return max(0.0, min(waits), self.limiter.wait_time(now.timestamp()))

    def _due_pair_row(self, now: datetime | None) -> dict | None:
        """다음에 날짜 목록을 확인할 (영화, 극장). now가 주어지면 그 시각까지 마감된 것만."""
        if not self._pairs:
            return None
        best = None
        for (m, t), r in sig_store.pairs(self.conn).items():
            if (m, t) not in self._pairs or not r.get("next_check_at"):
                continue
            if now is not None and from_iso(r["next_check_at"]) > now:
                continue
            if best is None or r["next_check_at"] < best["next_check_at"]:
                best = r
        return best

    async def poll_once(self) -> dict | None:
        """가능하면 요청 1건(날짜 목록 확인 또는 회차 조회)을 보내고 처리한다. 보내지 않았으면 None."""
        now = self.clock()
        if self.blocked_until(now) or self.limiter.wait_time(now.timestamp()) > 0:
            return None
        if self.s.signal_enabled:
            p = self._due_pair_row(now)
            if p:
                pair = (p["movie_no"], p["theater_code"])
                self.limiter.record(now.timestamp())
                result = await self.client.date_list(*pair)
                return await self._process_date_list(pair, result, self.clock(), started_at=now)
        if self.sch_limiter.wait_time(now.timestamp()) > 0:
            return None
        t = self._fair.pick(crawl.due_targets(self.conn, now),
                            lambda r: (r["movie_no"], r["theater_code"], r["scn_date"]))
        if not t:
            return None
        key = (t["movie_no"], t["theater_code"], t["scn_date"])
        self.limiter.record(now.timestamp())
        self.sch_limiter.record(now.timestamp())
        result = await self.client.search_sch_by_mov(*key)
        return await self.process(key, t, result, self.clock(), started_at=now)

    async def _process_date_list(self, pair, result: FetchResult, now: datetime, started_at: datetime) -> dict:
        """날짜 목록 확인 결과 처리: 새 날짜 → 그 날짜만 즉시 회차 조회(trigger). 실패 → 그 쌍은 현행 방식."""
        m, t = pair
        summary = {"key": (m, t, "날짜목록"), "kind": "date_list", "outcome": result.outcome.value, "events": 0,
                   "notifications": 0}
        interval = timedelta(minutes=planner.date_check_interval_min(len(self._pairs), self.s))
        dates = None
        err = result.error
        if result.outcome == Outcome.OK:
            try:
                dates = parse_dates(result.payload)
            except ParseError as e:
                err = f"파싱 실패: {e}"
        with tx(self.conn):
            crawl.record_metric(self.conn, started_at, (m, t, None),
                                "ok" if dates is not None else result.outcome.value if result.outcome != Outcome.OK else "error",
                                result.http_status, result.latency_ms, len(dates) if dates is not None else None,
                                False, None if dates is not None else err, endpoint="searchSiteScnscYmdListByMov")
            if dates is not None:
                r = sig_store.save_ok(self.conn, m, t, dates, now, now + interval)
                if r["initial"]:
                    sig_store.observe(self.conn, now, "date_initial", m, t, None, dates=dates)
                for d in r["added"]:
                    sig_store.observe(self.conn, now, "date_added", m, t, d)
                    # 이미 대상 행이 있으면 trigger로 바꿔 바로 조회. 없으면 다음 재계획에서 trigger로 생긴다.
                    self.conn.execute(
                        "UPDATE crawl_targets SET priority = 'trigger', next_due_at = ? "
                        "WHERE movie_no = ? AND theater_code = ? AND scn_date = ?", (to_iso(now), m, t, d))
                for d in r["removed"]:
                    sig_store.observe(self.conn, now, "date_removed", m, t, d)
                if r["recovered"]:
                    sig_store.observe(self.conn, now, "recovered", m, t, None)
                summary.update(dates=len(dates), added=r["added"], removed=r["removed"])
                if r["added"] or r["initial"] or r["recovered"]:
                    self._rules_sig = None
            else:
                prev = sig_store.get(self.conn, m, t)
                fails = (prev["fail_streak"] if prev else 0) + 1
                sig_store.save_failed(self.conn, m, t, now, now + min(timedelta(hours=1), interval * 2 ** min(5, fails)))
                sig_store.observe(self.conn, now, "fallback", m, t, None, error=err)
                summary["error"] = err
                self._rules_sig = None
        if dates is None:
            if result.outcome == Outcome.BLOCKED:
                await self._enter_block(now, f"날짜 목록 {err} ({m}/{t})")
            else:
                await self.alerter.alert(
                    self.conn, "datelist_fallback",
                    f"날짜 목록 요청 실패({m}/{t}): {err}\n이 (영화, 극장)은 현행 방식(우선순위 회차 조회)으로 자동 전환했습니다.",
                    now, throttle_sec=6 * 3600)
                self.error_streak += 1
                if self.error_streak >= self.s.error_streak_block_threshold:
                    self.error_streak = 0
                    await self._enter_block(now, f"전체 연속 오류 {self.s.error_streak_block_threshold}회 (마지막: {err})")
            summary["outcome"] = "blocked" if result.outcome == Outcome.BLOCKED else "error"
        else:
            self.error_streak = 0
            await self._clear_block(now)
        return summary

    async def process(self, key, target_row: dict, result: FetchResult, now: datetime,
                      started_at: datetime | None = None) -> dict:
        m, th, d = key
        self._req_ts = started_at or now  # crawl_metrics.ts = 요청 시작 시각 (속도 상한 감사용)
        summary = {"key": key, "outcome": result.outcome.value, "events": 0, "notifications": 0}

        if result.outcome == Outcome.BLOCKED:
            with tx(self.conn):
                crawl.record_metric(self.conn, self._req_ts, key, "blocked", result.http_status, result.latency_ms, None, False, result.error)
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
            showtimes, mismatch = self._filter_site(key, parsed, target_row, alerts)
            summary.update(self._apply_schedule(key, target_row, showtimes, mismatch, result, now, today, alerts))

        for k, text in alerts:
            await self.alerter.alert(self.conn, k, text, now, throttle_sec=6 * 3600)
        if summary["outcome"] == "ok":
            self.error_streak = 0
            await self._clear_block(now)
        return summary

    def _filter_site(self, key, parsed, target_row: dict, alerts: list) -> tuple[list, str | None]:
        """요청한 극장의 회차만 남긴다. (남은 회차, 다른 극장 회차만 왔을 때 그 극장 설명 또는 None)

        실제 사례: 오디세이를 siteNo=0013(용산아이파크몰)으로 조회하면 P013(씨네드쉐프 용산) 회차만 돌아온다.
        0013은 CGV 극장 목록상 올바른 코드이고 P013은 별개 극장이므로, 이것은 "아직 용산아이파크몰 회차가 없음"이라는
        정상 대기 상태다. 다른 극장 회차는 버리고(이름·코드를 바꾸지 않음) 규칙은 계속 감시 중으로 둔다.
        관리자 경고는 보내지 않는다(경고는 극장이 카탈로그에 없거나 비활성일 때만, maintenance 참고).
        반환하는 설명은 관리자 통계의 참고 정보로만 기록한다.
        """
        th = key[1]
        mine = [s for s in parsed.showtimes if s.site_no == th]
        others = {s.site_no: s.site_name for s in parsed.showtimes if s.site_no != th}
        if others and not mine:
            return [], ", ".join(f"{no} {nm}" for no, nm in sorted(others.items()))
        return mine, None

    def _apply_schedule(self, key, target_row, showtimes, mismatch, result, now, today, alerts) -> dict:
        """트랜잭션 안에서 호출된다. 스냅샷 비교 → 이벤트 → 매칭 → 대상 상태 갱신."""
        m, th, d = key
        classified = []
        for st in showtimes:
            typ = classify(st.tc_grade_cd, st.grade_cd, st.movknd)
            classified.append((st, typ))
            if catalog.observe_grade(self.conn, st, typ, now) and typ == OTHER:
                alerts.append((f"grade:{st.tc_grade_cd}:{st.grade_cd}:{st.movknd}",
                               f"분류할 수 없는 상영관: tcscnsGradCd={st.tc_grade_cd}({st.tc_grade_nm}) "
                               f"sascnsGradCd={st.grade_cd}({st.grade_nm}) movkndDsplNm={st.movknd!r} "
                               f"상영관 {st.screen_name!r}. 이 회차는 '기타'로 분류돼 어떤 규칙에도 걸리지 않습니다."))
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

        catalog.observe_movie(self.conn, m, d, bool(showtimes), now)

        # 매칭 → 알림 생성 (같은 트랜잭션: 재시작해도 이벤트와 알림이 어긋나지 않는다)
        n_notif = 0
        if new_events:
            rules = rule_store.list_active(self.conn)
            movies = catalog.movies_by_no(self.conn)
            for eid in new_events:
                n_notif += matcher.match_event(self.conn, ev_store.get_event(self.conn, eid), rules, movies, self.s, now)

        # 날짜 목록 신호 검증: 목록에 있는 날짜인데 요청 극장 회차가 없으면 '섞임' 의심
        prow = sig_store.get(self.conn, m, th) if self.s.signal_enabled else None
        if prow and prow["status"] == "ok" and d in prow["dates"] and not showtimes:
            reason = None
            if mismatch:
                reason = f"날짜 목록에 다른 극장({mismatch}) 날짜가 섞임"
            elif target_row.get("priority") == "trigger" and sig_store.add_empty_hit(self.conn, m, th) >= 2:
                # 날짜 목록에 새로 뜬 날짜를 처음 조회했는데 빈 응답인 경우만 센다(같은 날짜 반복 점검은 세지 않음)
                reason = "날짜 목록에 있는 날짜 2곳 이상에서 회차가 없음"
            if reason and sig_store.mark_mixed(self.conn, m, th, now + timedelta(hours=24), reason):
                sig_store.observe(self.conn, now, "mixed", m, th, d, reason=reason)
                log.warning("날짜 목록 섞임(%s/%s): %s — 24시간 동안 현행 방식으로 처리", m, th, reason)
                self._rules_sig = None
                prow = sig_store.get(self.conn, m, th)

        # 오픈 감지 관측 기록(시뮬레이션 가정 재검증용): 어떤 경로로, 날짜 목록에 뜬 뒤 얼마 만에
        for eid in new_events:
            ev = ev_store.get_event(self.conn, eid)
            if ev["kind"] in ("opened", "new_showtime"):
                listed = sig_store.first_listed_at(self.conn, m, th, d)
                sig_store.observe(self.conn, now, "detected", m, th, d, event=ev["kind"], screen_type=ev["screen_type"],
                                  path=target_row.get("priority"), listed_at=listed,
                                  since_listed_sec=(now - from_iso(listed)).total_seconds() if listed else None,
                                  since_prev_poll_sec=latency)

        # 대상 상태와 다음 조회 시각
        frontiers = crawl.schedule_frontiers(self.conn)
        with_sched = crawl.dates_with_schedule(self.conn)
        prows = sig_store.pairs(self.conn)
        if planner.signal_ready(prow, now, self.s, max(1, len(self._pairs))) and target_row.get("priority") in ("trigger", "sweep"):
            pr = "sweep"
        else:
            pr = planner.priority_for(key, today, frontiers, with_sched, self._fallback_bookable(prows, now))
        streak = 0 if result_diff.changed else target_row["unchanged_streak"] + 1
        interval = planner.interval_for(pr, streak, self.s)
        crawl.record_poll(self.conn, key, now, ok=True, changed=result_diff.changed,
                          next_due_at=now + timedelta(seconds=interval), priority=pr, interval_sec=interval,
                          site_mismatch=mismatch)
        crawl.record_metric(self.conn, self._req_ts, key, "ok", result.http_status, result.latency_ms, len(showtimes),
                            result_diff.changed, None)
        if new_events:
            self._rules_sig = None  # 열린 조합이 생기면 계획(제외 대상)이 바뀔 수 있다
        return {"events": len(new_events), "notifications": n_notif, "showtimes": len(showtimes),
                "changed": result_diff.changed, "priority": pr, "interval": interval, "other_site_only": mismatch}

    def _error_delay(self, interval: int, errors: int) -> int:
        if errors <= 0:
            return interval
        return int(min(self.s.interval_max_sec, interval * 2 ** min(errors, 5)))

    async def _handle_error(self, key, target_row, result, now, err, summary) -> dict:
        errors = target_row["consecutive_errors"] + 1
        delay = self._error_delay(target_row["interval_sec"], errors)
        with tx(self.conn):
            crawl.record_metric(self.conn, self._req_ts, key, "error", result.http_status, result.latency_ms, None, False, err)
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
        out = {"matched": 0, "initial": 0, "expired": 0}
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

            # 3) 활성 규칙이 고른 극장이 카탈로그에 없거나 비활성 → 관리자 경고(하루 1회)
            theaters = catalog.theaters_by_code(self.conn)
            bad_theaters: dict[str, list[int]] = {}
            for rule in rules:
                for code in rule.theaters:
                    t = theaters.get(code)
                    if not t or not t["active"] or t["needs_review"]:
                        bad_theaters.setdefault(code, []).append(rule.id)
            theater_alerts = [
                (f"theater_missing:{code}",
                 f"극장 {code}({theaters[code]['name'] if code in theaters else '이름 없음'})이(가) CGV 극장 목록에 "
                 f"{'없습니다' if code not in theaters or theaters[code]['needs_review'] else '더 이상 없습니다(비활성)'}. "
                 f"이 극장은 조회하지 않습니다. 규칙 {', '.join(f'#{i}' for i in ids)}을(를) 확인해 주세요.")
                for code, ids in sorted(bad_theaters.items())
            ]

            # 4) 규칙 만료: 날짜가 모두 지남 / 고른 영화가 모두 상영 종료
            for rule in rules:
                reason = None
                if is_expired(rule.date_cond, today):
                    reason = "지정한 날짜가 모두 지났습니다"
                elif not expand(rule.date_cond, today, self.s.horizon_days) and rule.date_cond.kind in ("range", "dates"):
                    reason = "지정한 날짜가 모두 지났습니다"
                elif rule.movie_mode == "list" and rule.movies and all(not movies.get(mv, {}).get("active", 1) for mv in rule.movies):
                    reason = "고른 영화가 모두 CGV 상영 목록에서 빠졌습니다(상영 종료)"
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


        for key, text in theater_alerts:
            await self.alerter.alert(self.conn, key, text, now, throttle_sec=24 * 3600)
        out["theater_alerts"] = len(theater_alerts)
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
