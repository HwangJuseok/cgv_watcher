"""텔레그램 봇 위저드·명령 흐름 (텔레그램 서버 없이 가짜 Update로)."""
from types import SimpleNamespace

from backend.bot import main as bot
from backend.core.store import rules as rule_store
from backend.core.store import users as user_store

from .conftest import seed_catalog


class Msg:
    def __init__(self, log):
        self.log = log

    async def reply_text(self, text, reply_markup=None, **kw):
        self.log.append((text, reply_markup))


class Query:
    def __init__(self, data, log):
        self.data, self.log = data, log

    async def answer(self):
        pass

    async def edit_message_text(self, text, reply_markup=None):
        self.log.append((text, reply_markup))


def make(conn, settings, uid=111):
    log = []
    user_data = {}
    ctx = SimpleNamespace(application=SimpleNamespace(bot_data={"settings": settings, "conn": conn}), user_data=user_data)

    def update(data=None, text=None):
        msg = Msg(log)
        msg.text = text
        return SimpleNamespace(
            effective_user=SimpleNamespace(id=uid, full_name="테스터"),
            effective_chat=SimpleNamespace(id=uid, type="private"),
            effective_message=msg,
            callback_query=Query(data, log) if data else None,
        )
    return ctx, update, log


def buttons(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


async def click(ctx, update, data):
    if data.startswith("w|"):
        await bot.on_wizard_cb(update(data), ctx)
    else:
        await bot.on_delete_cb(update(data), ctx)


async def test_wizard_creates_rule_visible_everywhere(conn, settings):
    seed_catalog(conn)
    ctx, update, log = make(conn, settings)
    await bot.cmd_start(update(), ctx)
    assert "텔레그램 ID: 111" in log[-1][0]
    u = user_store.get_user_by_telegram(conn, "111")
    assert [c["kind"] for c in user_store.list_channels(conn, u["id"])] == ["telegram"]

    await bot.cmd_new(update(), ctx)
    text, kb = log[-1]
    assert text.startswith("1/6") and "w|an|" in buttons(kb)
    # 영화: 이름 검색 (메시지로 보내기)
    await bot.on_text(update(text="오디세이"), ctx)
    assert buttons(log[-1][1])[:1] == ["w|mv|30001323"]
    await click(ctx, update, "w|mv|30001323")
    await click(ctx, update, "w|go|th")
    # 극장: 지역 → 극장
    assert "w|rg|01" in buttons(log[-1][1]) and "서울 (28)" in str(log[-1][1])
    await click(ctx, update, "w|rg|01")
    if "w|th|0013" not in buttons(log[-1][1]):
        await click(ctx, update, "w|pg|1")  # 서울 28곳 → 2쪽
    assert "w|th|0013" in buttons(log[-1][1])
    await click(ctx, update, "w|th|0013")
    await click(ctx, update, "w|rg|")  # 지역 목록으로
    # 극장: 이름 검색
    await bot.on_text(update(text="영등포"), ctx)
    assert "w|th|0059" in buttons(log[-1][1]) and "선택: 용산아이파크몰" in log[-1][0]
    await click(ctx, update, "w|th|0059")
    for data in ["w|go|sc", "w|sc|IMAX", "w|sc|SCREENX",
                 "w|go|dk", "w|dk|weekdays", "w|wd|5", "w|wd|6", "w|go|tm", "w|tm|1800", "w|md|every"]:
        assert data in buttons(log[-1][1]), (data, log[-1][0])
        await click(ctx, update, data)
    text, kb = log[-1]
    assert "이대로 저장할까요?" in text and "매주 토·일" in text and "18시 이후" in text
    await click(ctx, update, "w|ok|")
    assert "저장했습니다" in log[-1][0]

    r = rule_store.list_for_user(conn, u["id"])[0]
    assert (r.movies, r.theaters, r.screen_types, r.date_cond.weekdays, r.time_from, r.notify_mode, r.source) == (
        ["30001323"], ["0013", "0059"], ["IMAX", "SCREENX"], (5, 6), "1800", "every", "telegram")

    await bot.cmd_list(update(), ctx)
    assert f"#{r.id} 🔎 감시 중" in log[-1][0] and "오디세이" in log[-1][0] and "영등포타임스퀘어" in log[-1][0]

    await bot.cmd_delete(update(), ctx)
    await click(ctx, update, f"del|{r.id}")
    await click(ctx, update, f"delok|{r.id}")
    assert rule_store.list_for_user(conn, u["id"]) == []


async def test_wizard_range_and_all_new(conn, settings):
    seed_catalog(conn)
    ctx, update, log = make(conn, settings)
    await bot.cmd_new(update(), ctx)
    days = None
    for data in ["w|an|", "w|go|th", "w|rg|01", "w|pg|1", "w|th|0013", "w|go|sc", "w|sc|4DX", "w|go|dk", "w|dk|range"]:
        await click(ctx, update, data)
    days = [b for b in buttons(log[-1][1]) if b.startswith("w|rs|")]
    await click(ctx, update, days[1])
    ends = [b for b in buttons(log[-1][1]) if b.startswith("w|re|")]
    assert ends[0].split("|")[2] == days[1].split("|")[2]  # 마지막 날은 시작일 이후만
    await click(ctx, update, ends[2])
    for data in ["w|tm|", "w|md|once", "w|ok|"]:
        await click(ctx, update, data)
    u = user_store.get_user_by_telegram(conn, "111")
    r = rule_store.list_for_user(conn, u["id"])[0]
    assert r.movie_mode == "all_new" and r.date_cond.kind == "range" and r.time_from is None


async def test_wizard_cancel_and_lost_session(conn, settings):
    seed_catalog(conn)
    ctx, update, log = make(conn, settings)
    await bot.cmd_new(update(), ctx)
    await click(ctx, update, "w|x|")
    assert "취소" in log[-1][0]
    await click(ctx, update, "w|mv|30001323")  # 세션이 사라진 상태에서 버튼
    assert "/new" in log[-1][0]


async def test_cannot_delete_others_rule(conn, settings):
    seed_catalog(conn)
    ctx1, up1, _ = make(conn, settings, 111)
    await bot.cmd_start(up1(), ctx1)
    owner = user_store.get_user_by_telegram(conn, "111")
    from .conftest import make_rule
    r = make_rule(conn, owner["id"])
    ctx2, up2, log2 = make(conn, settings, 222)
    await click(ctx2, up2, f"delok|{r.id}")
    assert "찾을 수 없습니다" in log2[-1][0] and rule_store.get(conn, r.id)


async def test_link_command_issues_code(conn, settings):
    ctx, update, log = make(conn, settings)
    await bot.cmd_link(update(), ctx)
    code = log[-1][0].split("로그인 코드: ")[1][:6]
    assert code.isdigit()
    u = user_store.get_user_by_telegram(conn, "111")
    from backend.core.timeutil import utcnow
    assert user_store.consume_link_code(conn, code, utcnow()) == u["id"]


async def test_text_outside_wizard_shows_help(conn, settings):
    seed_catalog(conn)
    ctx, update, log = make(conn, settings)
    await bot.on_text(update(text="안녕"), ctx)
    assert "/new" in log[-1][0]


async def test_link_with_web_base_url_adds_one_tap_link(conn, settings):
    """원탭 로그인 링크: 같은 코드를 담고, 링크든 코드든 한 번 쓰면 둘 다 무효."""
    from dataclasses import replace

    from backend.core.timeutil import utcnow
    s = replace(settings, web_base_url="https://watch.example.ts.net")
    ctx, update, log = make(conn, s)
    await bot.cmd_link(update(), ctx)
    text = log[-1][0]
    code = text.split("로그인 코드: ")[1][:6]
    assert f"https://watch.example.ts.net/login?code={code}" in text
    assert user_store.consume_link_code(conn, code, utcnow()) is not None
    assert user_store.consume_link_code(conn, code, utcnow()) is None  # 재사용 불가


async def test_link_without_web_base_url_has_no_link(conn, settings):
    ctx, update, log = make(conn, settings)
    await bot.cmd_link(update(), ctx)
    assert "http" not in log[-1][0]


async def test_test_command_queues_to_enabled_channels(conn, settings):
    from backend.core.db import rows
    ctx, update, log = make(conn, settings)
    await bot.cmd_start(update(), ctx)  # 텔레그램 채널 등록
    await bot.cmd_test(update(), ctx)
    assert "1곳" in log[-1][0]
    n = rows(conn.execute("SELECT n.status, c.kind FROM notifications n JOIN channels c ON c.id = n.channel_id"))
    assert n == [{"status": "pending", "kind": "telegram"}]
