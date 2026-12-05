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


def test_review_against_catalog_and_apply(tmp_path, conn, settings):
    """목록에 있는 코드는 그대로, 없는 코드는 '확인 필요'로 (코드·이름을 바꾸지 않음)."""
    from .conftest import seed_catalog
    from backend.scripts.migrate_legacy import review
    seed_catalog(conn)
    p = tmp_path / "old.db"
    make_legacy(p, [
        ("111", "telegram", "30001323", "0013", "20261206", "IMAX", ""),   # 둘 다 목록에 있음
        ("111", "telegram", "30001323", "9999", "20261207", "IMAX", ""),   # 극장 코드가 목록에 없음
        ("111", "telegram", "20000001", "0059", "20261208", "SCREENX", ""),  # 영화가 목록에 없음(상영 종료 등)
    ])
    planned, _ = plan(read_legacy(str(p)), TODAY)
    review(conn, planned)
    by = {(tuple(r["movies"]), tuple(r["theaters"])): r for r in planned}
    ok_rule = by[(("30001323",), ("0013",))]
    assert ok_rule["status"] == "active"
    assert any("CGV 목록 '용산아이파크몰'와 일치" in n for n in ok_rule["notes"])
    assert by[(("30001323",), ("9999",))]["status"] == "needs_review"
    assert by[(("20000001",), ("0059",))]["status"] == "needs_review"
    assert any("영등포타임스퀘어" in n and "기존 봇 표시명 '영등포'" in n for n in by[(("20000001",), ("0059",))]["notes"])

    ids = apply(conn, planned, settings, KST_BASE)
    assert len(ids) == 3 and apply(conn, planned, settings, KST_BASE) == []  # 두 번 실행해도 중복 없음
    u = user_store.get_user_by_telegram(conn, "111")
    status = {tuple(r.theaters): r.status for r in rule_store.list_for_user(conn, u["id"])}
    assert status[("0013",)] == "active" and status[("9999",)] == "needs_review"
    t = catalog.get_theater(conn, "9999")
    assert t["needs_review"] == 1 and t["active"] == 0 and t["source"] == "legacy"
    assert catalog.get_theater(conn, "0013")["name"] == "용산아이파크몰"  # 기존 카탈로그는 건드리지 않음
    # '확인 필요' 규칙은 감시하지 않는다
    from backend.core import planner
    from backend.core.store import catalog as cat
    targets = planner.compute_targets(rule_store.list_active(conn), cat.movies_by_no(conn), cat.theaters_by_code(conn),
                                      TODAY, 21, [])
    assert {k[1] for k in targets} == {"0013"}
