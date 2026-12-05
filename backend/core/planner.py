"""요청 계획.

1) 모든 활성 규칙을 합쳐 조회 대상 (영화, 극장, 날짜) 집합을 만든다. 같은 대상은 한 번만 조회한다.
   searchSchByMov 한 번이 그 날짜의 모든 상영관 종류를 돌려주므로 상영관 종류는 대상 키에 넣지 않는다.
2) 지난 날짜는 뺀다. 원하는 상영관 종류가 이미 모두 열려 있고, 그 대상을 보는 규칙이 전부 once 모드면
   더 볼 이유가 없으므로 뺀다(every 모드 규칙이 하나라도 있으면 새 회차를 봐야 하므로 남긴다).
3) 우선순위별 조회 주기를 정한다.
   hot  : 그 (영화, 극장)에서 일정이 공개된 가장 먼 날짜(frontier) 바로 다음 1~2일 — 다음에 열릴 가능성이 큼
   warm : 일정 정보가 전혀 없는 조합의 7일 이내
   cold : 이미 일정이 공개된 날짜(회차 스냅샷 또는 예매 가능 날짜 목록) / frontier에서 3~7일 / 정보 없는 8~14일
   far  : 그보다 먼 날짜
   예매 가능 날짜 목록(searchSiteScnscYmdListByMov)은 카탈로그 동기화 주기로만 받는다.
   변화 없는 조회가 이어지면 주기를 최대 2배까지 늘린다. 전체 속도 상한은 RateLimiter가 따로 강제한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .dates import expand, time_ok
from .store.rules import Rule
from .timeutil import parse_ymd, ymd

PRIORITY_ORDER = ("hot", "warm", "cold", "far")


@dataclass
class Target:
    movie_no: str
    theater_code: str
    scn_date: str
    screen_types: set[str] = field(default_factory=set)
    rule_ids: set[int] = field(default_factory=set)

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.movie_no, self.theater_code, self.scn_date)


def movie_usable(m: dict | None) -> bool:
    return bool(m and m["active"] and not m.get("needs_review"))


def theater_usable(t: dict | None) -> bool:
    return bool(t and t["active"] and not t.get("needs_review"))


def rule_movies(rule: Rule, movies: dict[str, dict], baseline_at: str | None = None) -> list[str]:
    """규칙이 보는 영화 목록.

    list    : 고른 영화 중 카탈로그에서 활성인 것
    all_new : 규칙을 만든 뒤, 그리고 첫 카탈로그 동기화(기준선) 뒤에 새로 들어온 영화 중
              CGV 특별관 목록에서 규칙이 고른 상영관 종류가 확인된 것
              (기준선을 두지 않으면 첫 동기화 때 현재 상영작 전부가 '새 영화'가 되어 요청이 폭증한다)
    """
    if rule.movie_mode == "list":
        return [m for m in rule.movies if movie_usable(movies.get(m))]
    import json

    from .timeutil import from_iso

    base = from_iso(baseline_at) if baseline_at else None
    out = []
    for no, m in movies.items():
        if not movie_usable(m) or m["source"] != "cgv":
            continue
        created = from_iso(m["created_at"])
        if created < rule.created_at or (base and created <= base):
            continue
        if set(json.loads(m.get("special_types") or "[]")) & set(rule.screen_types):
            out.append(no)
    return out


def rule_satisfied(rule: Rule, key: tuple[str, str, str], open_rows: list[dict]) -> bool:
    """once 규칙이 이 대상에서 원하는 상영관 종류를 (시간대 조건까지 맞춰) 모두 열린 상태로 확인했는지."""
    m, t, d = key
    have = {
        r["screen_type"] for r in open_rows
        if r["movie_no"] == m and r["theater_code"] == t and r["scn_date"] == d
        and time_ok(r["start_tm"], rule.time_from, rule.time_to)
    }
    return set(rule.screen_types) <= have


def compute_targets(rules: list[Rule], movies: dict[str, dict], theaters: dict[str, dict], today: date,
                    horizon_days: int, open_rows: list[dict], baseline_at: str | None = None
                    ) -> dict[tuple[str, str, str], Target]:
    targets: dict[tuple[str, str, str], Target] = {}
    keep_reasons: dict[tuple[str, str, str], bool] = {}
    for rule in rules:
        if rule.status != "active":
            continue
        dates = [ymd(d) for d in expand(rule.date_cond, today, horizon_days)]
        usable_theaters = [t for t in rule.theaters if theater_usable(theaters.get(t))]
        for m in rule_movies(rule, movies, baseline_at):
            for t in usable_theaters:
                for d in dates:
                    key = (m, t, d)
                    need = rule.notify_mode == "every" or not rule_satisfied(rule, key, open_rows)
                    tg = targets.setdefault(key, Target(m, t, d))
                    tg.screen_types.update(rule.screen_types)
                    tg.rule_ids.add(rule.id)
                    keep_reasons[key] = keep_reasons.get(key, False) or need
    return {k: v for k, v in targets.items() if keep_reasons.get(k)}


def priority_for(key: tuple[str, str, str], today: date, frontiers: dict[tuple[str, str], str],
                 dates_with_schedule: set[tuple[str, str, str]],
                 bookable: dict[tuple[str, str], set[str]] | None = None) -> str:
    """조회 우선순위.

    bookable: 카탈로그 동기화(하루 1회)로 받은 (영화, 극장)별 예매 가능 날짜. 없으면 회차 스냅샷만으로 판단.
      - 이미 일정이 공개된 날짜(스냅샷에 회차 있음 또는 예매 가능 날짜) → cold (열린 뒤의 새 회차만 기다림)
      - 공개된 가장 먼 날짜(frontier) 다음 1~2일 → hot (다음에 열릴 가능성이 가장 큼)
      - frontier 이전인데 일정이 없는 날(휴관·편성 제외) → cold
      - frontier에서 3~7일 → cold, 그보다 멀면 far
      - 정보가 전혀 없는 조합 → 오늘부터의 거리로 warm/cold/far
    """
    m, t, d = key
    day = parse_ymd(d)
    known = bookable.get((m, t)) if bookable else None
    if key in dates_with_schedule or (known and d in known):
        return "cold"
    candidates = [x for x in (frontiers.get((m, t)), max(known) if known else None) if x]
    if candidates:
        gap = (day - parse_ymd(max(candidates))).days
        if gap <= 0:
            return "cold"
        if gap <= 2:
            return "hot"
        if gap <= 7:
            return "cold"
        return "far"
    dist = (day - today).days
    if dist <= 7:
        return "warm"
    if dist <= 14:
        return "cold"
    return "far"


def interval_for(priority: str, unchanged_streak: int, settings) -> int:
    if priority in ("trigger", "sweep"):  # 신호 방식: 고정 점검 간격(변화 없음 배수 없음)
        return int(settings.sweep_interval_sec)
    base = {
        "hot": settings.interval_hot_sec,
        "warm": settings.interval_warm_sec,
        "cold": settings.interval_cold_sec,
        "far": settings.interval_far_sec,
    }[priority]
    factor = min(2.0, 1.0 + unchanged_streak / 20.0)
    return int(min(settings.interval_max_sec, base * factor))


# 요청 수요가 시간당 상한을 넘을 때 무엇을 먼저 볼지: 시작 시각 공정 큐(SFQ, 가상 시계).
# 대상마다 가상 종료 시각을 두고, 조회할 때마다 1/가중치만큼 늘린다. 마감이 지난 대상 중 시작 태그
# max(현재 가상 시각, 그 대상의 종료 시각)가 가장 작은 것을 고른다. 모두 밀려 있으면 각 대상이 가중치
# 비율만큼 용량을 나눠 받는다(hot 16 : warm 6 : cold 2 : far 1). 수요가 상한 이하면 마감 순서와 같다.
PRIORITY_WEIGHT = {"trigger": 32.0, "hot": 16.0, "warm": 6.0, "sweep": 2.0, "cold": 2.0, "far": 1.0}


class FairQueue:
    def __init__(self):
        self.vtime = 0.0
        self.finish: dict = {}

    def pick(self, due: list[dict], key_fn) -> dict | None:
        if not due:
            return None
        best = min(due, key=lambda t: (max(self.vtime, self.finish.get(key_fn(t), 0.0)), t["next_due_at"]))
        k = key_fn(best)
        start = max(self.vtime, self.finish.get(k, 0.0))
        self.vtime = start
        self.finish[k] = start + 1.0 / PRIORITY_WEIGHT.get(best["priority"], 1.0)
        return best

    def forget(self, keep: set) -> None:
        """조회 대상에서 빠진 키 정리."""
        for k in [k for k in self.finish if k not in keep]:
            del self.finish[k]


# ── 날짜 목록 신호 방식 ──
# CGV 특별관 영화 목록(필터 요청)으로 확인할 수 있는 종류. 이 종류만 고른 대상은 영화가 그 목록에 있어야 점검한다.
LIST_TYPES = frozenset({"IMAX", "SCREENX", "4DX", "DOLBY"})


def special_plausible(screen_types: set[str], movie: dict | None) -> bool:
    """원하는 상영관이 이 영화에 생길 수 있는지. 목록으로 확인 못 하는 종류(TEMPUR 등)가 있으면 항상 가능."""
    import json

    if any(t not in LIST_TYPES for t in screen_types):
        return True
    have = set(json.loads((movie or {}).get("special_types") or "[]"))
    return bool(have & set(screen_types))


def signal_ready(pair_row: dict | None, now, settings, n_pairs: int) -> bool:
    """이 (영화, 극장)의 날짜 목록 신호를 믿을 수 있는지. 아니면 현행 방식으로 처리."""
    from datetime import timedelta

    from .timeutil import from_iso

    if not settings.signal_enabled or not pair_row or pair_row["status"] != "ok":
        return False
    if pair_row.get("mixed_until") and from_iso(pair_row["mixed_until"]) > now:
        return False
    fresh = max(timedelta(minutes=30), 3 * timedelta(minutes=date_check_interval_min(n_pairs, settings)))
    return now - from_iso(pair_row["synced_at"]) <= fresh


def date_check_interval_min(n_pairs: int, settings) -> float:
    """쌍별 날짜 목록 확인 간격(분): max(최소 간격, 쌍 수 × 60 / 시간당 예산)."""
    return max(settings.date_signal_min_interval_min, n_pairs * 60.0 / max(1, settings.date_signal_budget_per_hour))


def classify_signal(key, target, pair_row, existing_row, with_sched: set, movie: dict | None) -> str | None:
    """신호 방식 대상의 우선순위. None이면 회차를 조회하지 않는다(날짜 목록이 대신 지켜봄).

    - 일정이 공개되지 않은 날짜 → None
    - 공개됐지만 원하는 특별관이 이 영화에 생길 수 없음(CGV 특별관 목록에 없음) → None
    - 공개됐고 아직 한 번도 조회 안 함, 또는 날짜 목록에 새로 나타나 trigger로 표시됨 → trigger(즉시)
    - 그 외 공개된 날짜 → sweep(전체 점검 간격)
    """
    d = key[2]
    if d not in pair_row["dates"] and key not in with_sched:
        return None
    if not special_plausible(target.screen_types, movie):
        return None
    if existing_row is None or not existing_row.get("last_ok_at") or existing_row["priority"] == "trigger":
        return "trigger"
    return "sweep"
