"""요청 본문 스키마."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ExchangeIn(BaseModel):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
    device_name: str | None = Field(default=None, max_length=60)


class MeUpdate(BaseModel):
    new_movie_alert: bool | None = None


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
