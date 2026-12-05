"""전체 CGV 요청 속도 상한.

두 조건을 동시에 지킨다.
  1) 요청 사이 최소 간격 (min_interval)
  2) 최근 1시간 요청 수 ≤ max_per_hour (슬라이딩 윈도)
worker가 재시작해도 상한이 풀리지 않도록, 시작 시 crawl_metrics의 최근 1시간 기록으로 윈도를 복원한다.
"""
from __future__ import annotations

from collections import deque

WINDOW_SEC = 3600.0


class RateLimiter:
    def __init__(self, min_interval: float, max_per_hour: int, history: list[float] | None = None):
        if min_interval <= 0 or max_per_hour <= 0:
            raise ValueError("min_interval과 max_per_hour는 양수여야 한다")
        self.min_interval = min_interval
        self.max_per_hour = max_per_hour
        self._ts: deque[float] = deque(sorted(history or []))

    def _trim(self, now: float) -> None:
        while self._ts and self._ts[0] <= now - WINDOW_SEC:
            self._ts.popleft()

    def wait_time(self, now: float) -> float:
        """지금(now, epoch 초)부터 다음 요청이 허용될 때까지 기다려야 하는 초. 0이면 바로 가능."""
        self._trim(now)
        wait = 0.0
        if self._ts:
            wait = max(wait, self._ts[-1] + self.min_interval - now)
        if len(self._ts) >= self.max_per_hour:
            oldest_needed = self._ts[len(self._ts) - self.max_per_hour]
            wait = max(wait, oldest_needed + WINDOW_SEC - now)
        return max(0.0, wait)

    def record(self, now: float) -> None:
        if self.wait_time(now) > 1e-9:
            # 호출 측 버그로 상한을 넘기려 하면 조용히 넘기지 않고 바로 실패시킨다.
            raise RuntimeError("요청 속도 상한 위반 시도")
        self._ts.append(now)

    def count_last_hour(self, now: float) -> int:
        self._trim(now)
        return len(self._ts)
