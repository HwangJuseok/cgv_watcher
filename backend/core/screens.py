"""상영관 종류 분류.

기존 크롤러처럼 응답 전체 문자열에서 키워드를 찾지 않는다. 회차 1건의 구조화된 필드만 본다.
우선순위:
  1) sascnsGradCd(상영관 등급 코드) → 관리자가 확인한 매핑(screen_grades.confirmed=1)
  2) sascnsGradNm(상영관 등급명) 필드 값의 정규화 비교
  3) 등급명이 일반/미상이면 movkndDsplNm(상영 포맷 표시명) 필드 값

확인된 사실(2026-12-05 fixture): sascnsGradCd=05 / sascnsGradNm="TEMPUR CINEMA" / movkndDsplNm="2D".
IMAX·ScreenX·4DX 회차의 실제 필드 값은 아직 응답 샘플로 확인하지 못했다. 그래서 2)·3)의 이름 규칙은
"자동 분류(미확인)"로 취급하고, 처음 보는 등급 코드가 나오면 관리자에게 알려 확인받는다.
"""
from __future__ import annotations

import re

# 사용자가 고를 수 있는 상영관 종류 (코드 → 표시명)
SCREEN_TYPES: dict[str, str] = {
    "IMAX": "IMAX",
    "SCREENX": "ScreenX",
    "4DX": "4DX",
    "SPHEREX": "SPHEREX",
    "DOLBY": "Dolby Cinema",
    "TEMPUR": "TEMPUR CINEMA",
    "GOLD_CLASS": "GOLD CLASS",
    "STANDARD": "일반",
}
OTHER = "OTHER"
SPECIAL_TYPES = frozenset(SCREEN_TYPES) - {"STANDARD"}


def _norm(s: str | None) -> str:
    return re.sub(r"[\s\-_·./]", "", (s or "")).upper()


# (정규화된 값의 접두/포함 규칙, 종류). 위에서부터 먼저 맞는 것을 쓴다.
_NAME_RULES: list[tuple[str, str, str]] = [
    ("prefix", "IMAX", "IMAX"),
    ("contains", "SCREENX", "SCREENX"),
    ("contains", "스크린X", "SCREENX"),
    ("contains", "4DX", "4DX"),
    ("contains", "SPHEREX", "SPHEREX"),
    ("contains", "DOLBY", "DOLBY"),
    ("contains", "TEMPUR", "TEMPUR"),
    ("contains", "GOLDCLASS", "GOLD_CLASS"),
]
_STANDARD_NAMES = {"", "일반", "STANDARD", "NORMAL", "2D", "3D", "일반2D", "일반3D"}


def _by_name(value: str | None) -> str | None:
    n = _norm(value)
    for how, pat, typ in _NAME_RULES:
        p = _norm(pat)
        if (how == "prefix" and n.startswith(p)) or (how == "contains" and p in n):
            return typ
    if n in {_norm(x) for x in _STANDARD_NAMES}:
        return "STANDARD"
    return None


def classify(
    grade_cd: str | None,
    grade_nm: str | None,
    movknd: str | None,
    confirmed_map: dict[str, str] | None = None,
) -> tuple[str, bool]:
    """(상영관 종류, 확인된 매핑 여부)를 돌려준다."""
    if confirmed_map and grade_cd and grade_cd in confirmed_map:
        return confirmed_map[grade_cd], True

    by_grade = _by_name(grade_nm)
    if by_grade and by_grade != "STANDARD":
        return by_grade, False
    by_kind = _by_name(movknd)
    if by_kind and by_kind != "STANDARD":
        return by_kind, False
    if by_grade == "STANDARD" or (not grade_nm and by_kind == "STANDARD"):
        return "STANDARD", False
    return OTHER, False


def label(screen_type: str) -> str:
    return SCREEN_TYPES.get(screen_type, screen_type)
