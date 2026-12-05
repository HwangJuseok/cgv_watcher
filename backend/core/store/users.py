"""사용자, 채널, 인증(일회용 코드·액세스 토큰)."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta

from ..db import row, rows, tx
from ..timeutil import to_iso

CHANNEL_KINDS = ("telegram", "apns", "webpush")


def _hash(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


# ── 사용자 ──

def upsert_telegram_user(conn, telegram_user_id: str, display_name: str | None, is_admin: bool, now: datetime) -> dict:
    conn.execute(
        "INSERT INTO users (telegram_user_id, display_name, is_admin, created_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (telegram_user_id) DO UPDATE SET "
        "display_name = COALESCE(excluded.display_name, users.display_name), is_admin = excluded.is_admin",
        (str(telegram_user_id), display_name, int(is_admin), to_iso(now)),
    )
    return get_user_by_telegram(conn, telegram_user_id)


def get_user(conn, user_id: int) -> dict | None:
    return row(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)))


def get_user_by_telegram(conn, telegram_user_id) -> dict | None:
    return row(conn.execute("SELECT * FROM users WHERE telegram_user_id = ?", (str(telegram_user_id),)))


def list_users(conn) -> list[dict]:
    return rows(conn.execute("SELECT * FROM users ORDER BY id"))


def set_new_movie_alert(conn, user_id: int, on: bool) -> None:
    conn.execute("UPDATE users SET new_movie_alert = ? WHERE id = ?", (int(on), user_id))


# ── 채널 ──

def upsert_channel(conn, user_id: int, kind: str, address: str, now: datetime, *, config: dict | None = None, label: str | None = None) -> dict:
    if kind not in CHANNEL_KINDS:
        raise ValueError(f"알 수 없는 채널 종류: {kind}")
    # 같은 기기/구독(address)이 다른 사용자로 다시 등록되면 소유자를 옮긴다(기기 주인이 바뀐 경우).
    conn.execute(
        "INSERT INTO channels (user_id, kind, address, config, label, enabled, created_at) VALUES (?, ?, ?, ?, ?, 1, ?) "
        "ON CONFLICT (kind, address) DO UPDATE SET user_id = excluded.user_id, config = excluded.config, "
        "label = COALESCE(excluded.label, channels.label), enabled = 1, last_error = NULL",
        (user_id, kind, address, json.dumps(config) if config is not None else None, label, to_iso(now)),
    )
    return row(conn.execute("SELECT * FROM channels WHERE kind = ? AND address = ?", (kind, address)))


def list_channels(conn, user_id: int, *, enabled_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM channels WHERE user_id = ?"
    if enabled_only:
        sql += " AND enabled = 1"
    return rows(conn.execute(sql + " ORDER BY id", (user_id,)))


def get_channel(conn, channel_id: int) -> dict | None:
    return row(conn.execute("SELECT * FROM channels WHERE id = ?", (channel_id,)))


def set_channel_enabled(conn, channel_id: int, enabled: bool, *, error: str | None = None) -> None:
    conn.execute("UPDATE channels SET enabled = ?, last_error = COALESCE(?, last_error) WHERE id = ?", (int(enabled), error, channel_id))


def delete_channel(conn, channel_id: int) -> None:
    conn.execute("DELETE FROM channels WHERE id = ?", (channel_id,))


def mark_channel_result(conn, channel_id: int, now: datetime, error: str | None) -> None:
    if error is None:
        conn.execute("UPDATE channels SET last_success_at = ?, last_error = NULL WHERE id = ?", (to_iso(now), channel_id))
    else:
        conn.execute("UPDATE channels SET last_error = ? WHERE id = ?", (error[:500], channel_id))


# ── 일회용 연결 코드 (/link) ──

def create_link_code(conn, user_id: int, now: datetime, ttl_sec: int) -> str:
    """6자리 숫자 코드. 같은 사용자의 이전 미사용 코드는 무효화한다. 현재 유효한 다른 코드와 겹치지 않게 뽑는다."""
    with tx(conn):
        conn.execute("UPDATE auth_codes SET used_at = ? WHERE user_id = ? AND used_at IS NULL", (to_iso(now), user_id))
        for _ in range(20):
            code = f"{secrets.randbelow(1_000_000):06d}"
            clash = row(conn.execute(
                "SELECT id FROM auth_codes WHERE code_hash = ? AND used_at IS NULL AND expires_at > ?",
                (_hash(code), to_iso(now)),
            ))
            if not clash:
                break
        else:
            raise RuntimeError("코드 생성 실패")
        conn.execute(
            "INSERT INTO auth_codes (user_id, code_hash, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (user_id, _hash(code), to_iso(now + timedelta(seconds=ttl_sec)), to_iso(now)),
        )
    return code


def consume_link_code(conn, code: str, now: datetime) -> int | None:
    """유효한 코드면 사용 처리하고 user_id를 돌려준다. 만료·사용됨·없음이면 None."""
    if not (len(code) == 6 and code.isdigit()):
        return None
    with tx(conn):
        r = row(conn.execute(
            "SELECT id, user_id FROM auth_codes WHERE code_hash = ? AND used_at IS NULL AND expires_at > ? ORDER BY id DESC",
            (_hash(code), to_iso(now)),
        ))
        if not r:
            return None
        conn.execute("UPDATE auth_codes SET used_at = ? WHERE id = ?", (to_iso(now), r["id"]))
    return r["user_id"]


# ── 액세스 토큰 ──

def issue_token(conn, user_id: int, name: str | None, now: datetime) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO api_tokens (user_id, token_hash, name, created_at) VALUES (?, ?, ?, ?)",
        (user_id, _hash(token), name, to_iso(now)),
    )
    return token


def resolve_token(conn, token: str, now: datetime) -> dict | None:
    """토큰 → (토큰 행 + 사용자). 폐기된 토큰은 None."""
    r = row(conn.execute(
        "SELECT t.id AS token_id, u.* FROM api_tokens t JOIN users u ON u.id = t.user_id "
        "WHERE t.token_hash = ? AND t.revoked_at IS NULL",
        (_hash(token),),
    ))
    if r:
        conn.execute("UPDATE api_tokens SET last_used_at = ? WHERE id = ?", (to_iso(now), r["token_id"]))
    return r


def revoke_token(conn, token_id: int, now: datetime) -> None:
    conn.execute("UPDATE api_tokens SET revoked_at = ? WHERE id = ?", (to_iso(now), token_id))
