"""요청 본문 스키마."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ExchangeIn(BaseModel):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
    device_name: str | None = Field(default=None, max_length=60)


class MeUpdate(BaseModel):
    new_movie_alert: bool | None = None


class MovieIn(BaseModel):
    movie_no: str = Field(pattern=r"^\d{6,10}$", description="CGV 영화 코드 (movNo)")
    name: str = Field(min_length=1, max_length=100)


class TheaterIn(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9]{4}$", description="요청에 쓰는 극장 코드 (siteNo)")
    name: str = Field(min_length=1, max_length=60)
    region: str | None = Field(default=None, max_length=20)


class TheaterUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    region: str | None = Field(default=None, max_length=20)


class DateCondIn(BaseModel):
    kind: Literal["all", "range", "dates", "weekends", "weekdays"]
    start: str | None = Field(default=None, pattern=r"^\d{8}$")
    end: str | None = Field(default=None, pattern=r"^\d{8}$")
    dates: list[str] | None = None
    weekdays: list[int] | None = None


class RuleIn(BaseModel):
    movie_mode: Literal["list", "all_new"] = "list"
    movies: list[str] = []
    theaters: list[str]
    screen_types: list[str]
    date_cond: DateCondIn
    time_from: str | None = None
    time_to: str | None = None
    notify_mode: Literal["once", "every"] = "once"


class RulePatch(BaseModel):
    movie_mode: Literal["list", "all_new"] | None = None
    movies: list[str] | None = None
    theaters: list[str] | None = None
    screen_types: list[str] | None = None
    date_cond: DateCondIn | None = None
    time_from: str | None = None
    time_to: str | None = None
    notify_mode: Literal["once", "every"] | None = None
    status: Literal["active", "paused"] | None = None


class ChannelIn(BaseModel):
    kind: Literal["apns", "webpush"]
    address: str = Field(min_length=10, max_length=2000, description="APNs 기기 토큰 또는 웹 푸시 endpoint")
    config: dict | None = Field(default=None, description="웹 푸시 구독 객체(endpoint, keys)")
    label: str | None = Field(default=None, max_length=60)


class ChannelPatch(BaseModel):
    enabled: bool


class GradeConfirm(BaseModel):
    grade_cd: str = Field(min_length=1, max_length=10)
    movknd: str = Field(default="", max_length=40, description="movkndDsplNm 값 (예: 'SCREENX 2D')")
    screen_type: str
