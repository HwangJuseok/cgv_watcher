"""searchSchByMov 응답 파싱.

판정에 쓰는 필드(0단계에서 확인): sascnsGradCd/Nm, movkndDsplNm, scnsNo/scnsNm, scnSseq,
scnsrtTm, scnendTm, salEndTm, frSeatCnt, stcnt, siteNo/siteNm, movNo/movNm, scnYmd.
"""
from __future__ import annotations

from dataclasses import dataclass, field


class ParseError(ValueError):
    pass


@dataclass(frozen=True)
class Showtime:
    movie_no: str
    movie_name: str
    site_no: str  # 응답이 돌려준 극장 코드 (요청 코드와 다를 수 있음)
    site_name: str
    scn_date: str
    screen_no: str
    screen_name: str
    seq: str
    start_tm: str
    end_tm: str | None
    sale_end_tm: str | None
    free_seats: int
    total_seats: int | None
    grade_cd: str | None
    grade_nm: str | None
    movknd: str | None
    tc_grade_cd: str | None = None  # tcscnsGradCd: 상영관 기술 등급 (01 일반, 02 4DX, 03 아이맥스 …)
    tc_grade_nm: str | None = None
    movknd_cd: str | None = None  # 기록용. 판정에는 쓰지 않음(screens.py 참고)

    @property
    def key(self) -> tuple[str, str]:
        return (self.screen_no, self.seq)


@dataclass
class ParsedSchedule:
    showtimes: list[Showtime] = field(default_factory=list)
    site_nos: dict[str, str] = field(default_factory=dict)  # 응답 siteNo → siteNm
    movie_names: dict[str, str] = field(default_factory=dict)
    dropped: int = 0  # 요청과 다른 영화/날짜이거나 필수 필드가 빠져 버린 항목 수


_REQUIRED = ("movNo", "siteNo", "scnYmd", "scnsNo", "scnSseq", "scnsrtTm", "frSeatCnt")


def _int(v) -> int | None:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def parse_search_sch_by_mov(payload: dict, *, movie_no: str, scn_date: str) -> ParsedSchedule:
    if not isinstance(payload, dict):
        raise ParseError("응답이 JSON 객체가 아닙니다")
    if payload.get("statusCode") != 0:
        raise ParseError(f"statusCode={payload.get('statusCode')} {payload.get('statusMessage')!r}")
    data = payload.get("data")
    if data is None:
        data = []
    if not isinstance(data, list):
        raise ParseError("data가 배열이 아닙니다")

    out = ParsedSchedule()
    for item in data:
        if not isinstance(item, dict) or any(item.get(k) in (None, "") for k in _REQUIRED):
            out.dropped += 1
            continue
        if str(item["movNo"]) != movie_no or str(item["scnYmd"]) != scn_date:
            out.dropped += 1
            continue
        free = _int(item.get("frSeatCnt"))
        if free is None:
            out.dropped += 1
            continue
        st = Showtime(
            movie_no=str(item["movNo"]),
            movie_name=str(item.get("movNm") or item.get("expoProdNm") or ""),
            site_no=str(item["siteNo"]),
            site_name=str(item.get("siteNm") or ""),
            scn_date=str(item["scnYmd"]),
            screen_no=str(item["scnsNo"]),
            screen_name=str(item.get("expoScnsNm") or item.get("scnsNm") or ""),
            seq=str(item["scnSseq"]),
            start_tm=str(item["scnsrtTm"]),
            end_tm=item.get("scnendTm"),
            sale_end_tm=item.get("salEndTm"),
            free_seats=free,
            total_seats=_int(item.get("stcnt")),
            grade_cd=item.get("sascnsGradCd"),
            grade_nm=item.get("sascnsGradNm"),
            movknd=item.get("movkndDsplNm"),
            tc_grade_cd=item.get("tcscnsGradCd"),
            tc_grade_nm=item.get("tcscnsGradNm"),
            movknd_cd=item.get("movkndCd"),
        )
        out.showtimes.append(st)
        out.site_nos[st.site_no] = st.site_name
        if st.movie_name:
            out.movie_names[st.movie_no] = st.movie_name
    return out
