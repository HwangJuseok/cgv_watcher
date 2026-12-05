"""프로세스 간 공유 키-값 (차단 상태, 경고 쓰로틀 등)."""
from __future__ import annotations

import json
from datetime import datetime

from ..db import row
from ..timeutil import to_iso


def get(conn, key: str, default=None):
    r = row(conn.execute("SELECT value FROM kv WHERE key = ?", (key,)))
    return json.loads(r["value"]) if r else default


def put(conn, key: str, value, now: datetime) -> None:
    conn.execute(
        "INSERT INTO kv (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, json.dumps(value, ensure_ascii=False), to_iso(now)),
    )


def delete(conn, key: str) -> None:
    conn.execute("DELETE FROM kv WHERE key = ?", (key,))
