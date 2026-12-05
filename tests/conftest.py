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
    s = load_settings({"DB_PATH": str(tmp_path / "t.db"), "TELEGRAM_BOT_TOKEN": "", "ADMIN_TELEGRAM_IDS": "999"}, dotenv=False)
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

    def queue(self, key, *results):
        self.responses.setdefault(key, []).extend(results)

    async def search_sch_by_mov(self, movie_no, site_no, scn_date):
        key = (movie_no, site_no, scn_date)
        self.calls.append(key)
        q = self.responses.get(key)
        if q:
            return q.pop(0) if len(q) > 1 else q[0]
        return self.default


def ok(payload) -> FetchResult:
    return FetchResult(Outcome.OK, 200, payload, 40)


def blocked() -> FetchResult:
    return FetchResult(Outcome.BLOCKED, 403, None, 30, "HTTP 403")


def odyssey_payload(**overrides) -> dict:
    """fixture 응답을 바탕으로 필드를 바꾼 응답을 만든다(예: 상영관 등급을 IMAX로)."""
    p = copy.deepcopy(load_fixture(ODYSSEY))
    for item in p["data"]:
        item.update(overrides)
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


def seed_catalog(conn, now=KST_BASE):
    with tx(conn):
        catalog.add_movie(conn, "30001323", "오디세이", "manual", now)
        catalog.add_movie(conn, "30001192", "스파이더맨", "manual", now)
        catalog.add_theater(conn, "0013", "용산아이파크몰(미확인)", "서울", now)
        catalog.add_theater(conn, "0059", "영등포", "서울", now)


def make_rule(conn, user_id, now=KST_BASE, **kw):
    fields = dict(movie_mode="list", movies=["30001323"], theaters=["0013"], screen_types=["IMAX"],
                  date_cond={"kind": "dates", "dates": ["20261206"]}, time_from=None, time_to=None, notify_mode="once")
    fields.update(kw)
    with tx(conn):
        return rule_store.create(conn, user_id, "test", now, **fields)


def with_settings(s, **kw):
    return replace(s, **kw)
