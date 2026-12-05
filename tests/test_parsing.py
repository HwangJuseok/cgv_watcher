"""fixture 기반 파싱·응답 분류·상영관 분류."""
import pytest

from backend.core.cgv.client import Outcome, build_url, classify_response
from backend.core.cgv.parser import ParseError, parse_search_sch_by_mov
from backend.core.screens import classify

from .conftest import EMPTY, ODYSSEY, load_fixture, odyssey_payload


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
    assert {classify(s.grade_cd, s.grade_nm, s.movknd)[0] for s in p.showtimes} == {"TEMPUR"}


def test_classification_uses_fields_not_whole_text():
    # 예전 크롤러는 응답 전체에서 "2D"를 찾아 거의 항상 참이었다. 이제는 회차 필드만 본다.
    assert classify("05", "TEMPUR CINEMA", "2D")[0] == "TEMPUR"
    assert classify("01", "일반", "2D")[0] == "STANDARD"
    assert classify(None, "IMAX LASER", "IMAX 2D")[0] == "IMAX"
    assert classify("01", "일반", "4DX 2D")[0] == "4DX"
    assert classify("99", "SCREENX", "2D")[0] == "SCREENX"
    assert classify("77", "무언가 새 등급", "2D")[0] == "OTHER"
    # 관리자가 확정한 (등급 코드, 포맷) 매핑이 이름보다 우선. 같은 등급이라도 포맷이 다르면 적용되지 않음
    assert classify("77", "무언가 새 등급", "2D", {("77", "2D"): "IMAX"}) == ("IMAX", True)
    assert classify("77", "무언가 새 등급", "3D", {("77", "2D"): "IMAX"}) == ("OTHER", False)


def test_classification_real_screenx_premium_grade():
    """2026-12-05 시험 운영 실제 응답(영등포타임스퀘어 6관[SCREENX]): 등급 08은 포괄 등급 '프리미엄관',
    종류는 movkndDsplNm에만 드러난다."""
    assert classify("08", "프리미엄관", "SCREENX 2D") == ("SCREENX", False)
    # 같은 '프리미엄관'이라도 포맷이 다르면 다른 종류로 (등급 코드로 묶어 버리지 않음)
    assert classify("08", "프리미엄관", "IMAX 2D")[0] == "IMAX"
    assert classify("08", "프리미엄관", "4DX 2D")[0] == "4DX"
    assert classify("08", "프리미엄관", "2D")[0] == "OTHER"  # 알 수 없는 프리미엄관 → 일반으로 단정하지 않음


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
    p = parse_search_sch_by_mov(odyssey_payload(sascnsGradCd="03", sascnsGradNm="IMAX"), movie_no="30001323", scn_date="20261206")
    assert {classify(s.grade_cd, s.grade_nm, s.movknd)[0] for s in p.showtimes} == {"IMAX"}
