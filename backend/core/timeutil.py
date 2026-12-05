"""시간 유틸.

DB에는 UTC ISO8601 문자열(고정 폭, 마이크로초 포함)로 저장해 문자열 비교로 정렬·비교가 되게 한다.
날짜 계산(오늘, 요일, 회차 시각)은 항상 한국 시간(설정의 tz) 기준.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("naive datetime은 저장하지 않는다")
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def from_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def ymd(d: date) -> str:
    return d.strftime("%Y%m%d")


def parse_ymd(s: str) -> date:
    return datetime.strptime(s, "%Y%m%d").date()


def local_today(now: datetime, tz) -> date:
    return now.astimezone(tz).date()


def showtime_dt(scn_ymd: str, hhmm: str, tz) -> datetime:
    """CGV 회차 시각(HHMM, 24시 이후 심야는 '2510'처럼 올 수 있음)을 tz-aware datetime으로."""
    h, m = int(hhmm[:2]), int(hhmm[2:4])
    base = datetime.combine(parse_ymd(scn_ymd), datetime.min.time(), tzinfo=tz)
    return base + timedelta(hours=h, minutes=m)


WEEKDAY_KO = ["월", "화", "수", "목", "금", "토", "일"]


def fmt_date_ko(d: date) -> str:
    return f"{d.month}/{d.day}({WEEKDAY_KO[d.weekday()]})"


def fmt_hhmm(hhmm: str) -> str:
    return f"{hhmm[:2]}:{hhmm[2:4]}"
