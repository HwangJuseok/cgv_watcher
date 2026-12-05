"""기존 subscriptions → 새 규칙 이관."""
import sqlite3
from datetime import date

from backend.core.store import catalog, rules as rule_store, users as user_store
from backend.scripts.migrate_legacy import apply, plan, read_legacy

from .conftest import KST_BASE

TODAY = date(2026, 12, 5)


def make_legacy(path, rows):
    c = sqlite3.connect(path)
    c.execute("""CREATE TABLE subscriptions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
        platform TEXT NOT NULL DEFAULT 'ios', movie_code TEXT NOT NULL, theater_code TEXT NOT NULL, target_date TEXT NOT NULL,
        screen_type TEXT NOT NULL, telegram_id TEXT NOT NULL DEFAULT '', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(user_id, movie_code, theater_code, target_date, screen_type))""")
    c.executemany("INSERT INTO subscriptions (user_id, platform, movie_code, theater_code, target_date, screen_type, telegram_id) "
                  "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    c.commit()
    c.close()


def test_plan_preserves_exact_combinations(tmp_path):
    p = tmp_path / "old.db"
    rows = []
    # 텔레그램 사용자 111: 오디세이 × (0013, 0059) × (12/6, 12/7) × (IMAX, SCREENX) — 카티전 곱 그대로
    for t in ("0013", "0059"):
        for d in ("20261206", "20261207"):
            for s in ("IMAX", "SCREENX"):
                rows.append(("111", "telegram", "30001323", t, d, s, ""))
    rows += [
        ("111", "telegram", "30001323", "0013", "20260921", "IMAX", ""),  # 지난 날짜
        ("111", "telegram", "30001192", "0013", "20261208", "2D", ""),  # 다른 날짜 집합 → 별도 규칙
        ("ios-device-1", "ios", "30001323", "0013", "20261206", "IMAX", ""),  # 신원 없음
        ("ios-device-2", "ios", "30001323", "0013", "20261206", "IMAX", "222"),  # telegram_id 있음 → 이관
    ]
    make_legacy(p, rows)
    planned, skipped = plan(read_legacy(str(p)), TODAY)

    by_user = {}
    for r in planned:
        by_user.setdefault(r["telegram_user_id"], []).append(r)
    u111 = sorted(by_user["111"], key=lambda r: r["movies"])
    assert len(u111) == 2
    assert u111[1] == {"telegram_user_id": "111", "movies": ["30001323"], "theaters": ["0013", "0059"],
                       "screen_types": ["IMAX", "SCREENX"], "date_cond": {"kind": "dates", "dates": ["20261206", "20261207"]},
                       "legacy_2d": False}
    assert u111[0]["screen_types"] == ["STANDARD"] and u111[0]["legacy_2d"]
    assert by_user["222"][0]["theaters"] == ["0013"]
    assert len(skipped) == 2 and any("지난 날짜" in s for s in skipped) and any("신원 없음" in s for s in skipped)

    # 이관된 규칙이 감시하는 조합 = 원래 미래 조합
    expanded = {(m, t, d, s) for r in planned for m in r["movies"] for t in r["theaters"]
                for d in r["date_cond"]["dates"] for s in r["screen_types"]}
    original = {(r[2], r[3], r[4], {"2D": "STANDARD"}.get(r[5], r[5])) for r in rows if r[4] >= "20261205"
                and (r[1] == "telegram" or r[6])}
    assert expanded == original


def test_apply_is_idempotent(tmp_path, conn, settings):
    p = tmp_path / "old.db"
    make_legacy(p, [("111", "telegram", "30001323", "0013", "20261206", "IMAX", "")])
    planned, _ = plan(read_legacy(str(p)), TODAY)
    assert len(apply(conn, planned, settings, KST_BASE)) == 1
    assert apply(conn, planned, settings, KST_BASE) == []
    u = user_store.get_user_by_telegram(conn, "111")
    assert [c["kind"] for c in user_store.list_channels(conn, u["id"])] == ["telegram"]
    assert catalog.get_theater(conn, "0013")["name_verified"] == 0  # 응답으로 확인 전
    r = rule_store.list_for_user(conn, u["id"])[0]
    assert r.source == "legacy" and r.date_cond.dates == ("20261206",)
