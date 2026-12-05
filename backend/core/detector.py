"""스냅샷 비교 → 이벤트 초안.

단위: (영화, 극장, 날짜) 한 번의 조회 결과를 직전 스냅샷과 비교한다.
회차 키 = (상영관 번호 scnsNo, 회차 scnSseq).

회차 상태
  열림  : 응답에 있고, 잔여석(frSeatCnt) > 0, 판매 종료 시각(salEndTm) 전
  닫힘  : 응답에 있지만 매진이거나 판매 종료
  없음  : 응답에 없음

이벤트 (상영관 종류별)
  opened       : 그 종류에 "열린 회차가 하나도 없던 상태(없음/닫힘)" → "열린 회차 있음"
                 처음 조회한 조합이면 initial=True (감시 시작 시점에 이미 열려 있던 경우)
  new_showtime : 이미 열려 있던 종류에 처음 보는 회차가 열림 상태로 추가됨

같은 응답을 다시 비교하면 이벤트가 생기지 않는다. 최종 중복 방지는 events.dedup_key(UNIQUE)가 맡는다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .cgv.parser import Showtime
from .timeutil import showtime_dt


@dataclass
class SnapshotRow:
    screen_no: str
    seq: str
    screen_type: str
    start_tm: str
    free_seats: int
    present: bool
    is_open: bool
    screen_name: str | None = None
    sale_end_tm: str | None = None

    @property
    def key(self) -> tuple[str, str]:
        return (self.screen_no, self.seq)


@dataclass
class EventDraft:
    kind: str  # opened / new_showtime
    screen_type: str
    showtimes: list[dict]
    initial: bool = False
    # 같은 종류의 '이미 본 적 있는' 신규 회차(opened가 dedup에 걸리면 new_showtime으로 대체할 때 쓴다)
    new_showtimes: list[dict] = field(default_factory=list)


@dataclass
class DiffResult:
    current: list[tuple[Showtime, str, bool]]  # (회차, 상영관 종류, 열림 여부)
    disappeared: list[tuple[str, str]]
    events: list[EventDraft]
    changed: bool


def is_open(st: Showtime, now: datetime, tz) -> bool:
    if st.free_seats <= 0:
        return False
    end = st.sale_end_tm or st.start_tm
    try:
        if now >= showtime_dt(st.scn_date, end, tz):
            return False
    except (ValueError, TypeError):
        pass
    return True


def showtime_dict(st: Showtime, screen_type: str) -> dict:
    return {
        "screen_no": st.screen_no,
        "seq": st.seq,
        "screen_name": st.screen_name,
        "start_tm": st.start_tm,
        "end_tm": st.end_tm,
        "free_seats": st.free_seats,
        "total_seats": st.total_seats,
        "screen_type": screen_type,
    }


def diff(
    prev: list[SnapshotRow],
    current: list[tuple[Showtime, str]],
    now: datetime,
    tz,
    first_poll: bool | None = None,
) -> DiffResult:
    """first_poll: 이 조합을 정상 조회한 적이 한 번도 없는지. 빈 응답만 받던 조합은 스냅샷이 비어 있어도
    첫 조회가 아니므로 호출 측(엔진)이 조회 기록으로 알려 준다. None이면 스냅샷이 비었는지로 추정."""
    if first_poll is None:
        first_poll = len(prev) == 0
    prev_by_key = {r.key: r for r in prev}
    prev_open_types = {r.screen_type for r in prev if r.present and r.is_open}

    cur: list[tuple[Showtime, str, bool]] = [(st, typ, is_open(st, now, tz)) for st, typ in current]
    cur_keys = {st.key for st, _, _ in cur}

    changed = False
    for st, typ, op in cur:
        p = prev_by_key.get(st.key)
        if p is None or not p.present or p.is_open != op or p.free_seats != st.free_seats or p.screen_type != typ:
            changed = True
    disappeared = [k for k, r in prev_by_key.items() if r.present and k not in cur_keys]
    if disappeared:
        changed = True

    events: list[EventDraft] = []
    types = sorted({typ for _, typ, _ in cur})
    for typ in types:
        open_rows = [(st, typ) for st, t, op in cur if t == typ and op]
        if not open_rows:
            continue
        new_rows = [(st, t) for st, t in open_rows if st.key not in prev_by_key]
        open_dicts = [showtime_dict(st, t) for st, t in sorted(open_rows, key=lambda x: x[0].start_tm)]
        new_dicts = [showtime_dict(st, t) for st, t in sorted(new_rows, key=lambda x: x[0].start_tm)]
        if typ not in prev_open_types:
            events.append(EventDraft("opened", typ, open_dicts, initial=first_poll, new_showtimes=new_dicts))
        elif new_rows:
            events.append(EventDraft("new_showtime", typ, new_dicts))
    return DiffResult(current=cur, disappeared=disappeared, events=events, changed=changed)
