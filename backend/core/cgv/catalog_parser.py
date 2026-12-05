"""카탈로그 목록 응답 파싱 (searchRegnList, searchAtktTopPostrList).

응답 구조 (2026-12-05 실제 응답, tests/fixtures/cgv/ 참고)
  searchRegnList        data: [{regnGrpCd, regnGrpNm, siteList: [{siteNo, siteNm, bzplcOperStusNm, ...}]}]  지역 9, 극장 171
  searchAtktTopPostrList data: [{movNo, movNm, atktRate, ...}]  전체 99편 / 특별관 필터(div, attrCd)별 목록
  searchSiteScnscYmdListByMov data: [{scnYmd, hldyYn}]  (영화, 극장)의 예매 가능 날짜

목록이 비정상적으로 작으면(일시 장애 등) 동기화를 실패로 보고 기존 카탈로그를 그대로 쓴다.
"""
from __future__ import annotations

from dataclasses import dataclass

from .parser import ParseError

MIN_THEATERS = 50  # 전국 극장 목록이 이보다 적으면 비정상 응답으로 본다
MIN_MOVIES = 5


@dataclass(frozen=True)
class Region:
    code: str
    name: str
    order: int


@dataclass(frozen=True)
class TheaterItem:
    code: str
    name: str
    region_cd: str
    status: str | None


@dataclass(frozen=True)
class MovieItem:
    movie_no: str
    name: str
    booking_rate: float | None
    order: int


def _data(payload) -> list:
    if not isinstance(payload, dict) or payload.get("statusCode") != 0:
        raise ParseError(f"statusCode={payload.get('statusCode') if isinstance(payload, dict) else None}")
    data = payload.get("data")
    if not isinstance(data, list):
        raise ParseError("data가 배열이 아닙니다")
    return data


def parse_regions(payload) -> tuple[list[Region], list[TheaterItem]]:
    regions, theaters, seen = [], [], set()
    for i, r in enumerate(_data(payload)):
        cd, nm = str(r.get("regnGrpCd") or ""), str(r.get("regnGrpNm") or "")
        if not cd or not nm:
            continue
        regions.append(Region(cd, nm, i))
        for s in r.get("siteList") or []:
            code, name = str(s.get("siteNo") or ""), str(s.get("siteNm") or "")
            if not code.isalnum() or not name or code in seen:
                continue
            seen.add(code)
            theaters.append(TheaterItem(code, name, cd, s.get("bzplcOperStusNm")))
    if not regions or len(theaters) < MIN_THEATERS:
        raise ParseError(f"극장 목록이 비정상적으로 작음 (지역 {len(regions)}, 극장 {len(theaters)})")
    return regions, theaters


def parse_movies(payload, *, require_min: bool) -> list[MovieItem]:
    out, seen = [], set()
    for i, m in enumerate(_data(payload)):
        no, nm = str(m.get("movNo") or ""), str(m.get("movNm") or "")
        if not no.isdigit() or not nm or no in seen:
            continue
        seen.add(no)
        try:
            rate = float(m["atktRate"]) if m.get("atktRate") not in (None, "") else None
        except (TypeError, ValueError):
            rate = None
        out.append(MovieItem(no, nm, rate, i))
    if require_min and len(out) < MIN_MOVIES:
        raise ParseError(f"영화 목록이 비정상적으로 작음 ({len(out)}편)")
    return out


def parse_dates(payload) -> list[str]:
    """searchSiteScnscYmdListByMov: data: [{scnYmd: "20261216", hldyYn: "N"}, ...] → 날짜 목록(정렬)."""
    out = set()
    for d in _data(payload):
        ymd_ = str((d or {}).get("scnYmd") or "")
        if len(ymd_) == 8 and ymd_.isdigit():
            out.add(ymd_)
    return sorted(out)
