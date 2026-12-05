"""상영관 종류 분류.

기존 크롤러처럼 응답 전체 문자열에서 키워드를 찾지 않는다. 회차 1건의 구조화된 필드만 본다.

근거 (2026-12-05 확인)
  A. 실제 searchSchByMov 응답
     - 용산아이파크몰(0013) 듄-파트 3 12/16:
         IMAX관  : tcscnsGradCd=03(아이맥스), sascnsGradCd=01(일반), movkndCd=48, movkndDsplNm="IMAX LASER 2D"
         4DX관   : tcscnsGradCd=02(4DX),     sascnsGradCd=01(일반), movkndCd=08, movkndDsplNm="4DX 2D"
         12관    : tcscnsGradCd=01(일반),    sascnsGradCd=01(일반), movkndCd=02, movkndDsplNm="2D"
     - 영등포타임스퀘어(0059) 스파이더맨 12/11, 6관[SCREENX]:
         sascnsGradCd=08(프리미엄관), movkndDsplNm="SCREENX 2D" (tcscnsGradCd는 저장하지 않아 미확인)
     - 씨네드쉐프 용산(P013) 오디세이 12/06: sascnsGradCd=05(TEMPUR CINEMA), tcscnsGradCd=01, movkndDsplNm="2D"
  B. CGV 예매 페이지(/cnm/movieBook) 프론트 코드의 특별관 버튼 정의
     - TCSCNS_GRAD_CD: 04=SCREENX
     - SASCNS_GRAD_CD: 03=GOLD CLASS, 05=TEMPUR CINEMA, 06=CINE de CHEF, 07=CINE & FORET, 08=PREMIUM, 09=PRIVATE CINEMA, 24=SUITE CINEMA
     - CUST_EXPO_MOVTYP_CD(영화 목록 필터용): 03=4DX, 04=IMAX, 06=DOLBY ATMOS, 08=SCREENX, 10=SCREENX LED

주의: movkndCd 숫자 코드는 CUST_EXPO_MOVTYP_CD와 체계가 다르다(실제 응답에서 movkndCd=08이 "4DX 2D").
그래서 movkndCd 숫자로는 판정하지 않고 표시명 movkndDsplNm만 쓴다.

판정 순서
  1) tcscnsGradCd(상영관 기술 등급) 코드표      — 02 4DX / 03 IMAX / 04 SCREENX
  2) movkndDsplNm(상영 포맷 표시명) 이름 규칙    — "IMAX…", "SCREENX…", "4DX…", "DOLBY…"
  3) sascnsGradCd(판매 등급) 코드표              — 05 TEMPUR, 03 GOLD CLASS 등 프리미엄관
  4) 셋 다 일반(01, 2D/3D)이면 STANDARD, 판단이 안 되면 OTHER(관리자에게 알림)
기술 포맷(IMAX·4DX·SCREENX)이 판매 등급보다 우선한다. 예: 등급 08 "프리미엄관"인 SCREENX관 → SCREENX.
"""
from __future__ import annotations

import re

# 사용자가 고를 수 있는 상영관 종류 (코드 → 표시명)
SCREEN_TYPES: dict[str, str] = {
    "IMAX": "IMAX",
    "SCREENX": "ScreenX",
    "4DX": "4DX",
    "DOLBY": "Dolby Atmos",
    "TEMPUR": "TEMPUR CINEMA",
    "GOLD_CLASS": "GOLD CLASS",
    "CINE_DE_CHEF": "CINE de CHEF",
    "SUITE": "SUITE CINEMA",
    "PRIVATE": "PRIVATE CINEMA",
    "CINE_FORET": "CINE & FORET",
    "PREMIUM": "PREMIUM(프리미엄관)",
    "STANDARD": "일반",
}
OTHER = "OTHER"
SPECIAL_TYPES = frozenset(SCREEN_TYPES) - {"STANDARD"}

# 종류별 검증 상태. verified=True는 실제 회차 응답에서 그 종류로 판정되는 행을 확인했다는 뜻.
VERIFICATION: dict[str, tuple[bool, str]] = {
    "IMAX": (True, "실제 응답: 0013 IMAX관 tcscnsGradCd=03, movkndDsplNm='IMAX LASER 2D'"),
    "4DX": (True, "실제 응답: 0013 4DX관 tcscnsGradCd=02, movkndDsplNm='4DX 2D'"),
    "SCREENX": (True, "실제 응답: 0059 6관[SCREENX] movkndDsplNm='SCREENX 2D' (tcscnsGradCd=04는 프론트 정의만 확인)"),
    "TEMPUR": (True, "실제 응답: P013 sascnsGradCd=05 'TEMPUR CINEMA'"),
    "DOLBY": (False, "미검증: 영화 필터 코드(06)만 확인, 회차 응답의 표시 형식은 미확인"),
    "GOLD_CLASS": (False, "미검증: 프론트 정의 sascnsGradCd=03"),
    "CINE_DE_CHEF": (False, "미검증: 프론트 정의 sascnsGradCd=06"),
    "SUITE": (False, "미검증: 프론트 정의 sascnsGradCd=24"),
    "PRIVATE": (False, "미검증: 프론트 정의 sascnsGradCd=09"),
    "CINE_FORET": (False, "미검증: 프론트 정의 sascnsGradCd=07"),
    "PREMIUM": (False, "미검증: 프론트 정의 sascnsGradCd=08 (실제로는 SCREENX관 등급으로 관측됨)"),
    "STANDARD": (True, "실제 응답: tcscnsGradCd=01, sascnsGradCd=01, movkndDsplNm='2D'"),
}

# 1) 상영관 기술 등급
TC_GRADE_MAP = {"02": "4DX", "03": "IMAX", "04": "SCREENX"}
# 3) 판매 등급(프리미엄관)
SASCNS_GRADE_MAP = {
    "03": "GOLD_CLASS", "05": "TEMPUR", "06": "CINE_DE_CHEF", "07": "CINE_FORET",
    "08": "PREMIUM", "09": "PRIVATE", "24": "SUITE",
}
# 2) 상영 포맷 표시명 규칙: (방식, 정규화된 패턴, 종류). 위에서부터 먼저 맞는 것.
#    "4DX SCREEN"(4DX와 ScreenX 결합관)은 이름이 4DX로 시작하므로 4DX로 본다(미검증).
_FORMAT_RULES: list[tuple[str, str, str]] = [
    ("prefix", "IMAX", "IMAX"),
    ("prefix", "SCREENX", "SCREENX"),
    ("prefix", "ULTRA4DX", "4DX"),
    ("prefix", "4DX", "4DX"),
    ("prefix", "DOLBY", "DOLBY"),
]
_PLAIN_FORMATS = {"", "2D", "3D", "2D(4K)", "필름", "일반", "2D자막", "2D더빙", "3D자막", "3D더빙"}


def _norm(s: str | None) -> str:
    return re.sub(r"[\s\-_·./]", "", (s or "")).upper()


def format_type(movknd: str | None) -> str | None:
    n = _norm(movknd)
    for how, pat, typ in _FORMAT_RULES:
        if how == "prefix" and n.startswith(pat):
            return typ
    return None


def classify(tc_grade_cd: str | None, grade_cd: str | None, movknd: str | None) -> str:
    """회차 1건의 상영관 종류."""
    if tc_grade_cd in TC_GRADE_MAP:
        return TC_GRADE_MAP[tc_grade_cd]
    fmt = format_type(movknd)
    if fmt:
        return fmt
    if grade_cd in SASCNS_GRADE_MAP:
        return SASCNS_GRADE_MAP[grade_cd]
    plain_tc = tc_grade_cd in (None, "", "01")
    plain_grade = grade_cd in (None, "", "01")
    if plain_tc and plain_grade and _norm(movknd) in {_norm(x) for x in _PLAIN_FORMATS}:
        return "STANDARD"
    return OTHER


def label(screen_type: str) -> str:
    return SCREEN_TYPES.get(screen_type, screen_type)


# CGV 영화 목록의 특별관 필터(CUST_EXPO_MOVTYP_CD) → 상영관 종류. 카탈로그 동기화에서 사용.
MOVIE_FILTERS: list[tuple[str, str, str]] = [
    ("CUST_EXPO_MOVTYP_CD", "04", "IMAX"),
    ("CUST_EXPO_MOVTYP_CD", "08", "SCREENX"),
    ("CUST_EXPO_MOVTYP_CD", "03", "4DX"),
    ("CUST_EXPO_MOVTYP_CD", "06", "DOLBY"),
]
