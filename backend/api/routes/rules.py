"""감시 규칙 CRUD. 봇·앱·웹이 모두 같은 테이블을 쓰므로 어디서 바꿔도 똑같이 보인다."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ...core.db import tx
from ...core.status import block_info, rule_view
from ...core.store import catalog
from ...core.store import rules as rule_store
from ...core.store.rules import RuleError
from ...core.timeutil import utcnow
from ..deps import current_user, get_conn, get_settings
from ..schemas import RuleIn, RulePatch

router = APIRouter(prefix="/rules", tags=["rules"])


def _own(conn, rule_id: int, user: dict):
    r = rule_store.get(conn, rule_id)
    if not r or r.user_id != user["id"]:
        raise HTTPException(404, "규칙을 찾을 수 없습니다")
    return r


def _views(conn, rules, settings):
    now = utcnow()
    movies = catalog.movies_by_no(conn)
    theaters = {t["code"]: t for t in catalog.list_theaters(conn)}
    block = block_info(conn, now)
    return [rule_view(conn, r, settings, now, movies=movies, theaters=theaters, block=block) for r in rules]


@router.get("")
def list_rules(user=Depends(current_user), conn=Depends(get_conn), settings=Depends(get_settings)):
    return _views(conn, rule_store.list_for_user(conn, user["id"]), settings)


@router.post("", status_code=201)
def create_rule(body: RuleIn, user=Depends(current_user), conn=Depends(get_conn), settings=Depends(get_settings)):
    try:
        with tx(conn):
            r = rule_store.create(conn, user["id"], "api", utcnow(), **_fields(body.model_dump()))
    except RuleError as e:
        raise HTTPException(422, str(e))
    return _views(conn, [r], settings)[0]


@router.get("/{rule_id}")
def get_rule(rule_id: int, user=Depends(current_user), conn=Depends(get_conn), settings=Depends(get_settings)):
    return _views(conn, [_own(conn, rule_id, user)], settings)[0]


@router.patch("/{rule_id}")
def patch_rule(rule_id: int, body: RulePatch, user=Depends(current_user), conn=Depends(get_conn), settings=Depends(get_settings)):
    r = _own(conn, rule_id, user)
    given = body.model_dump(exclude_unset=True)
    status = given.pop("status", None)
    now = utcnow()
    try:
        with tx(conn):
            if given:
                merged = {
                    "movie_mode": r.movie_mode, "movies": r.movies, "theaters": r.theaters,
                    "screen_types": r.screen_types, "date_cond": r.date_cond.to_dict(),
                    "time_from": r.time_from, "time_to": r.time_to, "notify_mode": r.notify_mode,
                }
                merged.update(given)
                rule_store.update(conn, rule_id, now, **_fields(merged))
            if status:
                rule_store.set_status(conn, rule_id, status, now)
    except RuleError as e:
        raise HTTPException(422, str(e))
    return _views(conn, [rule_store.get(conn, rule_id)], settings)[0]


@router.delete("/{rule_id}")
def delete_rule(rule_id: int, user=Depends(current_user), conn=Depends(get_conn)):
    _own(conn, rule_id, user)
    rule_store.delete(conn, rule_id)
    return {"ok": True}


def _fields(d: dict) -> dict:
    dc = d["date_cond"]
    if hasattr(dc, "model_dump"):
        dc = dc.model_dump()
    return {
        "movie_mode": d["movie_mode"], "movies": d.get("movies") or [], "theaters": d["theaters"],
        "screen_types": d["screen_types"], "date_cond": {k: v for k, v in dc.items() if v is not None},
        "time_from": d.get("time_from"), "time_to": d.get("time_to"), "notify_mode": d["notify_mode"],
    }
