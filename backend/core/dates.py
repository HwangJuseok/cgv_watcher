"""날짜 조건.

규칙에는 구체적인 날짜 목록 대신 "조건"을 저장하고, 매번 오늘(한국 시간) 기준으로 계산한다.
지난 날짜는 자동으로 빠진다.

kind:
  all       오늘 이후 전부 (horizon_days까지)
  range     기간 start~end (YYYYMMDD)
  dates     특정 날짜 목록
  weekends  주말(토·일)만 — 공휴일은 포함하지 않는다
  weekdays  특정 요일 (0=월 … 6=일)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from .timeutil import WEEKDAY_KO, fmt_date_ko, parse_ymd, ymd

KINDS = ("all", "range", "dates", "weekends", "weekdays")


class DateCondError(ValueError):
    pass


@dataclass(frozen=True)
class DateCondition:
    kind: str
    start: str | None = None
    end: str | None = None
    dates: tuple[str, ...] = field(default_factory=tuple)
    weekdays: tuple[int, ...] = field(default_factory=tuple)

    @staticmethod
    def from_dict(d: dict) -> "DateCondition":
        kind = d.get("kind")
        if kind not in KINDS:
            raise DateCondError(f"알 수 없는 날짜 조건: {kind}")
        cond = DateCondition(
            kind=kind,
            start=d.get("start"),
            end=d.get("end"),
            dates=tuple(sorted(set(d.get("dates") or []))),
            weekdays=tuple(sorted(set(int(x) for x in (d.get("weekdays") or [])))),
        )
        cond.validate()
        return cond

    def to_dict(self) -> dict:
        out: dict = {"kind": self.kind}
        if self.kind == "range":
            out.update(start=self.start, end=self.end)
        elif self.kind == "dates":
            out["dates"] = list(self.dates)
        elif self.kind == "weekdays":
            out["weekdays"] = list(self.weekdays)
        return out

    def validate(self) -> None:
        try:
            if self.kind == "range":
                if not self.start or not self.end:
                    raise DateCondError("기간 조건에는 start와 end가 필요합니다")
                if parse_ymd(self.start) > parse_ymd(self.end):
                    raise DateCondError("기간의 시작이 끝보다 늦습니다")
            elif self.kind == "dates":
                if not self.dates:
                    raise DateCondError("특정 날짜를 1개 이상 골라야 합니다")
                for s in self.dates:
                    parse_ymd(s)
            elif self.kind == "weekdays":
                if not self.weekdays or any(w < 0 or w > 6 for w in self.weekdays):
                    raise DateCondError("요일은 0(월)~6(일) 중 1개 이상이어야 합니다")
        except ValueError as e:
            if isinstance(e, DateCondError):
                raise
            raise DateCondError(f"날짜 형식 오류(YYYYMMDD): {e}") from e


def expand(cond: DateCondition, today: date, horizon_days: int) -> list[date]:
    """오늘 이후의 구체적인 날짜 목록. 열린 조건(all/weekends/weekdays)은 horizon_days까지만 본다."""
    horizon_end = today + timedelta(days=horizon_days - 1)
    if cond.kind == "dates":
        return [d for d in (parse_ymd(s) for s in cond.dates) if d >= today]
    if cond.kind == "range":
        start = max(parse_ymd(cond.start), today)
        end = parse_ymd(cond.end)
        return [start + timedelta(days=i) for i in range((end - start).days + 1)] if start <= end else []

    days = [today + timedelta(days=i) for i in range((horizon_end - today).days + 1)]
    if cond.kind == "all":
        return days
    if cond.kind == "weekends":
        return [d for d in days if d.weekday() >= 5]
    if cond.kind == "weekdays":
        return [d for d in days if d.weekday() in cond.weekdays]
    raise DateCondError(cond.kind)


def is_expired(cond: DateCondition, today: date) -> bool:
    """닫힌 조건(range/dates)의 날짜가 모두 지났는지. 열린 조건은 날짜로는 만료되지 않는다."""
    if cond.kind == "dates":
        return all(parse_ymd(s) < today for s in cond.dates)
    if cond.kind == "range":
        return parse_ymd(cond.end) < today
    return False


def contains(cond: DateCondition, d: date, today: date, horizon_days: int) -> bool:
    return d in set(expand(cond, today, horizon_days))


def describe(cond: DateCondition) -> str:
    if cond.kind == "all":
        return "오늘 이후 전부"
    if cond.kind == "weekends":
        return "주말만"
    if cond.kind == "weekdays":
        return "매주 " + "·".join(WEEKDAY_KO[w] for w in cond.weekdays)
    if cond.kind == "range":
        return f"{fmt_date_ko(parse_ymd(cond.start))} ~ {fmt_date_ko(parse_ymd(cond.end))}"
    return ", ".join(fmt_date_ko(parse_ymd(s)) for s in cond.dates)


# ── 시간대 조건 ──

def parse_hhmm(s: str | None) -> str | None:
    """'18:00' / '1800' → '1800'. 빈 값은 None."""
    if s is None or s == "":
        return None
    t = s.replace(":", "")
    if len(t) != 4 or not t.isdigit() or int(t[:2]) > 29 or int(t[2:]) > 59:
        raise DateCondError(f"시간 형식 오류(HH:MM): {s}")
    return t


def time_ok(start_hhmm: str, time_from: str | None, time_to: str | None) -> bool:
    """회차 시작 시각이 시간대 조건 안인지. CGV 심야 회차는 '2510'처럼 24 이상으로 오므로 그대로 비교한다."""
    t = int(start_hhmm)
    if time_from and t < int(time_from):
        return False
    if time_to and t > int(time_to):
        return False
    return True


__all__ = [
    "DateCondition", "DateCondError", "expand", "is_expired", "contains", "describe",
    "parse_hhmm", "time_ok", "ymd",
]
