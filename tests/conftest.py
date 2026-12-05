"""테스트 공통 준비물. 실제 CGV·텔레그램에는 절대 요청하지 않는다(가짜 클라이언트 사용)."""
from __future__ import annotations

import copy
import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from backend.core.cgv.client import FetchResult, Outcome
from backend.core.config import load_settings
from backend.core.db import open_db, tx
from backend.core.store import catalog
from backend.core.store import rules as rule_store
from backend.core.store import users as user_store

FIXTURES = Path(__file__).parent / "fixtures" / "cgv"

# fixture 응답은 2026-12-06 회차. 기준 시각은 그 전날 밤(한국 시간 12/05 21:00).
KST_BASE = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


ODYSSEY = "searchSchByMov_odyssey_0013_20261206_2d_only.json"
EMPTY = "searchSchByMov_empty_data.json"


@pytest.fixture
def settings(tmp_path):
    # 기존 테스트는 현행 방식(우선순위 회차 조회)을 검증한다. 날짜 목록 신호 방식은 test_signal.py에서 켠다.
    s = load_settings({"DB_PATH": str(tmp_path / "t.db"), "TELEGRAM_BOT_TOKEN": "", "ADMIN_TELEGRAM_IDS": "999",
                       "DATE_SIGNAL_ENABLED": "false"}, dotenv=False)
    return s


@pytest.fixture
def conn(settings):
    c = open_db(settings.db_path)
    yield c
    c.close()


class Clock:
    def __init__(self, t: datetime = KST_BASE):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, **kw):
        from datetime import timedelta

        self.t = self.t + timedelta(**kw)


@pytest.fixture
def clock():
    return Clock()


class FakeCgv:
    """요청을 기록하고, 미리 정한 응답을 돌려주는 가짜 CGV 클라이언트."""

    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []
        self.responses: dict[tuple[str, str, str], list[FetchResult]] = {}
        self.default = FetchResult(Outcome.OK, 200, load_fixture(EMPTY), 50)
        self.catalog: dict = {}  # 목록 요청 응답 덮어쓰기: "regions" 또는 (div, attr)

    def queue(self, key, *results):
        self.responses.setdefault(key, []).extend(results)

    async def region_list(self):
        self.calls.append(("searchRegnList",))
        return self.catalog.get("regions") or ok(load_fixture(REGIONS))

    async def movie_list(self, div="", attr=""):
        self.calls.append(("searchAtktTopPostrList", div, attr))
        if (div, attr) in self.catalog:
            return self.catalog[(div, attr)]
        if not div:
            return ok(load_fixture(MOVIES_ALL))
        if attr == "04":
            return ok(load_fixture(MOVIES_IMAX))
        return ok({"statusCode": 0, "statusMessage": "조회 되었습니다.", "data": []})

    async def date_list(self, movie_no, site_no):
        self.calls.append(("searchSiteScnscYmdListByMov", movie_no, site_no))
        if ("dates", movie_no, site_no) in self.catalog:
            return self.catalog[("dates", movie_no, site_no)]
        return ok({"statusCode": 0, "statusMessage": "조회 되었습니다.", "data": []})

    async def search_sch_by_mov(self, movie_no, site_no, scn_date):
        key = (movie_no, site_no, scn_date)
        self.calls.append(key)
        q = self.responses.get(key)
        if q:
            return q.pop(0) if len(q) > 1 else q[0]
        return self.default(key) if callable(self.default) else self.default


def ok(payload) -> FetchResult:
    return FetchResult(Outcome.OK, 200, payload, 40)


def blocked() -> FetchResult:
    return FetchResult(Outcome.BLOCKED, 403, None, 30, "HTTP 403")


def odyssey_payload(**overrides) -> dict:
    """fixture 응답을 바탕으로 필드를 바꾼 응답을 만든다.

    원본 fixture는 0013 요청에 P013(씨네드쉐프 용산) 회차만 온 응답이라, 일반 감지 테스트에서는 기본으로
    극장을 요청 극장(0013 CGV 용산아이파크몰)으로 바꾼다. 불일치 테스트는 load_fixture(ODYSSEY)를 그대로 쓴다.
    """
    p = copy.deepcopy(load_fixture(ODYSSEY))
    for item in p["data"]:
        item.update({"siteNo": "0013", "siteNm": "CGV 용산아이파크몰", **overrides})
    return p


@pytest.fixture
def fake_cgv():
    return FakeCgv()


class FakeAlerter:
    def __init__(self):
        self.sent = []

    async def alert(self, conn, key, text, now, throttle_sec=1800):
        from backend.core.alerts import AdminAlerter

        a = AdminAlerter.__new__(AdminAlerter)
        a._s, a._tg, a.sent = None, None, self.sent
        # 쓰로틀 로직은 실제 구현 그대로 사용
        return await AdminAlerter.alert(a, conn, key, text, now, throttle_sec)


@pytest.fixture
def alerter():
    return FakeAlerter()


def seed_user(conn, tg="111", admin=False, now=KST_BASE, new_movie_alert=False):
    """기본은 '새 영화 알림' 끔: 일정 알림 개수만 세기 위해. 새 영화 알림 테스트에서는 켠다."""
    with tx(conn):
        u = user_store.upsert_telegram_user(conn, tg, f"user{tg}", admin, now)
        user_store.set_new_movie_alert(conn, u["id"], new_movie_alert)
        user_store.upsert_channel(conn, u["id"], "telegram", tg, now)
    return user_store.get_user(conn, u["id"])


REGIONS = "searchRegnList_20261205.json"
MOVIES_ALL = "searchAtktTopPostrList_all_20261205.json"
MOVIES_IMAX = "searchAtktTopPostrList_imax_20261205.json"
DUNE_SCH = "searchSchByMov_dune3_0013_20261216_imax_4dx.json"


def seed_catalog(conn, now=KST_BASE, special: dict | None = None):
    """실제 CGV 목록 응답(fixture)으로 카탈로그 동기화를 끝낸 상태를 만든다(기준선 포함)."""
    from backend.core.cgv.catalog_parser import parse_movies, parse_regions
    from backend.core.store import kv
    from backend.core.timeutil import to_iso
    regions, theaters = parse_regions(load_fixture(REGIONS))
    movies = parse_movies(load_fixture(MOVIES_ALL), require_min=True)
    with tx(conn):
        catalog.upsert_regions(conn, regions, now)
        catalog.sync_theaters(conn, theaters, {r.code: r.name for r in regions}, now)
        catalog.sync_movies(conn, movies, special or {}, now)
        catalog.record_sync(conn, now, now, True, {"seed": True})
        kv.put(conn, "catalog_baseline_at", to_iso(now), now)


def make_rule(conn, user_id, now=KST_BASE, **kw):
    fields = dict(movie_mode="list", movies=["30001323"], theaters=["0013"], screen_types=["IMAX"],
                  date_cond={"kind": "dates", "dates": ["20261206"]}, time_from=None, time_to=None, notify_mode="once")
    fields.update(kw)
    with tx(conn):
        return rule_store.create(conn, user_id, "test", now, **fields)


def with_settings(s, **kw):
    return replace(s, **kw)


def own_rows(**fields):
    """요청 키(영화, 극장, 날짜)에 맞는 회차 응답을 만드는 가짜 CGV 기본 응답 함수."""
    def make(key):
        m, t, d = key
        p = copy.deepcopy(load_fixture(ODYSSEY))
        for it in p["data"]:
            it.update({"movNo": m, "siteNo": t, "siteNm": "테스트 극장", "scnYmd": d, **fields})
        return ok(p)
    return make
