"""인증: 텔레그램 봇 /link 코드 → 액세스 토큰. 비밀번호 없음."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from ...core.db import tx
from ...core.store import users as user_store
from ...core.timeutil import utcnow
from ..deps import current_user, get_conn
from ..schemas import ExchangeIn, MeUpdate

router = APIRouter(prefix="/auth", tags=["auth"])
me_router = APIRouter(tags=["me"])


def user_out(u: dict) -> dict:
    return {
        "id": u["id"],
        "telegram_user_id": u["telegram_user_id"],
        "display_name": u["display_name"],
        "is_admin": bool(u["is_admin"]),
        "new_movie_alert": bool(u["new_movie_alert"]),
    }


@router.post("/exchange")
def exchange(body: ExchangeIn, request: Request, conn=Depends(get_conn)):
    limiter = request.app.state.attempts
    ip = request.client.host if request.client else "?"
    if not limiter.allowed(ip):
        raise HTTPException(429, "시도가 너무 많습니다. 잠시 후 다시 시도하세요.")
    now = utcnow()
    user_id = user_store.consume_link_code(conn, body.code, now)
    if user_id is None:
        limiter.fail(ip)
        raise HTTPException(400, "코드가 틀렸거나 만료됐습니다. 텔레그램 봇에서 /link 로 새 코드를 받으세요.")
    with tx(conn):
        token = user_store.issue_token(conn, user_id, body.device_name, now)
    return {"token": token, "user": user_out(user_store.get_user(conn, user_id))}


@router.get("/me")
def me(user=Depends(current_user)):
    return user_out(user)


@router.post("/logout")
def logout(user=Depends(current_user), conn=Depends(get_conn)):
    user_store.revoke_token(conn, user["token_id"], utcnow())
    return {"ok": True}


@me_router.patch("/me")
def update_me(body: MeUpdate, user=Depends(current_user), conn=Depends(get_conn)):
    if body.new_movie_alert is not None:
        user_store.set_new_movie_alert(conn, user["id"], body.new_movie_alert)
    return user_out(user_store.get_user(conn, user["id"]))
