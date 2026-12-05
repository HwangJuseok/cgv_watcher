"""카탈로그 조회·검색 (읽기 전용).

극장·영화는 worker의 카탈로그 동기화(CGV 목록 요청, 하루 1~2회)로만 들어온다. 코드를 직접 넣는 API는 없다.
극장은 지역 → 극장 순으로 고르거나 이름으로 검색한다.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends

from ...core.screens import SCREEN_TYPES, SPECIAL_TYPES, VERIFICATION
from ...core.store import catalog
from ..deps import current_user, get_conn

router = APIRouter(prefix="/catalog", tags=["catalog"])


def movie_out(m: dict) -> dict:
    return {
        "movie_no": m["movie_no"], "name": m["name"], "active": bool(m["active"]),
        "special_types": json.loads(m["special_types"] or "[]"), "booking_rate": m["booking_rate"],
        "needs_review": bool(m["needs_review"]), "source": m["source"], "last_synced_at": m["last_synced_at"],
    }


def theater_out(t: dict) -> dict:
    return {
        "code": t["code"], "name": t["name"], "region_cd": t["region_cd"], "region": t["region"],
        "active": bool(t["active"]), "needs_review": bool(t["needs_review"]), "last_synced_at": t["last_synced_at"],
    }


@router.get("/movies")
def movies(q: str | None = None, special: str | None = None, include_inactive: bool = False,
           user=Depends(current_user), conn=Depends(get_conn)):
    """영화 검색. special=IMAX 처럼 주면 CGV 특별관 목록에서 그 종류가 확인된 영화만."""
    return [movie_out(m) for m in catalog.list_movies(conn, q=q, active_only=not include_inactive, special=special)]


@router.get("/regions")
def regions(user=Depends(current_user), conn=Depends(get_conn)):
    return catalog.list_regions(conn)


@router.get("/theaters")
def theaters(q: str | None = None, region: str | None = None, user=Depends(current_user), conn=Depends(get_conn)):
    """region = 지역 코드(/catalog/regions의 code). q = 이름 검색."""
    return [theater_out(t) for t in catalog.list_theaters(conn, q=q, region_cd=region)]


@router.get("/theaters/{code}/screens")
def screens(code: str, user=Depends(current_user), conn=Depends(get_conn)):
    """회차 응답에서 확인된 이 극장의 상영관(번호·이름·종류)."""
    return catalog.list_screens(conn, code)


@router.get("/screen-types")
def screen_types(user=Depends(current_user)):
    return [{"code": k, "label": v, "special": k in SPECIAL_TYPES, "verified": VERIFICATION[k][0],
             "evidence": VERIFICATION[k][1]} for k, v in SCREEN_TYPES.items()]
