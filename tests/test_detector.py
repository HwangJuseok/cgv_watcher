"""스냅샷 비교: 없음/닫힘→열림 전환, 새 회차, 같은 응답 반복 시 이벤트 없음."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from backend.core.cgv.parser import parse_search_sch_by_mov
from backend.core.detector import SnapshotRow, diff

from .conftest import load_fixture, ODYSSEY

TZ = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)  # 12/05 21:00 KST


def showtimes(payload=None):
    p = parse_search_sch_by_mov(payload or load_fixture(ODYSSEY), movie_no="30001323", scn_date="20261206")
    return [(s, "IMAX") for s in p.showtimes]


def as_prev(diff_result):
    return [SnapshotRow(st.screen_no, st.seq, typ, st.start_tm, st.free_seats, True, op, st.screen_name, st.sale_end_tm)
            for st, typ, op in diff_result.current]


def test_first_poll_open_is_initial_opened():
    r = diff([], showtimes(), NOW, TZ)
    assert [(e.kind, e.screen_type, e.initial, len(e.showtimes)) for e in r.events] == [("opened", "IMAX", True, 3)]


def test_same_response_twice_no_events():
    first = diff([], showtimes(), NOW, TZ)
    second = diff(as_prev(first), showtimes(), NOW, TZ)
    assert second.events == [] and second.changed is False


def test_absent_to_open_transition():
    # 직전 조회에서 회차가 없었다가(빈 응답을 본 적 있음 = 스냅샷에 지난 회차만 present=0으로 남은 상태) 열림
    prev = [SnapshotRow("099", "9", "IMAX", "1000", 0, False, False)]
    r = diff(prev, showtimes(), NOW, TZ)
    assert [(e.kind, e.initial) for e in r.events] == [("opened", False)]


def test_soldout_to_open_is_opened_with_new_rows_attached():
    payload = load_fixture(ODYSSEY)
    for it in payload["data"]:
        it["frSeatCnt"] = "0"
    closed = diff([], showtimes(payload), NOW, TZ)
    assert closed.events == []  # 매진 회차만 있으면 열림 아님
    r = diff(as_prev(closed), showtimes(), NOW, TZ)
    assert [e.kind for e in r.events] == ["opened"]
    assert r.events[0].new_showtimes == []  # 이미 본 회차들이라 '새 회차'는 없음


def test_new_showtime_added():
    base = diff([], showtimes(), NOW, TZ)
    payload = load_fixture(ODYSSEY)
    extra = dict(payload["data"][0], scnSseq="5", scnsrtTm="2200", scnendTm="2457", salEndTm="2210", frSeatCnt="40")
    payload["data"].append(extra)
    r = diff(as_prev(base), showtimes(payload), NOW, TZ)
    assert [(e.kind, [s["start_tm"] for s in e.showtimes]) for e in r.events] == [("new_showtime", ["2200"])]


def test_new_showtime_soldout_not_reported():
    base = diff([], showtimes(), NOW, TZ)
    payload = load_fixture(ODYSSEY)
    payload["data"].append(dict(payload["data"][0], scnSseq="5", scnsrtTm="2200", salEndTm="2210", frSeatCnt="0"))
    r = diff(as_prev(base), showtimes(payload), NOW, TZ)
    assert r.events == [] and r.changed is True


def test_sale_ended_showtime_is_closed():
    late = datetime(2026, 12, 6, 7, 40, tzinfo=timezone.utc)  # 12/06 16:40 KST: 09:20·16:20 회차 판매 종료(16:30 마감)
    r = diff([], showtimes(), late, TZ)
    assert [s["start_tm"] for s in r.events[0].showtimes] == ["1900"]


def test_disappeared_rows_tracked():
    base = diff([], showtimes(), NOW, TZ)
    payload = load_fixture(ODYSSEY)
    payload["data"] = payload["data"][:1]
    r = diff(as_prev(base), showtimes(payload), NOW, TZ)
    assert len(r.disappeared) == 2 and r.changed and r.events == []


def test_empty_then_open_is_not_initial():
    # 빈 응답만 받던 조합(스냅샷 없음)이 열리면 '첫 조회'가 아니라 진짜 오픈
    r = diff([], showtimes(), NOW, TZ, first_poll=False)
    assert [(e.kind, e.initial) for e in r.events] == [("opened", False)]
