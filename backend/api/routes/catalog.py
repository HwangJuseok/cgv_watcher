"""카탈로그 조회·검색·추가.

영화 목록을 자동으로 가져오는 CGV 요청은 쓰지 않는다(허용된 요청은 searchSchByMov 하나).
그래서 영화·극장은 여기서 직접 추가하고, 이름은 감시 중 실제 응답으로 확인·보정된다.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ...core.db import tx
from ...core.screens import SCREEN_TYPES, SPECIAL_TYPES
from ...core.store import catalog
from ...core.timeutil import utcnow
from ..deps import admin_user, current_user, get_conn
from ..schemas import MovieIn, TheaterIn, TheaterUpdate

router = APIRouter(prefix="/catalog", tags=["catalog"])


def movie_out(m: dict) -> dict:
    return {k: m[k] for k in ("movie_no", "name", "source", "active", "name_verified", "first_special_seen_at",
                              "last_showtime_date", "created_at")} | {"active": bool(m["active"]), "name_verified": bool(m["name_verified"])}


def theater_out(t: dict) -> dict:
    return {
        "code": t["code"], "name": t["name"], "region": t["region"], "resp_site_no": t["resp_site_no"],
        "name_verified": bool(t["name_verified"]), "code_mismatch": bool(t["code_mismatch"]),
        "last_verified_at": t["last_verified_at"],
    }


@router.get("/movies")
def movies(q: str | None = None, include_inactive: bool = False, user=Depends(current_user), conn=Depends(get_conn)):
    return [movie_out(m) for m in catalog.list_movies(conn, q=q, active_only=not include_inactive)]


@router.post("/movies", status_code=201)
def add_movie(body: MovieIn, user=Depends(current_user), conn=Depends(get_conn)):
    with tx(conn):
        m, created = catalog.add_movie(conn, body.movie_no, body.name, "manual", utcnow(), user["id"])
    return {"created": created, "movie": movie_out(m)}


@router.get("/theaters")
def theaters(q: str | None = None, region: str | None = None, user=Depends(current_user), conn=Depends(get_conn)):
    return [theater_out(t) for t in catalog.list_theaters(conn, q=q, region=region)]


@router.get("/regions")
def regions(user=Depends(current_user), conn=Depends(get_conn)):
    out: dict[str, int] = {}
    for t in catalog.list_theaters(conn):
        key = t["region"] or "미분류"
        out[key] = out.get(key, 0) + 1
    return [{"region": k, "theaters": v} for k, v in sorted(out.items())]


@router.post("/theaters", status_code=201)
def add_theater(body: TheaterIn, user=Depends(current_user), conn=Depends(get_conn)):
    with tx(conn):
        t, created = catalog.add_theater(conn, body.code, body.name, body.region, utcnow(), user["id"])
    return {"created": created, "theater": theater_out(t)}


@router.patch("/theaters/{code}")
def update_theater(code: str, body: TheaterUpdate, user=Depends(admin_user), conn=Depends(get_conn)):
    if not catalog.get_theater(conn, code):
        raise HTTPException(404, "없는 극장")
    catalog.update_theater(conn, code, utcnow(), name=body.name, region=body.region)
    return theater_out(catalog.get_theater(conn, code))


@router.get("/theaters/{code}/screens")
def screens(code: str, user=Depends(current_user), conn=Depends(get_conn)):
    return catalog.list_screens(conn, code)


@router.get("/screen-types")
def screen_types(user=Depends(current_user)):
    return [{"code": k, "label": v, "special": k in SPECIAL_TYPES} for k, v in SCREEN_TYPES.items()]
