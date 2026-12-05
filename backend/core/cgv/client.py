"""CGV 요청 클라이언트.

CGV 접근 원칙:
- 회차 감시: 기존 크롤러가 쓰던 searchSchByMov를 같은 파라미터·헤더로.
- 카탈로그: 목록 요청(searchRegnList, searchAtktTopPostrList, searchSiteScnscYmdListByMov)만,
  하루 1~2회 저빈도로 (worker/catalog_sync.py).
  CGV 프론트 코드상 Turnstile 처리가 붙은 요청은 searchSchByMov·searchMovScnInfo 둘뿐이고,
  목록 요청에는 붙어 있지 않다(2026-12-05 확인). searchMovScnInfo는 쓰지 않는다.
- Turnstile 풀이, IP 교체, 헤드리스 브라우저 같은 우회는 하지 않는다.
- 403/429/503, Cloudflare 챌린지 응답은 BLOCKED로 분류한다. 호출 측(worker)이 길게 백오프하고 관리자에게 알린다.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from enum import Enum

BASE = "https://cgv.co.kr/api/v1/booking"
SEARCH_SCH_BY_MOV_URL = f"{BASE}/searchSchByMov"
# 카탈로그 목록 요청 (쿼리는 CGV 예매 페이지 프론트 코드의 파라미터 객체와 같다)
REGION_LIST_URL = f"{BASE}/searchRegnList?coCd=A420"
MOVIE_LIST_URL = f"{BASE}/searchAtktTopPostrList?coCd=A420&movNm=&div={{div}}&attrCd={{attr}}"
DATE_LIST_URL = f"{BASE}/searchSiteScnscYmdListByMov?coCd=A420&movNo={{movie_no}}&siteNo={{site_no}}"
# 기존 crawler.py와 동일한 고정 파라미터
FIXED_PARAMS = {"coCd": "A420", "rtctlScopCd": "08"}
HEADERS = {"Accept": "application/json", "Referer": "https://m.cgv.co.kr/"}

BLOCK_STATUS = {403, 429, 503}
# 본문이 HTML일 때 Cloudflare 챌린지/차단 페이지로 판단하는 표식
_CHALLENGE_MARKERS = (
    "cf-chl",
    "challenge-platform",
    "cf-turnstile",
    "just a moment",
    "attention required",
    "cf-error-details",
)


class Outcome(str, Enum):
    OK = "ok"
    BLOCKED = "blocked"
    ERROR = "error"


@dataclass
class FetchResult:
    outcome: Outcome
    http_status: int | None
    payload: dict | None
    latency_ms: int
    error: str | None = None


def classify_response(status: int, headers: dict, text: str) -> tuple[Outcome, dict | None, str | None]:
    """HTTP 응답을 (결과, JSON, 오류 설명)으로 분류한다. 네트워크와 분리된 순수 함수(테스트 대상)."""
    lower_headers = {k.lower(): str(v) for k, v in (headers or {}).items()}
    if lower_headers.get("cf-mitigated", "").lower() == "challenge":
        return Outcome.BLOCKED, None, f"Cloudflare 챌린지 (HTTP {status}, cf-mitigated)"
    if status in BLOCK_STATUS:
        return Outcome.BLOCKED, None, f"HTTP {status}"

    body = text or ""
    try:
        payload = json.loads(body)
    except ValueError:
        head = body[:4000].lower()
        if any(m in head for m in _CHALLENGE_MARKERS):
            return Outcome.BLOCKED, None, f"Cloudflare 챌린지 페이지 (HTTP {status})"
        return Outcome.ERROR, None, f"JSON 아님 (HTTP {status}, {len(body)}바이트)"

    if status != 200:
        return Outcome.ERROR, payload if isinstance(payload, dict) else None, f"HTTP {status}"
    if not isinstance(payload, dict):
        return Outcome.ERROR, None, "JSON 최상위가 객체가 아님"
    if payload.get("statusCode") != 0:
        return Outcome.ERROR, payload, f"statusCode={payload.get('statusCode')} {payload.get('statusMessage')!r}"
    return Outcome.OK, payload, None


def build_url(movie_no: str, site_no: str, scn_date: str) -> str:
    """기존 crawler.py와 쿼리 순서까지 같은 URL을 만든다."""
    for v in (movie_no, site_no, scn_date):
        if not v.isalnum():
            raise ValueError(f"허용되지 않는 코드 값: {v!r}")
    return (
        f"{SEARCH_SCH_BY_MOV_URL}?coCd={FIXED_PARAMS['coCd']}&siteNo={site_no}"
        f"&scnYmd={scn_date}&movNo={movie_no}&rtctlScopCd={FIXED_PARAMS['rtctlScopCd']}"
    )


class CgvClient:
    """curl_cffi 세션 하나를 재사용한다. 요청 간격 제어는 호출 측 RateLimiter 책임."""

    def __init__(self, impersonate: str = "chrome110", timeout: float = 10.0):
        self._impersonate = impersonate
        self._timeout = timeout
        self._session = None

    async def _get_session(self):
        if self._session is None:
            from curl_cffi.requests import AsyncSession

            self._session = AsyncSession(impersonate=self._impersonate)
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def search_sch_by_mov(self, movie_no: str, site_no: str, scn_date: str) -> FetchResult:
        return await self.get_json(build_url(movie_no, site_no, scn_date))

    async def region_list(self) -> FetchResult:
        return await self.get_json(REGION_LIST_URL)

    async def movie_list(self, div: str = "", attr: str = "") -> FetchResult:
        if not (div.replace("_", "").isalnum() or div == "") or not (attr.isdigit() or attr == ""):
            raise ValueError("허용되지 않는 필터 값")
        return await self.get_json(MOVIE_LIST_URL.format(div=div, attr=attr))

    async def date_list(self, movie_no: str, site_no: str) -> FetchResult:
        """(영화, 극장)의 예매 가능 날짜 목록. 카탈로그 동기화 주기로만 호출한다."""
        if not (movie_no.isdigit() and site_no.isalnum()):
            raise ValueError("허용되지 않는 코드 값")
        return await self.get_json(DATE_LIST_URL.format(movie_no=movie_no, site_no=site_no))

    async def get_json(self, url: str) -> FetchResult:
        t0 = time.monotonic()
        try:
            session = await self._get_session()
            resp = await session.get(url, headers=HEADERS, timeout=self._timeout)
        except Exception as e:  # 네트워크 오류, 타임아웃
            return FetchResult(Outcome.ERROR, None, None, int((time.monotonic() - t0) * 1000), f"{type(e).__name__}: {e}")
        latency = int((time.monotonic() - t0) * 1000)
        outcome, payload, err = classify_response(resp.status_code, dict(resp.headers), resp.text)
        return FetchResult(outcome, resp.status_code, payload, latency, err)
