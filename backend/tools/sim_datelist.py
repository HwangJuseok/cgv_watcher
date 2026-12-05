"""날짜 목록 신호 방식(B) vs 현행 방식(A) 시뮬레이션. 합성 시나리오이며 CGV에 요청하지 않는다.

실행: backend/.venv/bin/python -m backend.tools.sim_datelist <감시 쌍 수> [시드 수] [all|b2]
  예) python -m backend.tools.sim_datelist 3 8
2026-12-05 구현 전 비교에 썼다. 아래 가정은 운영 관측(observations 테이블)으로 다시 검증한다:
  python -m backend.tools.observations_report

가정 (실제 오픈 패턴 데이터가 없어 정한 값)
- (영화, 극장) 쌍마다 감시 날짜 21일(오늘~+20일, 매일 하루씩 밀림)
- CGV는 쌍마다 7일에 한 번, 10~18시 중 임의 시각에 다음 7일치 일정을 한꺼번에 연다
- 유형1: 그 일정에 원하는 특별관이 처음부터 포함 (70%)
- 유형2: 일반관만 먼저 열리고 특별관은 2~48시간 뒤 추가 (30%)
- 유형3: 이미 열린 특별관 날짜에 새 회차 추가 (열린 날짜마다 하루 평균 0.1건)
- 날짜 목록은 일정이 열리는 즉시 그 날짜를 포함한다(미검증 가정)
- 요청은 30초 1건(시간당 120건)이 상한
"""
import random
import statistics
import sys
from bisect import bisect_left
from collections import defaultdict

from backend.core.planner import FairQueue  # 실제 구현과 같은 공정 큐

SLOT, DAY, HORIZON = 30, 86400, 21
INTERVAL = {"hot": 60, "warm": 180, "cold": 600, "far": 1800}


def make_world(P, days, seed):
    rnd = random.Random(seed)
    pairs = []
    for _ in range(P):
        frontier = rnd.randint(3, 12)
        open_at, special_at, events = {}, {}, []
        for d in range(frontier + 1):
            open_at[d] = special_at[d] = -1.0
        t = int(rnd.uniform(0, 7)) * DAY + rnd.uniform(10, 18) * 3600
        while t < days * DAY:
            later = rnd.random() < 0.3
            delay = rnd.uniform(2, 48) * 3600
            for d in range(frontier + 1, frontier + 8):
                open_at[d] = t
                special_at[d] = t + delay if later else t
                events.append((special_at[d], 2 if later else 1, d))
            frontier += 7
            t += 7 * DAY
        for d, s in list(special_at.items()):
            tt = max(s, 0.0)
            while True:
                tt += rnd.expovariate(0.1 / DAY)
                if tt >= min((d + 1) * DAY, days * DAY):
                    break
                events.append((tt, 3, d))
        pairs.append({"open_at": open_at, "special_at": special_at, "events": events})
    return pairs


def simulate(policy, P, days=14, seed=1, D=10, F=60, share=0.5):
    world = make_world(P, days, seed)
    reqs = defaultdict(int)
    polls = defaultdict(list)  # (p, d) → 회차 조회 시각들
    known_open = [set() for _ in range(P)]
    known_special = [set() for _ in range(P)]
    fq = FairQueue()
    daily_at, dl_next, trigger = -1e18, [i * SLOT for i in range(P)], []

    def sch(p, d, now):
        reqs["회차"] += 1
        polls[(p, d)].append(now)
        if world[p]["open_at"].get(d, 1e18) <= now:
            known_open[p].add(d)
        if world[p]["special_at"].get(d, 1e18) <= now:
            known_special[p].add(d)

    for step in range(days * DAY // SLOT):
        now = step * SLOT
        today = now // DAY
        win = range(today, today + HORIZON)
        if policy == "A":
            if now - daily_at >= DAY:  # 현행: 하루 1회 날짜 목록
                daily_at = now
                for p in range(P):
                    reqs["날짜목록"] += 1
                    known_open[p] |= {d for d, t in world[p]["open_at"].items() if t <= now}
                continue
            due = []
            for p in range(P):
                fr = max(known_open[p]) if known_open[p] else None
                for d in win:
                    if d in known_open[p]:
                        pr = "cold"
                    elif fr is not None and 1 <= d - fr <= 2:
                        pr = "hot"
                    elif fr is not None and d - fr <= 7:
                        pr = "cold"
                    elif fr is None:
                        pr = "warm" if d - today <= 7 else "cold" if d - today <= 14 else "far"
                    else:
                        pr = "far"
                    last = polls[(p, d)][-1] if polls[(p, d)] else -1e18
                    nd = last + INTERVAL[pr]
                    if nd <= now:
                        due.append({"key": (p, d), "priority": pr, "next_due_at": f"{max(nd, -1e15):024.1f}"})
            t = fq.pick(due, lambda x: x["key"])
            if t:
                sch(*t["key"], now)
        else:  # B: 날짜 목록 신호 + 전체 점검 (B2: 예산 분할)
            if trigger:
                sch(*trigger.pop(0), now)
                continue
            p = min(range(P), key=lambda i: dl_next[i])
            dl_turn = dl_next[p] <= now
            if policy == "B2" and dl_turn:
                # 날짜목록이 자기 몫(share)을 넘게 썼고 점검할 게 있으면 점검에 양보
                if reqs["날짜목록"] > share * (reqs["날짜목록"] + reqs["회차"] + 1) and any(
                        (polls[(q, d)][-1] if polls[(q, d)] else -1e18) + F * 60 <= now
                        for q in range(P) for d in known_open[q] if today <= d < today + HORIZON):
                    dl_turn = False
            if dl_turn:
                reqs["날짜목록"] += 1
                dl_next[p] = now + D * 60
                for d, t in world[p]["open_at"].items():
                    if t <= now and d not in known_open[p] and today <= d < today + HORIZON:
                        known_open[p].add(d)
                        trigger.append((p, d))
                continue
            best = None
            for p in range(P):
                for d in known_open[p]:
                    if today <= d < today + HORIZON:
                        last = polls[(p, d)][-1] if polls[(p, d)] else -1e18
                        nd = last + F * 60
                        if nd <= now and (best is None or nd < best[0]):
                            best = (nd, p, d)
            if best:
                sch(best[1], best[2], now)

    lat, missed = defaultdict(list), defaultdict(int)
    for p, w in enumerate(world):
        for t, kind, d in w["events"]:
            if t < 2 * DAY or t > (days - 2) * DAY:  # 시작·끝 2일은 버림(초기화·잘림 영향 제외)
                continue
            if not (d * DAY - (HORIZON - 1) * DAY <= t < (d + 1) * DAY):  # 그때 감시 창 밖
                continue
            ps = polls[(p, d)]
            i = bisect_left(ps, t)
            if i < len(ps) and ps[i] < (d + 1) * DAY:
                lat[kind].append((ps[i] - t) / 60)
            else:
                missed[kind] += 1
    hours = days * 24
    return {k: v / hours for k, v in reqs.items()}, lat, missed


def summarize(lat):
    if not lat:
        return "사건 없음"
    s = sorted(lat)
    return f"평균 {statistics.mean(s):5.1f}분, 95% {s[int(len(s) * .95)]:6.1f}분, 15분 이내 {100 * sum(x <= 15 for x in s) / len(s):3.0f}%"


if __name__ == "__main__":
    import time
    P = int(sys.argv[1]); seeds = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    which = sys.argv[3] if len(sys.argv) > 3 else "all"
    configs = [("A", {}), ("B", {"D": 5, "F": 30}), ("B", {"D": 10, "F": 60}), ("B", {"D": 15, "F": 120}), ("B2", {"D": 5, "F": 30})]
    if which == "b2":
        configs = [("B2", {"D": 5, "F": 30})]
    print(f"\n=== 감시 쌍 {P}개 (대상 {P * 21}개), 14일 × 시드 {seeds}개 ===")
    for pol, kw in configs:
        t0 = time.time(); rates = defaultdict(list); lat = defaultdict(list); missed = defaultdict(int)
        for seed in range(1, seeds + 1):
            r, l, m = simulate(pol, P, seed=seed, **kw)
            for k, v in r.items(): rates[k].append(v)
            for k, v in l.items(): lat[k] += v
            for k, v in m.items(): missed[k] += v
        rate = {k: sum(v) / len(v) for k, v in rates.items()}
        name = "A 현행" if pol == "A" else (f"B′ 예산분할(날짜목록 최소 {kw['D']}분·점검 최소 {kw['F']}분)" if pol == "B2" else f"B 날짜목록 {kw['D']}분·점검 {kw['F']}분")
        print(f"[{name}] 요청 {sum(rate.values()):5.1f}/시간 (회차 {rate.get('회차', 0):5.1f}, 날짜목록 {rate.get('날짜목록', 0):5.1f})  ({time.time() - t0:.0f}s)")
        for kind, label in ((1, "유형1 새 날짜+특별관"), (2, "유형2 특별관 나중 추가"), (3, "유형3 새 회차 추가")):
            n = len(lat[kind]) + missed[kind]
            print(f"    {label} (n={n}): {summarize(lat[kind])}  놓침 {missed[kind]}")
