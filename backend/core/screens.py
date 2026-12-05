"""상영관 종류 분류.

기존 크롤러처럼 응답 전체 문자열에서 키워드를 찾지 않는다. 회차 1건의 구조화된 필드만 본다.
우선순위:
  1) (sascnsGradCd, movkndDsplNm) 쌍 → 관리자가 확인한 매핑(screen_grades.confirmed=1)
  2) movkndDsplNm(상영 포맷 표시명) 값이 특별관 포맷을 가리키면 그것
  3) sascnsGradNm(상영관 등급명) 값이 특별관을 가리키면 그것
  4) 둘 다 일반 포맷이면 일반(STANDARD), 판단이 안 되면 OTHER

실제 응답으로 확인한 값 (2026-12-05):
  - sascnsGradCd=05, sascnsGradNm="TEMPUR CINEMA", movkndDsplNm="2D"        (씨네드쉐프 용산)
  - sascnsGradCd=08, sascnsGradNm="프리미엄관",     movkndDsplNm="SCREENX 2D" (영등포타임스퀘어 6관[SCREENX])
등급 08 "프리미엄관"은 여러 특별관을 묶는 포괄 등급으로 보이므로, 등급 코드만으로 종류를 정하지 않는다.
IMAX·4DX 회차의 실제 값은 아직 확인하지 못했다. 처음 보는 (등급, 포맷) 조합이 나오면 관리자에게 알린다.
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
    confirmed_map: dict[tuple[str, str], str] | None = None,
) -> tuple[str, bool]:
    """(상영관 종류, 관리자 확정 매핑 여부)를 돌려준다."""
    if confirmed_map and grade_cd:
        hit = confirmed_map.get((grade_cd, movknd or ""))
        if hit:
            return hit, True

    by_kind = _by_name(movknd)
    if by_kind and by_kind != "STANDARD":
        return by_kind, False
    by_grade = _by_name(grade_nm)
    if by_grade and by_grade != "STANDARD":
        return by_grade, False
    if by_grade == "STANDARD" or (not grade_nm and by_kind == "STANDARD"):
        return "STANDARD", False
    return OTHER, False


def label(screen_type: str) -> str:
    return SCREEN_TYPES.get(screen_type, screen_type)
