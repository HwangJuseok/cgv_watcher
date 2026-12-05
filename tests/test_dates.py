"""날짜 조건 자동 계산."""
from datetime import date

import pytest

from backend.core.dates import DateCondError, DateCondition, describe, expand, is_expired, parse_hhmm, time_ok

TODAY = date(2026, 12, 5)  # 토요일


def D(**kw):
    return DateCondition.from_dict(kw)


def test_all_starts_today_and_respects_horizon():
    days = expand(D(kind="all"), TODAY, 7)
    assert days[0] == TODAY and days[-1] == date(2026, 12, 11) and len(days) == 7


def test_weekends_only():
    days = expand(D(kind="weekends"), TODAY, 14)
    assert all(d.weekday() >= 5 for d in days)
    assert days[:3] == [date(2026, 12, 5), date(2026, 12, 6), date(2026, 12, 12)]


def test_weekdays():
    days = expand(D(kind="weekdays", weekdays=[2]), TODAY, 14)  # 수요일
    assert days == [date(2026, 12, 9), date(2026, 12, 16)]


def test_dates_drop_past():
    c = D(kind="dates", dates=["20261201", "20261205", "20261224"])
    assert expand(c, TODAY, 21) == [date(2026, 12, 5), date(2026, 12, 24)]
    assert not is_expired(c, TODAY)
    assert is_expired(c, date(2026, 12, 25))


def test_range_clipped_to_today_and_expiry():
    c = D(kind="range", start="20261201", end="20261207")
    assert expand(c, TODAY, 21) == [date(2026, 12, d) for d in (5, 6, 7)]
    assert not is_expired(c, date(2026, 12, 7))
    assert is_expired(c, date(2026, 12, 8))
    assert expand(c, date(2026, 12, 8), 21) == []


def test_range_beyond_horizon_is_kept():
    # 닫힌 조건(range/dates)은 사용자가 직접 고른 날짜이므로 horizon과 무관하게 감시
    c = D(kind="range", start="20270101", end="20270102")
    assert expand(c, TODAY, 7) == [date(2027, 1, 1), date(2027, 1, 2)]


def test_open_conditions_never_expire_by_date():
    for c in (D(kind="all"), D(kind="weekends"), D(kind="weekdays", weekdays=[0])):
        assert not is_expired(c, date(2030, 1, 1))


@pytest.mark.parametrize("bad", [
    {"kind": "range", "start": "20261210", "end": "20261201"},
    {"kind": "dates", "dates": []},
    {"kind": "weekdays", "weekdays": [7]},
    {"kind": "dates", "dates": ["2026-12-01"]},
    {"kind": "nope"},
])
def test_invalid(bad):
    with pytest.raises(DateCondError):
        DateCondition.from_dict(bad)


def test_time_filter():
    assert parse_hhmm("18:00") == "1800" and parse_hhmm("") is None
    assert time_ok("1900", "1800", None) and not time_ok("1620", "1800", None)
    assert time_ok("2510", "1800", None)  # 심야(다음날 01:10)도 18시 이후로 취급
    assert not time_ok("2300", None, "2200")
    with pytest.raises(DateCondError):
        parse_hhmm("3000")


def test_describe():
    assert describe(D(kind="weekdays", weekdays=[5, 6])) == "매주 토·일"
    assert describe(D(kind="range", start="20261205", end="20261207")) == "12/5(토) ~ 12/7(월)"
