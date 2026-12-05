"""bot 프로세스: 텔레그램 봇 (규칙 등록·조회·삭제, 앱·웹 연결 코드).

실행: python -m backend.bot
알림 발송은 worker가 Bot API로 직접 하므로, 이 프로세스가 죽어도 알림은 끊기지 않는다.

명령
  /start   사용자·텔레그램 채널 등록, 도움말
  /new     감시 규칙 만들기 (영화 → 극장 → 상영관 → 날짜 → 시간대 → 알림 방식)
  /list    내 규칙과 상태
  /delete  규칙 삭제
  /link    앱·웹 로그인용 6자리 코드 (5분, 1회용). WEB_BASE_URL이 있으면 원탭 로그인 링크도 함께
  /test    켜 둔 모든 채널로 테스트 알림 (실제 발송은 worker)
"""
from __future__ import annotations

import json
import logging
from datetime import timedelta

from urllib.parse import quote

from telegram import BotCommand, InlineKeyboardButton as B, InlineKeyboardMarkup, LinkPreviewOptions, ReplyKeyboardRemove, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from ..core import matcher
from ..core.config import load_settings
from ..core.db import open_db, tx
from ..core.logsetup import setup_logging
from ..core.dates import DateCondition, describe
from ..core.notify.telegram import split_text
from ..core.screens import SCREEN_TYPES, label
from ..core.status import block_info, rule_view
from ..core.store import catalog
from ..core.store import rules as rule_store
from ..core.store import users as user_store
from ..core.store.rules import RuleError
from ..core.timeutil import WEEKDAY_KO, fmt_date_ko, local_today, parse_ymd, utcnow, ymd

log = logging.getLogger("cgv.bot")

PAGE = 8
LEGACY_BUTTON_TEXT = "🎬 새로운 예매 알림 설정"  # 이전 봇의 하단 버튼. 누르면 새 위저드로 안내
STATE_LABEL = {"watching": "🔎 감시 중", "partial_open": "🟢 일부 오픈", "expired": "⌛ 만료", "paused": "⏸ 일시 중지",
               "blocked": "⛔ 차단 대기", "needs_review": "⚠️ 확인 필요"}
TIME_PRESETS = [None, "1200", "1500", "1800", "2000"]


def _settings(ctx: ContextTypes.DEFAULT_TYPE):
    return ctx.application.bot_data["settings"]


def _conn(ctx: ContextTypes.DEFAULT_TYPE):
    return ctx.application.bot_data["conn"]


def ensure_user(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> dict:
    s, conn = _settings(ctx), _conn(ctx)
    tg = update.effective_user
    now = utcnow()
    with tx(conn):
        u = user_store.upsert_telegram_user(conn, str(tg.id), tg.full_name, str(tg.id) in s.admin_telegram_ids, now)
        chat = update.effective_chat
        if chat and chat.type == "private" and not any(
            c["kind"] == "telegram" and c["address"] == str(chat.id) for c in user_store.list_channels(conn, u["id"])
        ):
            user_store.upsert_channel(conn, u["id"], "telegram", str(chat.id), now, label="텔레그램")
    return u


# ── 기본 명령 ──

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = ensure_user(update, ctx)
    await update.effective_message.reply_text(
        "CGV 특별관 예매 오픈 알림 봇입니다.\n\n"
        "/new  감시 규칙 만들기\n/list  내 규칙과 상태\n/delete  규칙 삭제\n/link  앱·웹 로그인 코드 받기\n/test  테스트 알림 보내기\n\n"
        f"텔레그램 ID: {update.effective_user.id}" + (" (관리자)" if u["is_admin"] else ""),
        reply_markup=ReplyKeyboardRemove(),
    )


async def cmd_link(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = ensure_user(update, ctx)
    s = _settings(ctx)
    code = user_store.create_link_code(_conn(ctx), u["id"], utcnow(), s.link_code_ttl_sec)
    text = (f"로그인 코드: {code}\n{s.link_code_ttl_sec // 60}분 안에 앱·웹의 로그인 화면에 입력하세요. 한 번만 쓸 수 있습니다.\n"
            "이 코드를 다른 사람에게 보여주지 마세요.")
    if s.web_base_url:
        # 원탭 로그인: 같은 코드를 담은 링크. 코드와 링크 중 하나를 쓰면 둘 다 무효가 된다(5분 만료, 1회용).
        # 링크 미리보기는 끈다(미리보기 서버가 주소를 열어도 교환은 화면의 스크립트가 하므로 코드가 쓰이진 않지만, 노출을 줄이려고).
        text += f"\n\n원탭 로그인(이 기기 브라우저로 열기):\n{s.web_base_url}/login?code={quote(code)}"
    await update.effective_message.reply_text(text, link_preview_options=LinkPreviewOptions(is_disabled=True))


async def cmd_test(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """켜 둔 모든 채널로 테스트 알림을 예약한다. API의 테스트 알림과 같은 경로(worker 발송 루프)로 나간다."""
    u = ensure_user(update, ctx)
    conn = _conn(ctx)
    if not user_store.list_channels(conn, u["id"], enabled_only=True):
        await update.effective_message.reply_text("켜져 있는 알림 채널이 없습니다. 웹 설정에서 채널을 켜 주세요.")
        return
    _, n = matcher.queue_test(conn, u["id"], _settings(ctx), utcnow())
    await update.effective_message.reply_text(
        f"테스트 알림을 채널 {n}곳으로 보냈습니다. 몇 초 안에 도착하지 않으면 /list 또는 웹 알림 내역에서 상태를 확인하세요."
    )


async def cmd_list(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = ensure_user(update, ctx)
    conn, s = _conn(ctx), _settings(ctx)
    rules = rule_store.list_for_user(conn, u["id"])
    if not rules:
        await update.effective_message.reply_text("등록된 규칙이 없습니다. /new 로 만들어 보세요.")
        return
    now = utcnow()
    block = block_info(conn, now)
    parts = []
    for r in rules:
        v = rule_view(conn, r, s, now, block=block)
        parts.append(format_rule(v, s))
    for chunk in split_text("\n\n".join(parts)):  # 텔레그램 4096자 제한
        await update.effective_message.reply_text(chunk)


def format_rule(v: dict, s) -> str:
    movies = "새로 등록되는 특별관 영화 전부" if v["movie_mode"] == "all_new" else ", ".join(v["movie_names"])
    lines = [
        f"#{v['id']} {STATE_LABEL.get(v['state'], v['state'])}",
        f"🎬 {movies}",
        f"🏢 {', '.join(v['theater_names'])}",
        f"🎥 {', '.join(v['screen_type_labels'])}",
        f"📅 {v['date_desc']}" + (f" · {_time_desc(v['time_from'], v['time_to'])}" if v["time_from"] or v["time_to"] else ""),
        f"🔔 {'조합별 첫 오픈만' if v['notify_mode'] == 'once' else '새 회차마다'}",
    ]
    if v["expired_reason"]:
        lines.append(f"사유: {v['expired_reason']}")
    for wn in v["warnings"][:5]:
        lines.append(f"  ⚠️ {wn['message']}")
    for o in v["open"][:5]:
        times = ", ".join(f"{x['start_tm'][:2]}:{x['start_tm'][2:]}" for x in o["showtimes"])
        lines.append(f"  🟢 {fmt_date_ko(parse_ymd(o['scn_date']))} {label(o['screen_type'])} {times}")
    if v["last_checked_at"]:
        from ..core.timeutil import from_iso

        lines.append(f"마지막 확인: {from_iso(v['last_checked_at']).astimezone(s.tz):%m/%d %H:%M}")
    return "\n".join(lines)


def _time_desc(tf, tt) -> str:
    if tf and tt:
        return f"{tf[:2]}:{tf[2:]}~{tt[:2]}:{tt[2:]}"
    if tf:
        return f"{tf[:2]}:{tf[2:]} 이후"
    return f"{tt[:2]}:{tt[2:]} 이전"


async def cmd_delete(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = ensure_user(update, ctx)
    rules = rule_store.list_for_user(_conn(ctx), u["id"])
    if not rules:
        await update.effective_message.reply_text("삭제할 규칙이 없습니다.")
        return
    movies = catalog.movies_by_no(_conn(ctx))
    kb = []
    for r in rules:
        name = "새 특별관 영화 전부" if r.movie_mode == "all_new" else ", ".join(movies.get(m, {}).get("name", m) for m in r.movies)
        kb.append([B(f"#{r.id} {name[:24]} · {describe(r.date_cond)[:16]}", callback_data=f"del|{r.id}")])
    await update.effective_message.reply_text("삭제할 규칙을 고르세요.", reply_markup=InlineKeyboardMarkup(kb))


async def on_delete_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    u = ensure_user(update, ctx)
    conn = _conn(ctx)
    action, _, arg = q.data.partition("|")
    if action == "delno":
        await q.edit_message_text("삭제를 취소했습니다.")
        return
    r = rule_store.get(conn, int(arg))
    if not r or r.user_id != u["id"]:
        await q.edit_message_text("규칙을 찾을 수 없습니다(이미 삭제됨).")
        return
    if action == "del":
        await q.edit_message_text(f"규칙 #{r.id} 를 삭제할까요?", reply_markup=InlineKeyboardMarkup(
            [[B("삭제", callback_data=f"delok|{r.id}"), B("취소", callback_data="delno|")]]))
    elif action == "delok":
        rule_store.delete(conn, r.id)
        await q.edit_message_text(f"규칙 #{r.id} 를 삭제했습니다.")


# ── 규칙 만들기 위저드 ──

def _new_wiz() -> dict:
    return {"step": "mv", "page": 0, "q": None, "region": None, "movies": [], "all_new": False, "theaters": [], "screens": [],
            "date_kind": None, "dates": [], "weekdays": [], "start": None, "end": None, "time_from": None, "notify": "once"}


async def cmd_new(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ensure_user(update, ctx)
    ctx.user_data["wiz"] = _new_wiz()
    text, kb = render(ctx)
    await update.effective_message.reply_text(text, reply_markup=kb)


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """위저드의 영화·극장 단계에서 보낸 글자는 이름 검색으로 쓴다."""
    w = ctx.user_data.get("wiz")
    text = (update.effective_message.text or "").strip()
    if text == LEGACY_BUTTON_TEXT:
        await on_legacy_text(update, ctx)
        return
    if not w or w["step"] not in ("mv", "th") or not text:
        await update.effective_message.reply_text("/new 로 감시 규칙을 만들 수 있습니다. /help 로 명령을 볼 수 있습니다.")
        return
    w["q"], w["page"] = text[:30], 0
    body, kb = render(ctx)
    await update.effective_message.reply_text(body, reply_markup=kb)


async def on_legacy_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text("봇이 새 버전으로 바뀌었습니다. 하단 버튼 대신 명령을 써 주세요.", reply_markup=ReplyKeyboardRemove())
    await cmd_new(update, ctx)


def _toggle(lst: list, v):
    if v in lst:
        lst.remove(v)
    else:
        lst.append(v)


def _paged(items: list[tuple[str, str]], selected: list, page: int, prefix: str, cols: int = 1) -> list[list[B]]:
    size = 20 if cols > 1 else PAGE  # 영화 8개(1열, 이름이 길다), 극장 20개(2열)
    start = page * size
    btns = [B(("✅ " if key in selected else "") + text, callback_data=f"w|{prefix}|{key}") for key, text in items[start:start + size]]
    rows = [btns[i:i + cols] for i in range(0, len(btns), cols)]
    nav = []
    if page > 0:
        nav.append(B("◀ 이전", callback_data="w|pg|-1"))
    if start + size < len(items):
        nav.append(B(f"다음 ▶ ({page + 2}/{(len(items) + size - 1) // size})", callback_data="w|pg|1"))
    if nav:
        rows.append(nav)
    return rows


def _day_grid(days: list, selected: list, prefix: str) -> list[list[B]]:
    rows, row = [], []
    for d in days:
        key = ymd(d)
        row.append(B(("✅" if key in selected else "") + fmt_date_ko(d), callback_data=f"w|{prefix}|{key}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return rows


def render(ctx) -> tuple[str, InlineKeyboardMarkup]:
    w = ctx.user_data["wiz"]
    conn, s = _conn(ctx), _settings(ctx)
    step = w["step"]
    cancel = [B("취소", callback_data="w|x|")]
    today = local_today(utcnow(), s.tz)
    days = [today + timedelta(days=i) for i in range(s.horizon_days)]

    if step == "mv":
        movies = catalog.list_movies(conn, active_only=True, q=w["q"])
        kb = [] if w["q"] else [[B(("✅ " if w["all_new"] else "") + "✨ 새로 등록되는 특별관 영화 전부", callback_data="w|an|")]]
        items = []
        for m in movies:
            sp = json.loads(m["special_types"] or "[]")
            items.append((m["movie_no"], m["name"] + (f" · {'/'.join(label(x) for x in sp)}" if sp else "")))
        kb += _paged(items, w["movies"], w["page"], "mv")
        if w["q"]:
            kb.append([B(f"🔍 '{w['q']}' 검색 해제", callback_data="w|qx|")])
        if w["movies"] or w["all_new"]:
            kb.append([B(f"다음 단계 ➡️ (선택 {len(w['movies'])}편{' + 새 특별관 영화' if w['all_new'] else ''})",
                         callback_data="w|go|th")])
        kb.append(cancel)
        if not catalog.last_successful_sync(conn):
            hint = "\n(아직 CGV 영화 목록을 받아오지 못했습니다. worker의 카탈로그 동기화가 끝난 뒤 다시 시도하세요.)"
        elif w["q"] and not movies:
            hint = f"\n'{w['q']}'와 맞는 상영 중인 영화가 없습니다."
        else:
            hint = "\n이름으로 찾으려면 영화 이름을 메시지로 보내세요."
        return "1/6 🎬 영화를 고르세요 (여러 개 가능, 예매율 순)" + hint, InlineKeyboardMarkup(kb)

    if step == "th":
        nav = [B("⬅️ 이전 단계", callback_data="w|go|mv")]
        if w["theaters"]:
            nav.append(B(f"다음 단계 ➡️ (선택 {len(w['theaters'])}곳)", callback_data="w|go|sc"))
        if w["q"] or w["region"]:
            ths = catalog.list_theaters(conn, q=w["q"], region_cd=None if w["q"] else w["region"])
            items = [(t["code"], (f"[{t['region']}] " if w["q"] and t["region"] else "") + t["name"]) for t in ths]
            kb = _paged(items, w["theaters"], w["page"], "th", cols=2)
            kb.append([B("🔍 검색 해제" if w["q"] else "◀ 지역 목록", callback_data="w|qx|" if w["q"] else "w|rg|")])
            title = f"'{w['q']}' 검색 결과" if w["q"] else next(
                (r["name"] for r in catalog.list_regions(conn) if r["code"] == w["region"]), "")
            text = f"2/6 🏢 극장을 고르세요 — {title} (여러 개 가능, 다른 지역도 이어서 고를 수 있음)"
            if not ths:
                text += "\n맞는 극장이 없습니다."
        else:
            regs = catalog.list_regions(conn)
            kb, row = [], []
            for r in regs:
                row.append(B(f"{r['name']} ({r['theaters']})", callback_data=f"w|rg|{r['code']}"))
                if len(row) == 3:
                    kb.append(row)
                    row = []
            if row:
                kb.append(row)
            text = "2/6 🏢 지역을 고르세요. 극장 이름을 메시지로 보내면 바로 검색합니다."
            if not regs:
                text += "\n(아직 CGV 극장 목록을 받아오지 못했습니다. 카탈로그 동기화 후 다시 시도하세요.)"
        if w["theaters"]:
            names = catalog.theaters_by_code(conn)
            text += "\n선택: " + ", ".join(names.get(c, {}).get("name", c) for c in w["theaters"])
        kb += [nav, cancel]
        return text, InlineKeyboardMarkup(kb)

    if step == "sc":
        kb, row = [], []
        for code, name in SCREEN_TYPES.items():
            row.append(B(("✅ " if code in w["screens"] else "") + name, callback_data=f"w|sc|{code}"))
            if len(row) == 2:
                kb.append(row)
                row = []
        if row:
            kb.append(row)
        nav = [B("⬅️ 이전 단계", callback_data="w|go|th")]
        if w["screens"]:
            nav.append(B("다음 단계 ➡️", callback_data="w|go|dk"))
        kb += [nav, cancel]
        return "3/6 🎥 상영관 종류를 고르세요 (여러 개 가능)", InlineKeyboardMarkup(kb)

    if step == "dk":
        kb = [
            [B("오늘 이후 전부", callback_data="w|dk|all"), B("주말만", callback_data="w|dk|weekends")],
            [B("특정 요일", callback_data="w|dk|weekdays"), B("특정 날짜", callback_data="w|dk|dates")],
            [B("기간", callback_data="w|dk|range")],
            [B("⬅️ 이전 단계", callback_data="w|go|sc")], cancel,
        ]
        return f"4/6 📅 날짜 조건 (항상 오늘 기준으로 계산, 지난 날짜는 자동 제외. 열린 조건은 {s.horizon_days}일 앞까지 감시)", InlineKeyboardMarkup(kb)

    if step == "wd":
        kb = [[B(("✅" if i in w["weekdays"] else "") + WEEKDAY_KO[i], callback_data=f"w|wd|{i}") for i in range(7)]]
        nav = [B("⬅️ 이전", callback_data="w|go|dk")]
        if w["weekdays"]:
            nav.append(B("다음 단계 ➡️", callback_data="w|go|tm"))
        kb += [nav, cancel]
        return "4/6 📅 요일을 고르세요", InlineKeyboardMarkup(kb)

    if step == "ds":
        kb = _day_grid(days, w["dates"], "ds")
        nav = [B("⬅️ 이전", callback_data="w|go|dk")]
        if w["dates"]:
            nav.append(B("다음 단계 ➡️", callback_data="w|go|tm"))
        kb += [nav, cancel]
        return "4/6 📅 날짜를 고르세요 (여러 개 가능)", InlineKeyboardMarkup(kb)

    if step == "rs":
        kb = _day_grid(days, [], "rs") + [[B("⬅️ 이전", callback_data="w|go|dk")], cancel]
        return "4/6 📅 기간의 시작일을 고르세요", InlineKeyboardMarkup(kb)

    if step == "re":
        start = parse_ymd(w["start"])
        kb = _day_grid([d for d in days if d >= start], [], "re") + [[B("⬅️ 이전", callback_data="w|go|rs")], cancel]
        return f"4/6 📅 기간의 마지막 날을 고르세요 (시작 {fmt_date_ko(start)})", InlineKeyboardMarkup(kb)

    if step == "tm":
        kb = [[B(("✅ " if w["time_from"] == t else "") + ("시간 상관없음" if t is None else f"{t[:2]}시 이후 회차만"),
                 callback_data=f"w|tm|{t or ''}")] for t in TIME_PRESETS]
        kb += [[B("⬅️ 이전 단계", callback_data="w|go|dk")], cancel]
        return "5/6 🕒 시간대 조건", InlineKeyboardMarkup(kb)

    if step == "md":
        kb = [
            [B("조합별 첫 오픈만 알림", callback_data="w|md|once")],
            [B("새 회차가 추가될 때마다 알림", callback_data="w|md|every")],
            [B("⬅️ 이전 단계", callback_data="w|go|tm")], cancel,
        ]
        return ("6/6 🔔 알림 방식\n- 첫 오픈만: (영화·극장·날짜·상영관) 조합마다 처음 열릴 때 한 번\n"
                "- 새 회차마다: 열린 뒤에도 회차가 추가되면 또 알림"), InlineKeyboardMarkup(kb)

    if step == "cf":
        movies = catalog.movies_by_no(conn)
        theaters = {c: t["name"] for c, t in catalog.theaters_by_code(conn).items()}
        mv = "새로 등록되는 특별관 영화 전부" if w["all_new"] else ", ".join(movies.get(m, {}).get("name", m) for m in w["movies"])
        text = "\n".join([
            "이대로 저장할까요?",
            f"🎬 {mv}",
            f"🏢 {', '.join(theaters.get(t, t) for t in w['theaters'])}",
            f"🎥 {', '.join(label(x) for x in w['screens'])}",
            f"📅 {describe(_date_cond(w))}" + (f" · {w['time_from'][:2]}시 이후" if w["time_from"] else ""),
            f"🔔 {'조합별 첫 오픈만' if w['notify'] == 'once' else '새 회차마다'}",
        ])
        return text, InlineKeyboardMarkup([[B("✅ 저장", callback_data="w|ok|"), B("⬅️ 이전", callback_data="w|go|md")], cancel])

    raise ValueError(step)


def _date_cond(w: dict) -> DateCondition:
    k = w["date_kind"]
    return DateCondition.from_dict({"kind": k, "dates": w["dates"], "weekdays": w["weekdays"], "start": w["start"], "end": w["end"]})


async def on_wizard_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    w = ctx.user_data.get("wiz")
    if w is None:
        await q.edit_message_text("만들던 규칙 정보가 사라졌습니다(봇 재시작 등). /new 로 다시 시작해 주세요.")
        return
    _, action, arg = q.data.split("|", 2)

    if action == "x":
        ctx.user_data.pop("wiz", None)
        await q.edit_message_text("규칙 만들기를 취소했습니다.")
        return
    if action == "ok":
        u = ensure_user(update, ctx)
        conn = _conn(ctx)
        try:
            with tx(conn):
                r = rule_store.create(
                    conn, u["id"], "telegram", utcnow(),
                    movie_mode="all_new" if w["all_new"] else "list", movies=w["movies"], theaters=w["theaters"],
                    screen_types=w["screens"], date_cond=_date_cond(w), time_from=w["time_from"], time_to=None,
                    notify_mode=w["notify"],
                )
        except RuleError as e:
            await q.edit_message_text(f"저장하지 못했습니다: {e}\n/new 로 다시 시작해 주세요.")
            return
        ctx.user_data.pop("wiz", None)
        await q.edit_message_text(f"규칙 #{r.id} 를 저장했습니다. 이미 열려 있는 회차가 있으면 곧 알려드리고, "
                                  "새로 열리면 켜 둔 모든 채널로 알려드립니다.\n/list 로 상태를 볼 수 있습니다.")
        return

    if action == "go":
        w["step"], w["page"], w["q"] = arg, 0, None
        if arg == "th":
            w["region"] = None
    elif action == "rg":
        w["region"], w["page"] = (arg or None), 0
    elif action == "qx":
        w["q"], w["page"] = None, 0
    elif action == "pg":
        w["page"] = max(0, w["page"] + int(arg))
    elif action == "an":
        w["all_new"] = not w["all_new"]
    elif action == "mv":
        _toggle(w["movies"], arg)
    elif action == "th":
        _toggle(w["theaters"], arg)
    elif action == "sc":
        _toggle(w["screens"], arg)
    elif action == "dk":
        w["date_kind"] = arg
        w["step"] = {"all": "tm", "weekends": "tm", "weekdays": "wd", "dates": "ds", "range": "rs"}[arg]
    elif action == "wd":
        _toggle(w["weekdays"], int(arg))
    elif action == "ds":
        _toggle(w["dates"], arg)
    elif action == "rs":
        w["start"], w["step"] = arg, "re"
    elif action == "re":
        w["end"], w["step"] = arg, "tm"
    elif action == "tm":
        w["time_from"], w["step"] = (arg or None), "md"
    elif action == "md":
        w["notify"], w["step"] = arg, "cf"

    text, kb = render(ctx)
    await q.edit_message_text(text, reply_markup=kb)


async def on_error(update: object, ctx: ContextTypes.DEFAULT_TYPE):
    log.error("봇 처리 중 예외", exc_info=ctx.error)


def build_app(settings) -> Application:
    app = Application.builder().token(settings.telegram_bot_token).build()
    app.bot_data["settings"] = settings
    app.bot_data["conn"] = open_db(settings.db_path)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("new", cmd_new))
    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(CommandHandler("delete", cmd_delete))
    app.add_handler(CommandHandler("link", cmd_link))
    app.add_handler(CommandHandler("test", cmd_test))
    app.add_handler(CallbackQueryHandler(on_wizard_cb, pattern=r"^w\|"))
    app.add_handler(CallbackQueryHandler(on_delete_cb, pattern=r"^del(ok|no)?\|"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)

    async def post_init(a: Application):
        await a.bot.set_my_commands([
            BotCommand("new", "감시 규칙 만들기"),
            BotCommand("list", "내 규칙과 상태"),
            BotCommand("delete", "규칙 삭제"),
            BotCommand("link", "앱·웹 로그인 코드"),
            BotCommand("test", "테스트 알림 보내기"),
            BotCommand("help", "도움말"),
        ])

    app.post_init = post_init
    return app


def main():
    setup_logging("bot")  # httpx 로그(폴링 URL에 토큰 포함)는 WARNING 이상만
    settings = load_settings()
    if not settings.telegram_bot_token:
        raise SystemExit("TELEGRAM_BOT_TOKEN이 없습니다 (.env 확인)")
    build_app(settings).run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
