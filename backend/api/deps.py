"""API 공통 의존성: 설정, 요청별 DB 연결, 토큰 인증, 관리자 검사, 코드 입력 시도 제한."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..core.db import connect
from ..core.store import users as user_store
from ..core.timeutil import utcnow

bearer = HTTPBearer(auto_error=False)


def get_settings(request: Request):
    return request.app.state.settings


def get_conn(request: Request):
    conn = connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer), conn=Depends(get_conn),
                 settings=Depends(get_settings)) -> dict:
    if creds is None or creds.scheme.lower() != "bearer" or not creds.credentials:
        raise HTTPException(401, "토큰이 필요합니다", headers={"WWW-Authenticate": "Bearer"})
    user = user_store.resolve_token(conn, creds.credentials, utcnow())
    if not user:
        raise HTTPException(401, "유효하지 않은 토큰입니다", headers={"WWW-Authenticate": "Bearer"})
    # 관리자 여부는 현재 설정(ADMIN_TELEGRAM_IDS)을 기준으로 한다. 설정에서 빼면 바로 권한이 사라진다.
    user["is_admin"] = int(str(user["telegram_user_id"]) in settings.admin_telegram_ids)
    return user


def admin_user(user=Depends(current_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(403, "관리자만 사용할 수 있습니다")
    return user


class AttemptLimiter:
    """연결 코드(6자리) 무차별 대입 방지. IP별 + 전체 실패 횟수를 창 안에서 제한한다.
    api 프로세스 메모리에만 둔다(재시작하면 초기화되지만 코드 자체가 5분 만료라 영향이 작다)."""

    def __init__(self, per_ip: int = 10, global_max: int = 60, window_sec: float = 600):
        self.per_ip, self.global_max, self.window = per_ip, global_max, window_sec
        self._ip: dict[str, deque] = defaultdict(deque)
        self._all: deque = deque()
        self._lock = threading.Lock()

    def _trim(self, q: deque, now: float):
        while q and q[0] < now - self.window:
            q.popleft()

    def allowed(self, ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            self._trim(self._ip[ip], now)
            self._trim(self._all, now)
            return len(self._ip[ip]) < self.per_ip and len(self._all) < self.global_max

    def fail(self, ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._ip[ip].append(now)
            self._all.append(now)
