"""알림 채널 등록·해제·on/off. 텔레그램 채널은 봇 /start 에서 만들어지고 여기서는 켜고 끌 수만 있다."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ...core.store import users as user_store
from ...core.timeutil import utcnow
from ..deps import current_user, get_conn, get_settings
from ..schemas import ChannelIn, ChannelPatch

router = APIRouter(prefix="/channels", tags=["channels"])


def channel_out(c: dict) -> dict:
    addr = c["address"]
    masked = addr if c["kind"] == "telegram" else f"{addr[:12]}…{addr[-6:]}"
    return {
        "id": c["id"], "kind": c["kind"], "address": masked, "label": c["label"], "enabled": bool(c["enabled"]),
        "created_at": c["created_at"], "last_success_at": c["last_success_at"], "last_error": c["last_error"],
    }


def _own(conn, channel_id: int, user: dict) -> dict:
    c = user_store.get_channel(conn, channel_id)
    if not c or c["user_id"] != user["id"]:
        raise HTTPException(404, "채널을 찾을 수 없습니다")
    return c


@router.get("")
def list_channels(user=Depends(current_user), conn=Depends(get_conn)):
    return [channel_out(c) for c in user_store.list_channels(conn, user["id"])]


@router.post("", status_code=201)
def register(body: ChannelIn, user=Depends(current_user), conn=Depends(get_conn)):
    if body.kind == "webpush":
        cfg = body.config or {}
        if cfg.get("endpoint") != body.address or not (cfg.get("keys") or {}).get("p256dh"):
            raise HTTPException(422, "웹 푸시 구독 객체(config)가 올바르지 않습니다")
    c = user_store.upsert_channel(conn, user["id"], body.kind, body.address, utcnow(), config=body.config, label=body.label)
    return channel_out(c)


@router.patch("/{channel_id}")
def toggle(channel_id: int, body: ChannelPatch, user=Depends(current_user), conn=Depends(get_conn)):
    _own(conn, channel_id, user)
    user_store.set_channel_enabled(conn, channel_id, body.enabled)
    return channel_out(user_store.get_channel(conn, channel_id))


@router.delete("/{channel_id}")
def unregister(channel_id: int, user=Depends(current_user), conn=Depends(get_conn)):
    c = _own(conn, channel_id, user)
    if c["kind"] == "telegram":
        raise HTTPException(400, "텔레그램 채널은 삭제 대신 끄기만 할 수 있습니다(로그인 신원이기 때문)")
    user_store.delete_channel(conn, channel_id)
    return {"ok": True}


@router.get("/webpush/vapid-public-key")
def vapid_key(user=Depends(current_user), settings=Depends(get_settings)):
    return {"enabled": settings.webpush_enabled, "public_key": settings.vapid_public_key}
