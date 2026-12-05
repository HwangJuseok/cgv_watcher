"""운영 관측 요약: 시뮬레이션 가정(backend/tools/sim_datelist.py)을 실제 데이터로 다시 검증한다.

실행: backend/.venv/bin/python -m backend.tools.observations_report [일수=14]
보는 것
  1) 날짜 목록에 새 날짜가 뜬 요일·시각(한국 시간)과 한 번에 몇 날짜씩 열렸는지  ← 가정: 7일마다 10~18시에 7일치
  2) 특별관이 나중에 추가된 비율과 지연                                            ← 가정: 30%, 2~48시간 뒤
  3) 감지 경로(trigger/sweep/현행)별 '날짜 목록에 뜬 뒤 감지까지' 걸린 시간
  4) 섞임·현행 방식 전환·복구 기록
"""
from __future__ import annotations

import statistics
import sys
from collections import Counter, defaultdict
from datetime import timedelta

from ..core.config import load_settings
from ..core.db import open_db
from ..core.store import signal as sig_store
from ..core.timeutil import from_iso, utcnow

WEEKDAY = "월화수목금토일"


def main():
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 14
    s = load_settings()
    conn = open_db(s.db_path)
    obs = sig_store.list_observations(conn, utcnow() - timedelta(days=days), limit=100000)
    print(f"관측 {len(obs)}건 (최근 {days}일, DB {s.db_path})\n")

    added = [o for o in obs if o["kind"] == "date_added"]
    batches = defaultdict(list)  # (영화, 극장, 관측 시각) → 날짜들
    for o in added:
        batches[(o["movie_no"], o["theater_code"], o["ts"][:16])].append(o["scn_date"])
    print("1) 새 날짜가 날짜 목록에 뜬 시점")
    if batches:
        when = Counter()
        sizes = Counter(len(v) for v in batches.values())
        for (m, t, ts), ds in batches.items():
            local = from_iso(ts + ":00.000000Z" if len(ts) == 16 else ts).astimezone(s.tz)
            when[(WEEKDAY[local.weekday()], local.hour)] += 1
        print("   요일·시각별 묶음 수:", ", ".join(f"{w} {h:02d}시 {n}회" for (w, h), n in sorted(when.items())))
        print("   한 번에 열린 날짜 수:", ", ".join(f"{k}일 {v}회" for k, v in sorted(sizes.items())))
    else:
        print("   아직 없음")

    det = [o for o in obs if o["kind"] == "detected"]
    print("\n2) 오픈 감지 (경로별, 날짜 목록에 뜬 뒤 감지까지)")
    by_path = defaultdict(list)
    later = 0
    for o in det:
        d = o["detail"]
        path = {"trigger": "새 날짜 즉시 조회", "sweep": "전체 점검"}.get(d.get("path"), "현행 방식")
        if d.get("since_listed_sec") is not None:
            by_path[path].append(d["since_listed_sec"] / 60)
            if path == "전체 점검" and d["since_listed_sec"] > 3600:
                later += 1  # 날짜는 이미 공개돼 있었고 특별관이 나중에 생긴 경우로 본다
        else:
            by_path[path + "(목록 기록 없음)"].append(float("nan"))
    for path, xs in by_path.items():
        xs2 = [x for x in xs if x == x]
        if xs2:
            print(f"   {path}: {len(xs)}건, 평균 {statistics.mean(xs2):.1f}분, 최대 {max(xs2):.1f}분")
        else:
            print(f"   {path}: {len(xs)}건")
    opened = sum(1 for o in det if o["detail"].get("event") == "opened")
    if opened:
        print(f"   특별관이 나중에 추가된 것으로 보이는 오픈: {later}/{opened}건 ({100 * later / opened:.0f}%)  ← 가정 30%")

    print("\n3) 특별관 목록 변화:", Counter(o["kind"] for o in obs if o["kind"].startswith("special")) or "없음")
    print("4) 신호 상태 변화:", Counter(o["kind"] for o in obs if o["kind"] in ("mixed", "fallback", "recovered")) or "없음")
    for o in obs:
        if o["kind"] == "mixed":
            print(f"   섞임 {o['movie_no']}/{o['theater_code']}: {o['detail'].get('reason')}")


if __name__ == "__main__":
    main()
