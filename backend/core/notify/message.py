"""알림 메시지 만들기.

알림 하나에 영화, 극장, 날짜, 상영관, 회차 시간, 예매 링크를 넣는다.
짧은 시간에 여러 건이 쌓이면 한 메시지로 묶는다(Message.items가 여러 개).

예매 링크: 기존 링크(m.cgv.co.kr/Schedule/?tc=..&d=..)는 2026-12-05 확인 결과 302→301로 cgv.co.kr 메인으로
리다이렉트되어 극장·날짜가 사라진다. 딥링크 형식은 확인하지 못했으므로 BOOKING_URL_TEMPLATE 설정값으로 둔다.
템플릿에서 {movie_no} {theater_code} {date} 를 쓸 수 있다. 기본값은 동작이 확인된 https://cgv.co.kr/.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..screens import label
from ..timeutil import fmt_date_ko, fmt_hhmm, parse_ymd


@dataclass
class Item:
    kind: str
    title: str
    lines: list[str]
    url: str | None = None


@dataclass
class Message:
    title: str
    body: str  # 텔레그램용 전체 텍스트
    short: str  # 푸시 알림 본문(짧게)
    url: str | None
    items: list[Item] = field(default_factory=list)


def booking_url(template: str, movie_no: str | None, theater_code: str | None, scn_date: str | None) -> str:
    try:
        return template.format(movie_no=movie_no or "", theater_code=theater_code or "", date=scn_date or "")
    except (KeyError, IndexError, ValueError):
        return template


def _showtime_text(s: dict) -> str:
    seats = f"잔여 {s['free_seats']}" + (f"/{s['total_seats']}" if s.get("total_seats") else "")
    name = f" {s['screen_name']}" if s.get("screen_name") else ""
    return f"{fmt_hhmm(s['start_tm'])}{name} ({seats})"


def build_item(n: dict, names: dict, template: str) -> Item:
    """n: due_notifications() 행 하나. names: {'movies': {...}, 'theaters': {...}}"""
    kind = n["event_kind"]
    p = n["event_payload"]
    if kind in ("opened", "new_showtime"):
        movie = names["movies"].get(p["movie_no"], p["movie_no"])
        theater = names["theaters"].get(p["theater_code"], p["theater_code"])
        day = fmt_date_ko(parse_ymd(p["scn_date"]))
        shows = (n.get("detail") or {}).get("showtimes") or p.get("showtimes") or []
        head = {"opened": "예매 오픈", "new_showtime": "회차 추가"}[kind]
        if (kind == "opened" and p.get("initial")) or (n.get("detail") or {}).get("already_open"):
            head = "이미 예매 가능"
        title = f"{head}: {movie} {label(p['screen_type'])}"
        lines = [f"{theater} · {day}"] + [f"  {_showtime_text(s)}" for s in shows]
        url = booking_url(template, p["movie_no"], p["theater_code"], p["scn_date"])
        return Item(kind, title, lines, url)
    if kind == "new_movie":
        types = ", ".join(label(t) for t in p.get("screen_types", []))
        return Item(kind, f"새 특별관 영화: {p.get('movie_name') or p.get('movie_no')}",
                    [f"CGV 특별관 목록에 등록됨: {types}"], None)
    if kind == "rule_expired":
        return Item(kind, "감시 규칙 만료", [p.get("summary", ""), p.get("reason", "")], None)
    if kind == "test":
        return Item(kind, "테스트 알림", ["이 채널로 알림이 잘 도착합니다."], None)
    return Item(kind, kind, [], None)


def build_message(items: list[Item]) -> Message:
    if len(items) == 1:
        it = items[0]
        body = "\n".join([f"🎟 {it.title}", *it.lines] + ([f"예매: {it.url}"] if it.url else []))
        short = " / ".join(x.strip() for x in it.lines[:2])
        return Message(title=it.title, body=body, short=short, url=it.url, items=items)
    parts = [f"🎟 알림 {len(items)}건"]
    for it in items:
        parts.append("")
        parts.append(f"■ {it.title}")
        parts.extend(it.lines)
        if it.url:
            parts.append(f"예매: {it.url}")
    first_url = next((it.url for it in items if it.url), None)
    title = f"알림 {len(items)}건: " + ", ".join(it.title for it in items[:2]) + (" 외" if len(items) > 2 else "")
    return Message(title=title, body="\n".join(parts), short=items[0].title, url=first_url, items=items)
