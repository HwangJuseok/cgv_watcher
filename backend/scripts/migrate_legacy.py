"""기존 DB(data/user_data.db의 subscriptions)를 새 규칙 형식으로 옮긴다.

사용:
  python -m backend.scripts.migrate_legacy --legacy data/user_data.db            # 미리보기(기본, DB 변경 없음)
  python -m backend.scripts.migrate_legacy --legacy data/user_data.db --apply    # 실제 반영

옮기는 방법
- 텔레그램으로 등록한 행: user_id(= 텔레그램 사용자 ID)로 새 사용자를 만들고, 개인 채팅 ID(= 사용자 ID)를 텔레그램 채널로 등록.
- iOS로 등록한 행: 신원이 없으므로 telegram_id가 들어 있을 때만 그 텔레그램 사용자로 옮긴다. 없으면 건너뜀.
- 날짜: 오늘(한국 시간) 이전 날짜는 버린다. 남은 날짜가 없으면 건너뜀.
- 상영관: IMAX→IMAX, SCREENX→SCREENX, 2D→일반(STANDARD). 예전 "2D" 판정은 키워드 매칭이라 거의 항상 참이었으므로 보고서에 표시.
- 묶기: (사용자, 영화, 극장, 상영관)별 날짜 집합을 구하고, 같은 날짜 집합끼리 상영관 → 극장 순으로 합쳐
  원래 조합(카티전 곱)과 정확히 같은 범위를 감시하는 규칙을 만든다(감시 범위가 넓어지지 않음).
- 카탈로그 대조: 새 DB에 CGV 목록(카탈로그 동기화)이 있어야 실행된다. 기존 영화·극장 코드를 목록과 대조해서
    · 목록에 있는 코드 → 그대로 사용 (이름은 CGV 목록 이름. 기존 봇 표시명과 다르면 미리보기에 표시만 함)
    · 목록에 없는 코드 → 규칙을 '확인 필요'(needs_review) 상태로 만들어 감시하지 않고, 코드도 바꾸지 않는다.
      앱·웹·API에서 올바른 극장/영화로 고치면 감시를 시작한다.
- 같은 이관을 두 번 실행해도 규칙이 중복 생성되지 않는다(kv에 이관 기록).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import defaultdict

from ..core.config import load_settings
from ..core.db import open_db, tx
from ..core.store import catalog, kv
from ..core.store import rules as rule_store
from ..core.store import users as user_store
from ..core.timeutil import local_today, parse_ymd, utcnow, ymd

# 이전 telegram_bot.py에 하드코딩돼 있던 표시명 (대조 결과 보고용)
LEGACY_MOVIE_NAMES = {"30001323": "오디세이", "30001192": "스파이더맨"}
LEGACY_THEATER_NAMES = {"0013": "용산아이파크몰", "0059": "영등포"}
SCREEN_MAP = {"IMAX": "IMAX", "SCREENX": "SCREENX", "2D": "STANDARD"}


def read_legacy(path: str) -> list[dict]:
    src = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in src.execute(
            "SELECT user_id, platform, movie_code, theater_code, target_date, screen_type, telegram_id FROM subscriptions")]
    finally:
        src.close()


def plan(rows: list[dict], today) -> tuple[list[dict], list[str]]:
    """이관 계획(규칙 목록)과 건너뛴 사유 목록."""
    skipped: list[str] = []
    # (텔레그램 사용자, 영화, 극장, 상영관) → 날짜 집합
    combos: dict[tuple, set[str]] = defaultdict(set)
    for r in rows:
        tg = str(r["user_id"]) if r["platform"] == "telegram" else (str(r["telegram_id"] or "").strip() or None)
        desc = f"{r['platform']}:{r['user_id']} {r['movie_code']}/{r['theater_code']}/{r['target_date']}/{r['screen_type']}"
        if not tg or not tg.lstrip("-").isdigit():
            skipped.append(f"{desc} — 텔레그램 신원 없음(iOS 전용 등록)")
            continue
        st = SCREEN_MAP.get(str(r["screen_type"]).upper())
        if not st:
            skipped.append(f"{desc} — 알 수 없는 상영관 종류")
            continue
        try:
            day = parse_ymd(str(r["target_date"]))
        except ValueError:
            skipped.append(f"{desc} — 날짜 형식 오류")
            continue
        if day < today:
            skipped.append(f"{desc} — 지난 날짜")
            continue
        combos[(tg, r["movie_code"], r["theater_code"], st)].add(ymd(day))

    # 1단계: (사용자, 영화, 극장, 날짜집합) → 상영관들
    step1: dict[tuple, set[str]] = defaultdict(set)
    for (tg, m, t, st), dates in combos.items():
        step1[(tg, m, t, frozenset(dates))].add(st)
    # 2단계: (사용자, 영화, 날짜집합, 상영관집합) → 극장들
    step2: dict[tuple, set[str]] = defaultdict(set)
    for (tg, m, t, dates), sts in step1.items():
        step2[(tg, m, dates, frozenset(sts))].add(t)

    out = []
    for (tg, m, dates, sts), theaters in sorted(step2.items(), key=lambda x: (x[0][0], x[0][1], sorted(x[0][2]))):
        out.append({
            "telegram_user_id": tg, "movies": [m], "theaters": sorted(theaters), "screen_types": sorted(sts),
            "date_cond": {"kind": "dates", "dates": sorted(dates)},
            "legacy_2d": "STANDARD" in sts,
        })
    return out, skipped


def review(conn, planned: list[dict]) -> list[dict]:
    """계획된 규칙마다 카탈로그 대조 결과를 붙인다."""
    for p in planned:
        notes, bad = [], False
        for t in p["theaters"]:
            row = catalog.get_theater(conn, t)
            legacy = LEGACY_THEATER_NAMES.get(t)
            if row and row["source"] == "cgv" and row["active"]:
                same = legacy is None or legacy == row["name"]
                notes.append(f"극장 {t}: CGV 목록 '{row['name']}'와 일치" + ("" if same else f" (기존 봇 표시명 '{legacy}')"))
            else:
                bad = True
                notes.append(f"극장 {t}({legacy or '이름 없음'}): CGV 극장 목록에 없음 → 확인 필요")
        for m in p["movies"]:
            row = catalog.get_movie(conn, m)
            legacy = LEGACY_MOVIE_NAMES.get(m)
            if row and row["source"] == "cgv" and row["active"]:
                notes.append(f"영화 {m}: CGV 목록 '{row['name']}'와 일치" + ("" if legacy in (None, row["name"]) else f" (기존 표시명 '{legacy}')"))
            else:
                bad = True
                notes.append(f"영화 {m}({legacy or '이름 없음'}): CGV 상영 목록에 없음 → 확인 필요")
        p["status"] = "needs_review" if bad else "active"
        p["notes"] = notes
    return planned


def apply(conn, planned: list[dict], settings, now) -> list[int]:
    created = []
    with tx(conn):
        for p in planned:
            core = {k: p[k] for k in ("telegram_user_id", "movies", "theaters", "screen_types", "date_cond")}
            fingerprint = hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()[:16]
            if kv.get(conn, f"legacy_migrated:{fingerprint}"):
                continue
            tg = p["telegram_user_id"]
            u = user_store.upsert_telegram_user(conn, tg, None, tg in settings.admin_telegram_ids, now)
            # 개인 채팅의 chat_id는 사용자 ID와 같다
            user_store.upsert_channel(conn, u["id"], "telegram", tg, now, label="텔레그램")
            review_needed = p.get("status") == "needs_review"
            if review_needed:
                # 목록에 없는 코드는 '확인 필요' 자리표시로만 남긴다(카탈로그에 이미 있으면 건드리지 않음)
                for t in p["theaters"]:
                    catalog.add_theater(conn, t, LEGACY_THEATER_NAMES.get(t, f"극장 {t}"), None, now)
                for m in p["movies"]:
                    catalog.add_movie(conn, m, LEGACY_MOVIE_NAMES.get(m, f"영화 {m}"), "legacy", now)
            r = rule_store.create(conn, u["id"], "legacy", now, status=p.get("status", "active"),
                                  skip_validation=review_needed, movie_mode="list", movies=p["movies"],
                                  theaters=p["theaters"], screen_types=p["screen_types"], date_cond=p["date_cond"],
                                  time_from=None, time_to=None, notify_mode="once")
            kv.put(conn, f"legacy_migrated:{fingerprint}", r.id, now)
            created.append(r.id)
    return created


def main():
    ap = argparse.ArgumentParser(description="기존 subscriptions → 새 감시 규칙 이관")
    ap.add_argument("--legacy", default="data/user_data.db", help="기존 DB 경로")
    ap.add_argument("--apply", action="store_true", help="실제로 반영 (없으면 미리보기)")
    args = ap.parse_args()

    settings = load_settings()
    now = utcnow()
    today = local_today(now, settings.tz)
    rows = read_legacy(args.legacy)
    planned, skipped = plan(rows, today)
    conn = open_db(settings.db_path)
    if catalog.last_successful_sync(conn) is None:
        raise SystemExit("새 DB에 CGV 카탈로그가 없습니다. worker를 먼저 띄워 카탈로그 동기화가 끝난 뒤 다시 실행하세요.")
    review(conn, planned)

    print(f"기존 행 {len(rows)}개 → 규칙 {len(planned)}개, 건너뜀 {len(skipped)}개 (오늘 {today})")
    for p in planned:
        mark = "확인 필요" if p["status"] == "needs_review" else "감시"
        print(f"- [{mark}] tg {p['telegram_user_id']}: 영화 {p['movies']} 극장 {p['theaters']} 상영관 {p['screen_types']} "
              f"날짜 {p['date_cond']['dates']}")
        for n in p["notes"]:
            print(f"    {n}")
        if p["legacy_2d"]:
            print("    ⚠ 일반(2D) 포함: 예전 키워드 판정은 거의 항상 참이었음. 정말 필요한지 확인")
    for s_ in skipped:
        print(f"  건너뜀: {s_}")
    if not args.apply:
        print("\n미리보기입니다. 반영하려면 --apply 를 붙이세요.")
        return
    ids = apply(conn, planned, settings, now)
    print(f"\n반영 완료: 새 규칙 {len(ids)}개 {ids} (이미 이관된 것은 건너뜀) → {settings.db_path}")


if __name__ == "__main__":
    main()
