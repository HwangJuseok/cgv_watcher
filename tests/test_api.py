"""인증과 REST API. 모든 API는 토큰 필수, 관리자 API는 관리자만."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.db import tx
from backend.core.store import rules as rule_store
from backend.core.store import users as user_store
from backend.core.timeutil import utcnow

from .conftest import seed_catalog, seed_user


@pytest.fixture
def client(settings, conn):
    seed_catalog(conn)
    return TestClient(create_app(settings))


def login(client, conn, tg="111", admin=False):
    u = seed_user(conn, tg, admin=admin)
    code = user_store.create_link_code(conn, u["id"], utcnow(), 300)
    r = client.post("/api/v1/auth/exchange", json={"code": code, "device_name": "pytest"})
    assert r.status_code == 200, r.text
    return u, {"Authorization": f"Bearer {r.json()['token']}"}


RULE = {"movies": ["30001323"], "theaters": ["0013"], "screen_types": ["IMAX"],
        "date_cond": {"kind": "weekends"}, "time_from": "18:00", "notify_mode": "every"}


def test_all_endpoints_require_token(client):
    for method, path in [("get", "/api/v1/rules"), ("post", "/api/v1/rules"), ("get", "/api/v1/catalog/movies"),
                         ("get", "/api/v1/channels"), ("get", "/api/v1/notifications"), ("post", "/api/v1/notifications/test"),
                         ("get", "/api/v1/admin/stats"), ("get", "/api/v1/auth/me"), ("patch", "/api/v1/me")]:
        assert getattr(client, method)(path).status_code == 401, path
    assert client.get("/api/v1/rules", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_link_code_single_use_and_expiry(client, conn):
    u = seed_user(conn)
    code = user_store.create_link_code(conn, u["id"], utcnow(), 300)
    assert client.post("/api/v1/auth/exchange", json={"code": code}).status_code == 200
    assert client.post("/api/v1/auth/exchange", json={"code": code}).status_code == 400  # 재사용 불가

    old = user_store.create_link_code(conn, u["id"], utcnow() - timedelta(seconds=301), 300)
    assert client.post("/api/v1/auth/exchange", json={"code": old}).status_code == 400  # 5분 지남

    c1 = user_store.create_link_code(conn, u["id"], utcnow(), 300)
    c2 = user_store.create_link_code(conn, u["id"], utcnow(), 300)  # 새 코드를 받으면 이전 코드는 무효
    assert client.post("/api/v1/auth/exchange", json={"code": c1}).status_code == 400 or c1 == c2
    assert client.post("/api/v1/auth/exchange", json={"code": c2}).status_code == 200


def test_bruteforce_limited(client):
    codes = [f"{i:06d}" for i in range(12)]
    statuses = [client.post("/api/v1/auth/exchange", json={"code": c}).status_code for c in codes]
    assert statuses[:10] == [400] * 10 and statuses[10:] == [429, 429]


def test_logout_revokes(client, conn):
    _, h = login(client, conn)
    assert client.get("/api/v1/auth/me", headers=h).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=h).status_code == 200
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401


def test_admin_only(client, conn):
    _, h = login(client, conn, "111")
    assert client.get("/api/v1/admin/stats", headers=h).status_code == 403
    _, ha = login(client, conn, "999", admin=True)
    r = client.get("/api/v1/admin/stats", headers=ha)
    assert r.status_code == 200 and "last_1h" in r.json()["requests"]
    st = r.json()
    assert {"by_endpoint_24h", "last_1h"} <= set(st["requests"]) and "recent_syncs" in st["catalog"]
    ov = st["overview"]  # 매일 확인용 요약
    assert ov["users"] == 2 and "worker_heartbeat" in ov and isinstance(ov["channels"], dict) and "last_request_at" in ov
    assert client.get("/api/v1/admin/screen-grades", headers=h).status_code == 403
    assert client.get("/api/v1/admin/screen-grades", headers=ha).status_code == 200


def test_rule_crud_and_ownership(client, conn):
    u, h = login(client, conn, "111")
    _, h2 = login(client, conn, "222")
    r = client.post("/api/v1/rules", json=RULE, headers=h)
    assert r.status_code == 201, r.text
    rule = r.json()
    assert rule["state"] == "watching" and rule["time_from"] == "1800" and rule["date_desc"] == "주말만"
    assert rule["watching_dates"] and all(d >= "20261205" for d in rule["watching_dates"])
    rid = rule["id"]

    assert client.get(f"/api/v1/rules/{rid}", headers=h2).status_code == 404  # 남의 규칙
    assert client.delete(f"/api/v1/rules/{rid}", headers=h2).status_code == 404

    r = client.patch(f"/api/v1/rules/{rid}", json={"screen_types": ["IMAX", "4DX"], "status": "paused"}, headers=h)
    assert r.status_code == 200 and r.json()["screen_types"] == ["4DX", "IMAX"] and r.json()["state"] == "paused"
    r = client.patch(f"/api/v1/rules/{rid}", json={"time_from": None}, headers=h)
    assert r.json()["time_from"] is None

    # 봇이 만든 규칙도 API에 그대로 보인다(같은 테이블)
    with tx(conn):
        rule_store.create(conn, u["id"], "telegram", utcnow(), movie_mode="list", movies=["30001192"], theaters=["0059"],
                          screen_types=["SCREENX"], date_cond={"kind": "all"}, time_from=None, time_to=None, notify_mode="once")
    assert {x["source"] for x in client.get("/api/v1/rules", headers=h).json()} == {"api", "telegram"}

    assert client.delete(f"/api/v1/rules/{rid}", headers=h).status_code == 200
    assert len(client.get("/api/v1/rules", headers=h).json()) == 1


@pytest.mark.parametrize("bad", [
    {**RULE, "movies": []},
    {**RULE, "movies": ["99999999"]},
    {**RULE, "theaters": ["9999"]},
    {**RULE, "screen_types": ["IMAXX"]},
    {**RULE, "date_cond": {"kind": "range", "start": "20261210", "end": "20261201"}},
    {**RULE, "time_from": "25:99"},
])
def test_rule_validation(client, conn, bad):
    _, h = login(client, conn)
    assert client.post("/api/v1/rules", json=bad, headers=h).status_code == 422


def test_catalog_is_read_only_list_from_cgv(client, conn):
    _, h = login(client, conn)
    # 코드 직접 입력 경로 없음
    assert client.post("/api/v1/catalog/movies", json={"movie_no": "30009999", "name": "x"}, headers=h).status_code == 405
    assert client.post("/api/v1/catalog/theaters", json={"code": "9999", "name": "x"}, headers=h).status_code == 405
    # 지역 → 극장, 이름 검색
    regions = client.get("/api/v1/catalog/regions", headers=h).json()
    assert regions[0] == {"code": "01", "name": "서울", "theaters": 28} and len(regions) == 9
    seoul = client.get("/api/v1/catalog/theaters?region=01", headers=h).json()
    assert len(seoul) == 28 and {"0013", "P013"} <= {t["code"] for t in seoul}
    found = client.get("/api/v1/catalog/theaters?q=용산", headers=h).json()
    assert {(t["code"], t["name"]) for t in found} == {("0013", "용산아이파크몰"), ("P013", "씨네드쉐프 용산")}
    # 영화 검색
    assert [m["movie_no"] for m in client.get("/api/v1/catalog/movies?q=오디세이", headers=h).json()] == ["30001323"]
    types = {t["code"]: t for t in client.get("/api/v1/catalog/screen-types", headers=h).json()}
    assert types["IMAX"]["verified"] and not types["DOLBY"]["verified"] and "SPHEREX" not in types


def test_rule_rejects_codes_not_in_cgv_list(client, conn):
    _, h = login(client, conn)
    assert client.post("/api/v1/rules", json={**RULE, "theaters": ["9999"]}, headers=h).status_code == 422
    conn.execute("UPDATE theaters SET active = 0 WHERE code = '0059'")  # 목록에서 빠진 극장
    assert client.post("/api/v1/rules", json={**RULE, "theaters": ["0059"]}, headers=h).status_code == 422


def test_channels_and_test_notification(client, conn):
    u, h = login(client, conn)
    chans = client.get("/api/v1/channels", headers=h).json()
    assert [c["kind"] for c in chans] == ["telegram"]
    sub = {"endpoint": "https://push.example/sub-123", "keys": {"p256dh": "k", "auth": "a"}}
    r = client.post("/api/v1/channels", json={"kind": "webpush", "address": sub["endpoint"], "config": sub}, headers=h)
    assert r.status_code == 201
    wp = r.json()["id"]
    assert client.post("/api/v1/channels", json={"kind": "webpush", "address": "https://x/aaaaaaaa", "config": {}},
                       headers=h).status_code == 422
    assert client.patch(f"/api/v1/channels/{wp}", json={"enabled": False}, headers=h).json()["enabled"] is False
    tg_id = chans[0]["id"]
    assert client.delete(f"/api/v1/channels/{tg_id}", headers=h).status_code == 400

    r = client.post("/api/v1/notifications/test", headers=h)
    assert r.status_code == 202 and r.json()["queued"] == 1  # 꺼 둔 웹 푸시는 제외
    hist = client.get("/api/v1/notifications", headers=h).json()
    assert hist[0]["kind"] == "test" and hist[0]["deliveries"][0]["status"] == "pending"

    assert client.delete(f"/api/v1/channels/{wp}", headers=h).status_code == 200


def test_me_preferences(client, conn):
    _, h = login(client, conn)
    assert client.patch("/api/v1/me", json={"new_movie_alert": True}, headers=h).json()["new_movie_alert"] is True
    assert client.get("/api/v1/auth/me", headers=h).json()["new_movie_alert"] is True


def test_admin_follows_current_settings(settings, conn):
    """DB 플래그가 남아 있어도 설정에서 빠진 사용자는 관리자 아님."""
    from dataclasses import replace
    seed_catalog(conn)
    c = TestClient(create_app(replace(settings, admin_telegram_ids=frozenset())))
    _, h = login(c, conn, "999", admin=True)
    assert c.get("/api/v1/admin/stats", headers=h).status_code == 403
    assert c.get("/api/v1/auth/me", headers=h).json()["is_admin"] is False


def test_rule_days_for_week_strip(client, conn):
    """규칙 응답의 days: 이번 주 월요일부터 주 단위, 지난 날·감시 안 함·대기 구분."""
    _, h = login(client, conn)
    r = client.post("/api/v1/rules", json={**RULE, "date_cond": {"kind": "weekends"}}, headers=h).json()
    days = r["days"]
    assert len(days) % 7 == 0 and days[0]["weekday"] == "월" and len(days) >= 21
    states = {d["state"] for d in days}
    assert {"unwatched", "wait"} <= states and sum(d["today"] for d in days) == 1
    for d in days:
        if d["state"] == "wait":
            assert d["weekday"] in ("토", "일")


def test_spa_fallback_serves_index(settings, conn, tmp_path):
    from dataclasses import replace
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>웹</title>")
    (dist / "sw.js").write_text("// sw")
    c = TestClient(create_app(replace(settings, web_dist_dir=str(dist))))
    assert "웹" in c.get("/rules/new").text
    assert c.get("/sw.js").headers["cache-control"] == "no-cache"
    assert c.get("/api/v1/nope").status_code == 404
    assert c.get("/api/v1/rules").status_code == 401
