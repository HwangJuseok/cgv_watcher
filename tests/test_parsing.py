"""fixture 기반 파싱·응답 분류·상영관 분류."""
import pytest

from backend.core.cgv.client import Outcome, build_url, classify_response
from backend.core.cgv.parser import ParseError, parse_search_sch_by_mov
from backend.core.screens import classify

from .conftest import DUNE_SCH, EMPTY, ODYSSEY, load_fixture, odyssey_payload


def test_parse_odyssey_fixture():
    p = parse_search_sch_by_mov(load_fixture(ODYSSEY), movie_no="30001323", scn_date="20261206")
    assert len(p.showtimes) == 3 and p.dropped == 0
    assert p.site_nos == {"P013": "씨네드쉐프 용산"}  # 0013으로 요청했지만 P013이 돌아옴
    st = sorted(p.showtimes, key=lambda s: s.start_tm)
    assert [(s.screen_no, s.seq, s.start_tm, s.free_seats) for s in st] == [
        ("007", "1", "0920", 10), ("002", "3", "1620", 22), ("007", "4", "1900", 12)]
    assert st[0].grade_cd == "05" and st[0].grade_nm == "TEMPUR CINEMA" and st[0].movknd == "2D"
    assert st[0].screen_name == "템퍼 시네마 B[CINE de CHEF]"
    assert p.movie_names == {"30001323": "오디세이"}


def test_parse_empty_fixture():
    p = parse_search_sch_by_mov(load_fixture(EMPTY), movie_no="30001192", scn_date="20261206")
    assert p.showtimes == [] and p.site_nos == {}


def test_parse_drops_other_movie_or_date():
    payload = load_fixture(ODYSSEY)
    payload["data"][0]["movNo"] = "99999999"
    payload["data"][1]["scnYmd"] = "20261207"
    p = parse_search_sch_by_mov(payload, movie_no="30001323", scn_date="20261206")
    assert len(p.showtimes) == 1 and p.dropped == 2


def test_parse_rejects_error_status():
    with pytest.raises(ParseError):
        parse_search_sch_by_mov({"statusCode": 1, "statusMessage": "x", "data": []}, movie_no="1", scn_date="20261206")


def test_fixture_classified_as_tempur_not_imax():
    p = parse_search_sch_by_mov(load_fixture(ODYSSEY), movie_no="30001323", scn_date="20261206")
    assert {classify(s.tc_grade_cd, s.grade_cd, s.movknd) for s in p.showtimes} == {"TEMPUR"}


def test_real_imax_4dx_rows_from_dune_fixture():
    """실제 응답(용산아이파크몰 0013, 듄-파트 3, 12/16): IMAX관·4DX관·일반관이 섞여 있다."""
    p = parse_search_sch_by_mov(load_fixture(DUNE_SCH), movie_no="30001790", scn_date="20261216")
    by_screen = {s.screen_name: (s.tc_grade_cd, s.grade_cd, s.movknd, classify(s.tc_grade_cd, s.grade_cd, s.movknd))
                 for s in p.showtimes}
    assert by_screen["IMAX관"] == ("03", "01", "IMAX LASER 2D", "IMAX")
    assert by_screen["4DX관"] == ("02", "01", "4DX 2D", "4DX")
    assert by_screen["12관[Business] (Laser)"] == ("01", "01", "2D", "STANDARD")
    assert p.site_nos == {"0013": "CGV 용산아이파크몰"}  # 이 영화는 요청 극장 회차로 온다


# 판정 규칙 표: (tcscnsGradCd, sascnsGradCd, movkndDsplNm) → 종류
CLASSIFY_TABLE = [
    # 실제 응답에서 본 조합
    ("03", "01", "IMAX LASER 2D", "IMAX"),
    ("02", "01", "4DX 2D", "4DX"),
    ("01", "01", "2D", "STANDARD"),
    ("01", "05", "2D", "TEMPUR"),
    (None, "08", "SCREENX 2D", "SCREENX"),  # 0059 6관[SCREENX]: 등급 08 '프리미엄관' + 포맷 SCREENX
    # 포괄 등급 08 '프리미엄관'일 때는 포맷 표시명으로 나눈다 (미검증 조합)
    ("01", "08", "IMAX 2D", "IMAX"),
    ("01", "08", "4DX 2D", "4DX"),
    ("01", "08", "ULTRA 4DX 2D", "4DX"),
    ("01", "08", "SCREENX LED 2D", "SCREENX"),
    ("01", "08", "DOLBY ATMOS 2D", "DOLBY"),
    ("01", "08", "2D", "PREMIUM"),  # 포맷이 일반이면 판매 등급(PREMIUM)
    # 기술 등급 코드가 포맷 이름보다 우선
    ("04", "08", "2D", "SCREENX"),
    ("03", "01", "2D", "IMAX"),
    # 판매 등급(프리미엄관) 코드표 (미검증: 프론트 정의만 확인)
    ("01", "03", "2D", "GOLD_CLASS"),
    ("01", "24", "2D", "SUITE"),
    # 알 수 없는 조합은 일반으로 단정하지 않는다
    ("99", "01", "2D", "OTHER"),
    ("01", "77", "2D", "OTHER"),
    ("01", "01", "무언가 새 포맷", "OTHER"),
]


@pytest.mark.parametrize("tc,grade,movknd,expected", CLASSIFY_TABLE)
def test_classification_table(tc, grade, movknd, expected):
    assert classify(tc, grade, movknd) == expected


def test_classification_ignores_movkndcd_numbers_and_titles():
    # movkndCd 08은 실제 응답에서 '4DX 2D'였고, CGV 영화 필터 코드 08은 SCREENX다 → 숫자 코드는 쓰지 않는다
    assert classify("02", "01", "4DX 2D") == "4DX"
    # 영화 제목 등 다른 필드에 IMAX가 들어 있어도 회차 필드가 일반이면 일반
    assert classify("01", "01", "2D") == "STANDARD"


def test_every_screen_type_has_verification_note():
    from backend.core.screens import SCREEN_TYPES, VERIFICATION
    assert set(VERIFICATION) == set(SCREEN_TYPES)
    assert VERIFICATION["IMAX"][0] and VERIFICATION["4DX"][0] and VERIFICATION["SCREENX"][0]
    assert not VERIFICATION["DOLBY"][0]


def test_classify_response_ok_and_error():
    assert classify_response(200, {}, '{"statusCode":0,"data":[]}')[0] == Outcome.OK
    assert classify_response(200, {}, '{"statusCode":-1,"statusMessage":"x"}')[0] == Outcome.ERROR
    assert classify_response(500, {}, '{"statusCode":0}')[0] == Outcome.ERROR
    assert classify_response(200, {}, "garbage")[0] == Outcome.ERROR


@pytest.mark.parametrize("status,headers,body", [
    (403, {}, "<html>forbidden</html>"),
    (429, {}, ""),
    (503, {}, "<html>Just a moment...</html>"),
    (200, {"cf-mitigated": "challenge"}, "<html></html>"),
    (200, {}, '<html><div class="cf-turnstile"></div></html>'),
    (200, {}, "<html><title>Just a moment...</title><script src='/cdn-cgi/challenge-platform/'></script></html>"),
])
def test_classify_response_blocked(status, headers, body):
    assert classify_response(status, headers, body)[0] == Outcome.BLOCKED


def test_url_identical_to_legacy_crawler():
    assert build_url("30001323", "0013", "20261206") == (
        "https://cgv.co.kr/api/v1/booking/searchSchByMov?coCd=A420&siteNo=0013&scnYmd=20261206&movNo=30001323&rtctlScopCd=08")
    with pytest.raises(ValueError):
        build_url("30001323&x=1", "0013", "20261206")


def test_override_helper_builds_imax_payload():
    p = parse_search_sch_by_mov(odyssey_payload(tcscnsGradCd="03", movkndDsplNm="IMAX LASER 2D", sascnsGradCd="01"),
                                movie_no="30001323", scn_date="20261206")
    assert {classify(s.tc_grade_cd, s.grade_cd, s.movknd) for s in p.showtimes} == {"IMAX"}
