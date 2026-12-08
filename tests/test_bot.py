import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from typing import Any

import pytest
from telegram import Update

from linkbot.app import build_application
from linkbot.bot import callbacks, keyboards, texts
from linkbot.bot.deps import Deps, get_deps
from linkbot.config import Settings
from linkbot.models import ContentType, CreateState, LinkMode
from tests.fakes import FakeTelegram, Updates

OWNER, FRIEND, STRANGER = 1, 2, 3


class Harness:
    def __init__(self, settings: Settings, telegram: FakeTelegram) -> None:
        self.telegram = telegram
        self.updates = Updates()
        self.app = build_application(settings, request=telegram)
        self.startup_calls: list[tuple[str, dict[str, Any]]] = []
        self.running = False

    async def start(self) -> None:
        await self.app.initialize()
        await self.app.post_init(self.app)
        self.startup_calls = list(self.telegram.calls)
        self.telegram.clear()
        self.running = True

    async def stop(self) -> None:
        if not self.running:
            return
        if self.app.job_queue.scheduler.running:
            await self.app.job_queue.stop()
        await self.app.post_shutdown(self.app)
        await self.app.shutdown()
        self.running = False

    @property
    def deps(self) -> Deps:
        return get_deps(self.app)

    async def feed(self, raw: dict[str, Any]) -> None:
        await self.app.process_update(Update.de_json(raw, self.app.bot))
        await self.run_jobs("open-notice")

    async def run_jobs(self, name: str) -> None:
        for job in self.app.job_queue.get_jobs_by_name(name):
            job.schedule_removal()
            await job.run(self.app)

    async def command(self, user_id: int, text: str) -> None:
        await self.feed(self.updates.command(user_id, text))

    async def press(self, user_id: int, data: str) -> None:
        await self.feed(self.updates.callback(user_id, data))

    async def create(self, user_id: int, mode: LinkMode, **message: Any) -> str:
        await self.press(user_id, callbacks.CREATE)
        await self.press(user_id, callbacks.create_with(mode, False))
        await self.feed(self.updates.message(user_id, **message))
        page = await self.deps.links.page(user_id, 0)
        token = page.items[0].token
        await self.press(user_id, callbacks.finish(token))
        return token

    async def pending_deletions(self) -> list[tuple[int, int]]:
        rows = await self.deps.db.fetch_all("SELECT chat_id, message_id FROM pending_deletions")
        return [(r["chat_id"], r["message_id"]) for r in rows]


MakeBot = Callable[..., Awaitable[Harness]]


@pytest.fixture
async def make_bot(tmp_path, settings, caplog) -> AsyncIterator[MakeBot]:
    started: list[Harness] = []

    async def make(**overrides: Any) -> Harness:
        overrides.setdefault("db_path", tmp_path / f"bot{len(started)}.db")
        harness = Harness(replace(settings, **overrides), FakeTelegram())
        await harness.start()
        started.append(harness)
        return harness

    yield make

    for harness in started:
        await harness.stop()
    errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert errors == []


@pytest.fixture
async def bot(make_bot: MakeBot) -> Harness:
    return await make_bot()


async def test_startup_publishes_commands(bot):
    [published] = [p for name, p in bot.startup_calls if name == "setMyCommands"]
    assert [c["command"] for c in published["commands"]] == [c for c, _ in texts.COMMANDS]


async def test_start_shows_welcome_and_cleans_up(bot):
    await bot.command(OWNER, "/start")

    assert bot.telegram.panel_texts() == [texts.welcome(5)]
    assert len(bot.telegram.calls_to("deleteMessage")) == 1


async def test_permanent_link_end_to_end(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="the secret")
    assert any("تم إنشاء الرابط" in t for t in bot.telegram.panel_texts())

    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    await bot.command(STRANGER, f"/start {token}")

    assert bot.telegram.texts_to(FRIEND) == ["the secret"]
    assert bot.telegram.texts_to(STRANGER) == ["the secret"]
    assert len(bot.telegram.texts_to(OWNER)) == 2
    assert len(await bot.pending_deletions()) == 2


async def test_one_time_link_end_to_end(bot):
    token = await bot.create(OWNER, LinkMode.ONCE, **bot.updates.photo(OWNER)["message"])
    assert any("لمرة واحدة" in t for t in bot.telegram.panel_texts())

    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    await bot.command(STRANGER, f"/start {token}")

    assert [int(p["chat_id"]) for p in bot.telegram.calls_to("sendPhoto")] == [FRIEND]
    assert bot.telegram.texts_to(STRANGER) == [texts.ALREADY_USED]
    assert len(bot.telegram.texts_to(OWNER)) == 1


async def test_owner_burns_own_one_time_link(bot):
    token = await bot.create(OWNER, LinkMode.ONCE, text="x")
    await bot.command(OWNER, f"/start {token}")
    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    assert bot.telegram.sent_texts() == [texts.ALREADY_USED]


async def test_unknown_link(bot):
    await bot.command(FRIEND, "/start doesNotExist123")
    assert bot.telegram.sent_texts() == [texts.NOT_AVAILABLE]


async def test_blocked_recipient_gets_no_reply(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    bot.telegram.clear()
    bot.telegram.fail_next("sendMessage", 403, "Forbidden: bot was blocked by the user")
    await bot.command(FRIEND, f"/start {token}")
    assert len(bot.telegram.calls_to("sendMessage")) == 1


async def test_content_without_create_says_how_to_create(bot):
    await bot.feed(bot.updates.text(OWNER, "hello"))
    assert bot.telegram.panel_texts() == [texts.CREATE_FIRST]
    assert (await bot.deps.links.page(OWNER, 0)).total == 0


async def test_unsupported_content_asks_again(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    await bot.feed(bot.updates.message(OWNER, location={"latitude": 1.0, "longitude": 2.0}))

    assert texts.UNSUPPORTED in bot.telegram.panel_texts()[-1]

    await bot.feed(bot.updates.text(OWNER, "second try"))
    assert (await bot.deps.links.page(OWNER, 0)).total == 1


async def test_long_caption_asks_again_with_same_mode(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.ONCE, False))
    await bot.feed(bot.updates.photo(OWNER, caption="x" * 1100))
    assert "1100" in bot.telegram.panel_texts()[-1]

    await bot.feed(bot.updates.photo(OWNER, caption="short"))
    page = await bot.deps.links.page(OWNER, 0)
    assert page.items[0].mode == LinkMode.ONCE


async def test_album_makes_one_link_and_removes_the_rest(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    bot.telegram.clear()
    album = [bot.updates.photo(OWNER, f, media_group_id="album-1") for f in ("a", "b", "c")]
    await asyncio.gather(*(bot.feed(item) for item in album))

    [item] = (await bot.deps.links.page(OWNER, 0)).items
    link = await bot.deps.links.resolve(item.token)
    assert link is not None and link.content.kind is ContentType.ALBUM
    assert [i["file_id"] for i in link.content.meta["items"]] == ["a", "b", "c"]
    assert bot.telegram.panel_texts()[-1].startswith("تم حفظ الألبوم (3 عناصر).")
    assert {item["message"]["message_id"] for item in album} <= bot.telegram.deleted_ids()


async def test_quota_blocks_creation(make_bot):
    harness = await make_bot(max_links_per_user=1)
    await harness.create(OWNER, LinkMode.PERMANENT, text="first")
    await harness.press(OWNER, callbacks.CREATE)
    await harness.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    await harness.feed(harness.updates.text(OWNER, "second"))

    assert harness.telegram.panel_texts()[-1] == texts.QUOTA["too_many_active"]
    assert (await harness.deps.links.page(OWNER, 0)).total == 1


async def test_opening_too_fast_is_throttled(make_bot):
    harness = await make_bot(delivery_limit=1)
    token = await harness.create(OWNER, LinkMode.PERMANENT, text="x")
    harness.telegram.clear()

    await harness.command(FRIEND, f"/start {token}")
    await harness.command(FRIEND, f"/start {token}")

    assert harness.telegram.texts_to(FRIEND) == ["x", texts.SLOW_DOWN]


async def test_links_list_detail_preview_and_disable(bot):
    token = await bot.create(OWNER, LinkMode.ONCE, text="once")

    await bot.command(OWNER, "/links")
    assert texts.links_header(1) in bot.telegram.panel_texts()[-1]

    await bot.press(OWNER, callbacks.view(0, 0, token))
    assert token in bot.telegram.edited_texts()[-1]

    bot.telegram.clear()
    await bot.press(OWNER, callbacks.preview(0, 0, token))
    assert "once" in bot.telegram.sent_texts()
    assert await bot.deps.links.resolve(token) is not None

    await bot.press(OWNER, callbacks.remove(0, token))
    assert bot.telegram.edited_texts()[-1] == texts.NO_LINKS

    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    assert bot.telegram.sent_texts() == [texts.NOT_AVAILABLE]


async def test_paging_through_links(make_bot):
    harness = await make_bot(links_page_size=2)
    for n in range(3):
        await harness.create(OWNER, LinkMode.PERMANENT, text=str(n))

    await harness.press(OWNER, callbacks.links_list(2))
    last_page = harness.telegram.calls_to("editMessageText")[-1]
    buttons = [b["text"] for row in last_page["reply_markup"]["inline_keyboard"] for b in row]
    assert f"{texts.link_button(3)} · نص" in buttons
    assert texts.BUTTON_PREVIOUS in buttons
    assert texts.BUTTON_NEXT not in buttons


async def test_strangers_cannot_touch_others_links(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="mine")
    bot.telegram.clear()

    await bot.press(STRANGER, callbacks.preview(0, 0, token))
    await bot.press(STRANGER, callbacks.remove(0, token))
    await bot.press(STRANGER, callbacks.disable(token))

    assert bot.telegram.sent_texts() == []
    assert await bot.deps.links.resolve(token) is not None


async def test_disable_from_created_panel(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    await bot.press(OWNER, callbacks.disable(token))
    assert bot.telegram.edited_texts()[-1] == texts.LINK_DISABLED
    await bot.press(OWNER, callbacks.disable(token))
    answers = bot.telegram.calls_to("answerCallbackQuery")
    assert answers[-1]["text"] == texts.DISABLE_TOAST["already_disabled"]


async def test_disable_command(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")

    await bot.command(OWNER, "/disable")
    assert bot.telegram.panel_texts()[-1] == texts.DISABLE_USAGE

    await bot.command(OWNER, f"/disable https://t.me/link_test_bot?start={token}")
    assert bot.telegram.panel_texts()[-1] == texts.DISABLE_REPLY["disabled"]

    await bot.command(OWNER, f"/disable {token}")
    assert bot.telegram.panel_texts()[-1] == texts.DISABLE_REPLY["already_disabled"]

    await bot.command(STRANGER, f"/disable {token}")
    assert bot.telegram.panel_texts()[-1] == texts.DISABLE_REPLY["not_found"]


async def test_forget_removes_everything(bot):
    permanent = await bot.create(OWNER, LinkMode.PERMANENT, text="a")
    once = await bot.create(OWNER, LinkMode.ONCE, text="b")

    await bot.command(OWNER, "/forget")
    assert bot.telegram.panel_texts()[-1] == texts.FORGET_CONFIRM
    assert (await bot.deps.links.page(OWNER, 0)).total == 2

    await bot.press(OWNER, callbacks.forget(int(time.time())))
    assert bot.telegram.edited_texts()[-1] == texts.FORGET_DONE

    rows = await bot.deps.db.fetch_all("SELECT 1 FROM links WHERE owner_id = ?", (OWNER,))
    assert rows == []
    assert await bot.deps.sessions.get_panel(OWNER) is None

    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {permanent}")
    await bot.command(FRIEND, f"/start {once}")
    assert bot.telegram.sent_texts() == [texts.NOT_AVAILABLE, texts.NOT_AVAILABLE]


async def test_forget_leaves_other_users_alone(bot):
    theirs = await bot.create(FRIEND, LinkMode.PERMANENT, text="theirs")
    await bot.press(OWNER, callbacks.forget(int(time.time())))
    assert await bot.deps.links.resolve(theirs) is not None


async def test_menu_navigation(bot):
    await bot.press(OWNER, callbacks.HELP)
    await bot.press(OWNER, callbacks.DEVELOPER)
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.HOME)
    await bot.command(OWNER, "/help")

    edited = bot.telegram.edited_texts()
    assert edited == [
        texts.help_text(5),
        texts.DEVELOPER,
        texts.CHOOSE_MODE,
        texts.welcome(5),
    ]
    assert bot.telegram.panel_texts()[-1] == texts.help_text(5)


async def test_back_cancels_a_pending_create(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    await bot.press(OWNER, callbacks.HOME)
    await bot.feed(bot.updates.text(OWNER, "too late"))
    assert (await bot.deps.links.page(OWNER, 0)).total == 0


async def test_back_while_waiting_returns_to_the_type_choice(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.ONCE, True))
    waiting = bot.telegram.calls_to("editMessageText")[-1]
    [back] = buttons(waiting)
    assert back == {"text": texts.BUTTON_BACK, "callback_data": callbacks.create_lock(True)}

    await bot.press(OWNER, back["callback_data"])
    choose = bot.telegram.calls_to("editMessageText")[-1]
    assert choose["text"] == texts.CHOOSE_MODE
    assert texts.lock_button(True) in [b["text"] for b in buttons(choose)]

    await bot.feed(bot.updates.text(OWNER, "too late"))
    assert (await bot.deps.links.page(OWNER, 0)).total == 0


async def test_back_after_a_rejected_message_keeps_the_lock(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, True))
    await bot.feed(bot.updates.photo(OWNER, caption="x" * 1100))

    [asked] = [
        params
        for name, params in bot.telegram.calls
        if texts.SEND_AGAIN in str(params.get("text", ""))
    ]
    assert buttons(asked) == [
        {"text": texts.BUTTON_BACK, "callback_data": callbacks.create_lock(True)}
    ]


async def test_unknown_command(bot):
    await bot.command(OWNER, "/nonsense")
    assert bot.telegram.panel_texts()[-1] == texts.UNKNOWN_COMMAND


async def test_previous_panel_is_replaced(bot):
    await bot.command(OWNER, "/start")
    [first] = bot.telegram.sent_ids
    await bot.command(OWNER, "/start")
    assert first in bot.telegram.deleted_ids()
    assert await bot.deps.sessions.get_panel(OWNER) == (OWNER, bot.telegram.sent_ids[-1])


async def test_unchanged_panel_edit_is_not_an_error(bot):
    bot.telegram.fail_next("editMessageText", 400, "Bad Request: message is not modified")
    await bot.press(OWNER, callbacks.HELP)
    assert await bot.deps.sessions.get_panel(OWNER) is not None


async def test_errors_reach_the_user(bot, monkeypatch, caplog):
    async def broken(*args: Any) -> None:
        raise RuntimeError("database is on fire")

    monkeypatch.setattr(bot.deps.links, "page", broken)

    await bot.press(OWNER, callbacks.links_list(0))
    assert bot.telegram.sent_texts() == [texts.ERROR]

    await bot.command(OWNER, "/links")
    assert bot.telegram.sent_texts() == [texts.ERROR, texts.ERROR]
    assert await bot.deps.sessions.get_panel(OWNER) == (OWNER, bot.telegram.sent_ids[-1])
    caplog.clear()


async def test_housekeeping_job_cleans_up(bot):
    token = await bot.create(OWNER, LinkMode.ONCE, text="interrupted")
    long_ago = 1.0
    await bot.deps.db.execute(
        "UPDATE links SET is_active = 0, consumed_at = ?, disabled_at = ? WHERE token = ?",
        (long_ago, long_ago, token),
    )

    [job] = [j for j in bot.app.job_queue.jobs() if j.name == "housekeeping"]
    await job.run(bot.app)

    rows = await bot.deps.db.fetch_all("SELECT 1 FROM links WHERE token = ?", (token,))
    assert rows == []


async def test_panel_survives_telegram_refusals(bot):
    bot.telegram.fail_next("sendMessage", 400, "Bad Request: chat not found")
    await bot.command(OWNER, "/start")
    assert await bot.deps.sessions.get_panel(OWNER) is None

    await bot.command(OWNER, "/start")
    bot.telegram.fail_next("deleteMessage", 400, "Bad Request: message can't be deleted")
    bot.telegram.fail_next("deleteMessage", 400, "Bad Request: message can't be deleted")
    await bot.command(OWNER, "/start")
    assert await bot.deps.sessions.get_panel(OWNER) is not None

    bot.telegram.fail_next("editMessageText", 400, "Bad Request: message to edit not found")
    await bot.press(OWNER, callbacks.HELP)
    bot.telegram.fail_next("answerCallbackQuery", 400, "Bad Request: query is too old")
    await bot.press(OWNER, callbacks.HELP)


async def test_preview_of_a_gone_link_says_so(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    await bot.deps.links.disable(token, OWNER)
    await bot.press(OWNER, callbacks.preview(0, 0, token))
    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.LINK_GONE


async def test_viewing_a_gone_link_falls_back_to_the_list(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    await bot.deps.links.disable(token, OWNER)
    await bot.press(OWNER, callbacks.view(0, 0, token))
    assert bot.telegram.edited_texts()[-1] == texts.NO_LINKS


async def test_one_time_link_send_failure_tells_the_recipient(bot, caplog):
    token = await bot.create(OWNER, LinkMode.ONCE, text="x")
    bot.telegram.clear()
    bot.telegram.fail_next("sendMessage", 400, "Bad Request: chat not found")
    await bot.command(FRIEND, f"/start {token}")
    assert bot.telegram.texts_to(FRIEND)[-1] == texts.ONCE_FAILED
    assert bot.telegram.texts_to(OWNER)[-1].endswith(texts.ONCE_UNSURE)
    caplog.clear()


async def test_concurrent_commands_leave_exactly_one_panel(bot):
    await asyncio.gather(*(bot.command(OWNER, "/start") for _ in range(5)))

    alive = set(bot.telegram.sent_ids) - bot.telegram.deleted_ids()
    assert len(alive) == 1
    assert await bot.deps.sessions.get_panel(OWNER) == (OWNER, alive.pop())


async def test_concurrent_album_items_make_one_link(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    album = [bot.updates.photo(OWNER, str(n), media_group_id="g") for n in range(4)]

    await asyncio.gather(*(bot.feed(item) for item in album))

    assert (await bot.deps.links.page(OWNER, 0)).total == 1


async def test_album_sent_while_idle_is_not_deleted(bot):
    album = [bot.updates.photo(OWNER, f, media_group_id="g") for f in ("a", "b", "c")]
    for item in album:
        await bot.feed(item)

    assert not {item["message"]["message_id"] for item in album} & bot.telegram.deleted_ids()
    assert bot.telegram.panel_texts() == [texts.CREATE_FIRST]


async def test_rejected_album_does_not_turn_into_a_link(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    await bot.feed(bot.updates.photo(OWNER, "a", media_group_id="g", caption="x" * 2000))
    await bot.feed(bot.updates.photo(OWNER, "b", media_group_id="g"))
    assert (await bot.deps.links.page(OWNER, 0)).total == 0

    await bot.feed(bot.updates.text(OWNER, "now this"))
    assert (await bot.deps.links.page(OWNER, 0)).total == 1


async def test_other_commands_cancel_a_pending_create(bot):
    for command in ("/help", "/links", "/disable", "/forget", "/nonsense"):
        await bot.press(OWNER, callbacks.CREATE)
        await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
        await bot.command(OWNER, command)
        await bot.feed(bot.updates.text(OWNER, "should not become a link"))
    assert (await bot.deps.links.page(OWNER, 0)).total == 0


async def test_create_expires(make_bot):
    harness = await make_bot(awaiting_timeout=60)
    await harness.press(OWNER, callbacks.CREATE)
    await harness.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    await harness.deps.db.execute("UPDATE sessions SET updated_at = updated_at - 61")
    await harness.feed(harness.updates.text(OWNER, "much later"))
    assert (await harness.deps.links.page(OWNER, 0)).total == 0


async def test_stale_buttons_are_answered(bot):
    await bot.press(OWNER, "something-from-an-old-version")
    assert len(bot.telegram.calls_to("answerCallbackQuery")) == 1


async def test_tapping_an_old_panel_removes_the_newer_one(bot):
    await bot.command(OWNER, "/start")
    [current] = bot.telegram.sent_ids
    await bot.feed(bot.updates.callback(OWNER, callbacks.HELP, panel_id=77))
    assert current in bot.telegram.deleted_ids()
    assert await bot.deps.sessions.get_panel(OWNER) == (OWNER, 77)


async def test_flood_control_on_a_permanent_link_asks_to_try_again(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    bot.telegram.clear()
    bot.telegram.fail_next("sendMessage", 429, "Too Many Requests: retry after 45", 45)
    await bot.command(FRIEND, f"/start {token}")

    assert bot.telegram.panel_texts() == [texts.TRY_AGAIN]
    assert await bot.deps.links.resolve(token) is not None


async def test_rejected_content_on_a_permanent_link_reads_as_unavailable(bot, caplog):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    bot.telegram.clear()
    bot.telegram.fail_next("sendMessage", 400, "Bad Request: wrong file identifier")
    await bot.command(FRIEND, f"/start {token}")

    assert bot.telegram.panel_texts() == [texts.NOT_AVAILABLE]
    assert any("rejected the content" in r.getMessage() for r in caplog.records)
    caplog.clear()


async def test_flood_control_keeps_a_one_time_link_valid(bot):
    token = await bot.create(OWNER, LinkMode.ONCE, text="still here")
    bot.telegram.clear()
    bot.telegram.fail_next("sendMessage", 429, "Too Many Requests: retry after 45", 45)

    await bot.command(FRIEND, f"/start {token}")
    assert bot.telegram.panel_texts() == [texts.TRY_AGAIN]

    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    assert bot.telegram.texts_to(FRIEND) == ["still here"]


async def test_network_failure_on_a_one_time_link(bot, caplog):
    token = await bot.create(OWNER, LinkMode.ONCE, text="x")
    bot.telegram.clear()
    bot.telegram.fail_next("sendMessage", 502, "Bad Gateway")
    await bot.command(FRIEND, f"/start {token}")

    assert bot.telegram.texts_to(FRIEND)[-1] == texts.ONCE_FAILED
    assert bot.telegram.texts_to(OWNER)[-1].endswith(texts.ONCE_UNSURE)
    assert any("no deletion timer" in r.getMessage() for r in caplog.records)
    caplog.clear()


async def test_failed_preview_tells_the_owner(bot, caplog):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    bot.telegram.fail_next("sendMessage", 400, "Bad Request: chat not found")
    await bot.press(OWNER, callbacks.preview(0, 0, token))
    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.PREVIEW_FAILED
    caplog.clear()


async def test_late_deletion_jobs_still_run_on_the_real_job_queue(make_bot):
    harness = await make_bot(delete_after=1)
    token = await harness.create(OWNER, LinkMode.PERMANENT, text="x")
    await harness.app.job_queue.start()
    harness.telegram.clear()
    await harness.command(FRIEND, f"/start {token}")
    [copy_id] = harness.telegram.ids_sent_to(FRIEND)

    time.sleep(2.5)
    await asyncio.sleep(0.5)

    assert copy_id in harness.telegram.deleted_ids()
    assert await harness.pending_deletions() == []


async def test_restart_recovery_survives_a_slow_startup(make_bot, tmp_path):
    path = tmp_path / "restart.db"
    first = await make_bot(db_path=path)
    await first.deps.deletion.schedule(FRIEND, 4242, delay=0.1)
    await first.stop()

    second = await make_bot(db_path=path)
    time.sleep(1.5)
    await second.app.job_queue.start()
    await asyncio.sleep(0.5)

    assert 4242 in second.telegram.deleted_ids()


async def test_album_items_stay_when_no_link_is_made(make_bot):
    harness = await make_bot(max_links_per_user=1)
    await harness.create(OWNER, LinkMode.PERMANENT, text="the only one allowed")
    await harness.press(OWNER, callbacks.CREATE)
    await harness.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    harness.telegram.clear()

    album = [harness.updates.photo(OWNER, str(n), media_group_id="g") for n in range(3)]
    await asyncio.gather(*(harness.feed(item) for item in album))

    assert not {item["message"]["message_id"] for item in album} & harness.telegram.deleted_ids()


async def test_forget_does_not_reset_the_daily_limit(make_bot):
    harness = await make_bot(max_links_per_day=1)
    await harness.create(OWNER, LinkMode.PERMANENT, text="first")
    await harness.press(OWNER, callbacks.forget(int(time.time())))

    await harness.press(OWNER, callbacks.CREATE)
    await harness.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    await harness.feed(harness.updates.text(OWNER, "second"))

    assert harness.telegram.panel_texts()[-1] == texts.QUOTA["too_many_today"]


async def test_opening_a_link_cancels_a_pending_create(bot):
    token = await bot.create(FRIEND, LinkMode.PERMANENT, text="theirs")
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    await bot.command(OWNER, f"/start {token}")
    await bot.feed(bot.updates.text(OWNER, "not a link"))
    assert (await bot.deps.links.page(OWNER, 0)).total == 0


async def test_an_old_forget_button_asks_again(bot):
    await bot.create(OWNER, LinkMode.PERMANENT, text="keep")
    await bot.press(OWNER, callbacks.forget(int(time.time()) - 3600))

    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.FORGET_EXPIRED
    assert bot.telegram.edited_texts()[-1] == texts.FORGET_CONFIRM
    assert (await bot.deps.links.page(OWNER, 0)).total == 1


async def test_forget_wipes_the_files_on_its_own(make_bot, tmp_path):
    harness = await make_bot(db_path=tmp_path / "forget" / "bot.db")
    await harness.create(OWNER, LinkMode.PERMANENT, text="forget-me-please " * 30)

    await harness.press(OWNER, callbacks.forget(int(time.time())))

    folder = tmp_path / "forget"
    assert [p.name for p in folder.iterdir() if b"forget-me-please" in p.read_bytes()] == []


async def test_contact_button_can_be_removed(make_bot):
    harness = await make_bot(developer_url=None)
    await harness.press(OWNER, callbacks.DEVELOPER)
    markup = harness.telegram.calls_to("editMessageText")[-1]["reply_markup"]
    labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
    assert texts.BUTTON_CONTACT not in labels
    assert len(labels) == len(texts.DEVELOPER_LINKS) + 1


async def test_heartbeat_is_written(make_bot, tmp_path):
    beat = tmp_path / "heartbeat"
    harness = await make_bot(health_file=beat)
    [job] = [j for j in harness.app.job_queue.jobs() if j.name == "heartbeat"]
    await job.run(harness.app)
    assert beat.read_text().strip().isdigit()


async def test_no_heartbeat_without_a_health_file(bot):
    assert not [j for j in bot.app.job_queue.jobs() if j.name == "heartbeat"]


def buttons(params: dict[str, Any]) -> list[dict[str, Any]]:
    return [button for row in params["reply_markup"]["inline_keyboard"] for button in row]


async def test_owner_is_told_who_opened_a_permanent_link(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, **bot.updates.photo(OWNER)["message"])
    bot.telegram.clear()

    await bot.command(FRIEND, f"/start {token}")

    [notice] = [p for p in bot.telegram.calls_to("sendMessage") if int(p["chat_id"]) == OWNER]
    assert notice["text"].startswith(f"تم فتح الرابط من قِبل \u2068user{FRIEND}\u2069")
    assert f"الرمز: {token[:4]}…" in notice["text"]
    assert texts.type_label(ContentType.PHOTO) in notice["text"]
    assert texts.ONCE_CLOSED not in notice["text"]
    assert "parse_mode" not in notice
    assert buttons(notice) == [
        {"text": texts.BUTTON_OPEN_CHAT, "url": f"tg://user?id={FRIEND}", "style": "primary"},
        {"text": texts.BUTTON_MUTE, "callback_data": callbacks.mute(token)},
        {"text": texts.BUTTON_CLOSE, "callback_data": callbacks.CLOSE},
    ]


async def test_owner_is_told_every_time(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    bot.telegram.clear()
    for _ in range(3):
        await bot.command(FRIEND, f"/start {token}")
    assert len(bot.telegram.texts_to(OWNER)) == 3


async def test_one_time_notice_says_the_link_is_gone(bot):
    token = await bot.create(OWNER, LinkMode.ONCE, text="x")
    bot.telegram.clear()

    await bot.command(FRIEND, f"/start {token}")

    [notice] = bot.telegram.texts_to(OWNER)
    assert notice.endswith(texts.ONCE_CLOSED)


async def test_no_notice_for_failed_or_refused_opens(bot):
    token = await bot.create(OWNER, LinkMode.ONCE, text="x")
    await bot.command(FRIEND, f"/start {token}")
    bot.telegram.clear()

    await bot.command(STRANGER, f"/start {token}")
    await bot.command(STRANGER, "/start doesNotExist123")

    assert bot.telegram.texts_to(OWNER) == []


async def test_owner_opening_or_previewing_is_not_announced(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    bot.telegram.clear()

    await bot.command(OWNER, f"/start {token}")
    await bot.press(OWNER, callbacks.preview(0, 0, token))

    assert not any(t.startswith("تم فتح الرابط") for t in bot.telegram.texts_to(OWNER))


async def test_private_account_falls_back_to_username(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, **bot.updates.photo(OWNER)["message"])
    bot.telegram.clear()
    bot.telegram.fail_next("sendMessage", 400, "Bad Request: BUTTON_USER_PRIVACY_RESTRICTED")

    await bot.feed(bot.updates.command(FRIEND, f"/start {token}", username="friend_handle"))

    notices = [p for p in bot.telegram.calls_to("sendMessage") if int(p["chat_id"]) == OWNER]
    assert [buttons(n)[0].get("url") for n in notices] == [
        f"tg://user?id={FRIEND}",
        "https://t.me/friend_handle",
    ]


async def test_private_account_without_username_gets_a_notice_without_the_button(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, **bot.updates.photo(OWNER)["message"])
    bot.telegram.clear()
    bot.telegram.fail_next("sendMessage", 400, "Bad Request: BUTTON_USER_PRIVACY_RESTRICTED")

    await bot.command(FRIEND, f"/start {token}")

    last = [p for p in bot.telegram.calls_to("sendMessage") if int(p["chat_id"]) == OWNER][-1]
    assert last["text"].endswith(texts.NO_CHAT_LINK)
    assert buttons(last) == [
        {"text": texts.BUTTON_MUTE, "callback_data": callbacks.mute(token)},
        {"text": texts.BUTTON_CLOSE, "callback_data": callbacks.CLOSE},
    ]


async def test_owner_who_blocked_the_bot_does_not_break_delivery(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, **bot.updates.photo(OWNER)["message"])
    bot.telegram.clear()
    bot.telegram.fail_next("sendMessage", 403, "Forbidden: bot was blocked by the user")

    await bot.command(FRIEND, f"/start {token}")

    assert [int(p["chat_id"]) for p in bot.telegram.calls_to("sendPhoto")] == [FRIEND]
    assert len(await bot.pending_deletions()) == 1


async def test_names_are_sent_as_plain_text(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, **bot.updates.photo(OWNER)["message"])
    bot.telegram.clear()

    await bot.feed(bot.updates.command(FRIEND, f"/start {token}", first_name="<b>Fake</b>"))

    [notice] = [p for p in bot.telegram.calls_to("sendMessage") if int(p["chat_id"]) == OWNER]
    assert "<b>Fake</b>" in notice["text"]
    assert "parse_mode" not in notice


async def test_close_removes_the_notice(bot):
    await bot.feed(bot.updates.callback(OWNER, callbacks.CLOSE, panel_id=321))
    assert 321 in bot.telegram.deleted_ids()
    assert len(bot.telegram.calls_to("answerCallbackQuery")) == 1


async def test_notices_can_be_turned_off(make_bot):
    harness = await make_bot(notify_opens=False)
    token = await harness.create(OWNER, LinkMode.PERMANENT, text="x")
    harness.telegram.clear()

    await harness.command(FRIEND, f"/start {token}")

    assert harness.telegram.texts_to(OWNER) == []


@pytest.mark.parametrize(
    ("status", "description"),
    [(400, "Bad Request: chat not found"), (502, "Bad Gateway")],
)
async def test_a_failed_notice_is_not_retried_and_does_not_break_delivery(bot, status, description):
    token = await bot.create(OWNER, LinkMode.PERMANENT, **bot.updates.photo(OWNER)["message"])
    bot.telegram.clear()
    bot.telegram.fail_next("sendMessage", status, description)

    await bot.command(FRIEND, f"/start {token}")

    assert len(bot.telegram.texts_to(OWNER)) == 1
    assert len(await bot.pending_deletions()) == 1


async def test_the_opener_is_answered_before_the_owner_is_told(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    bot.telegram.clear()

    await bot.command(FRIEND, f"/start {token}")

    names = [
        name
        for name, params in bot.telegram.calls
        if name == "deleteMessage" or int(params.get("chat_id", 0)) == OWNER
    ]
    assert names.index("deleteMessage") < names.index("sendMessage")


@pytest.mark.filterwarnings("ignore:Tasks created via:UserWarning")
async def test_a_broken_notice_never_reaches_the_recipient(bot, monkeypatch, caplog):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    bot.telegram.clear()

    def broken(*args: Any, **kwargs: Any) -> str:
        raise RuntimeError("bug in the notice")

    monkeypatch.setattr(texts, "link_opened", broken)
    await bot.command(FRIEND, f"/start {token}")
    for _ in range(3):
        await asyncio.sleep(0)

    assert bot.telegram.texts_to(FRIEND) == ["x"]
    assert texts.ERROR not in bot.telegram.sent_texts()
    assert any("bug in the notice" in str(r.exc_info) for r in caplog.records if r.exc_info)


async def test_notices_are_capped_per_owner_and_the_rest_summed_up(make_bot):
    harness = await make_bot(notice_limit=2)
    token = await harness.create(OWNER, LinkMode.PERMANENT, text="x")
    harness.telegram.clear()

    for viewer in (FRIEND, STRANGER, FRIEND, STRANGER, FRIEND):
        await harness.command(viewer, f"/start {token}")

    assert len(harness.telegram.texts_to(FRIEND)) == 3
    assert len(harness.telegram.texts_to(OWNER)) == 2
    assert len(harness.app.job_queue.get_jobs_by_name("open-summary")) == 1

    await harness.run_jobs("open-summary")
    assert harness.telegram.texts_to(OWNER)[-1] == texts.opens_held(3)

    harness.telegram.clear()
    await harness.run_jobs("open-summary")
    assert harness.telegram.texts_to(OWNER) == []


async def test_owner_can_mute_a_link_from_its_notice(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    other = await bot.create(OWNER, LinkMode.PERMANENT, text="y")
    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    [notice] = [p for p in bot.telegram.calls_to("sendMessage") if int(p["chat_id"]) == OWNER]

    await bot.feed(
        bot.updates.callback(
            OWNER, callbacks.mute(token), panel_id=900, reply_markup=notice["reply_markup"]
        )
    )

    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.MUTED
    [edit] = bot.telegram.calls_to("editMessageReplyMarkup")
    assert int(edit["message_id"]) == 900
    assert buttons(edit) == [
        b for b in buttons(notice) if b.get("callback_data") != callbacks.mute(token)
    ]

    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    await bot.command(FRIEND, f"/start {other}")
    assert bot.telegram.texts_to(FRIEND) == ["x", "y"]
    [only] = bot.telegram.texts_to(OWNER)
    assert f"الرمز: {other[:4]}…" in only


async def test_only_the_owner_can_mute_a_link(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")

    await bot.press(STRANGER, callbacks.mute(token))

    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.LINK_GONE
    link = await bot.deps.links.resolve(token)
    assert link is not None and not link.muted


async def test_notices_can_be_switched_from_the_link_page(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    await bot.press(OWNER, callbacks.view(0, 0, token))
    assert "الإشعارات: مفعّلة" in bot.telegram.edited_texts()[-1]

    await bot.press(OWNER, callbacks.toggle_notices(0, 0, token))
    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.MUTED
    last = bot.telegram.calls_to("editMessageText")[-1]
    assert "الإشعارات: مكتومة" in last["text"]
    assert texts.BUTTON_UNMUTE in [b["text"] for b in buttons(last)]

    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    assert bot.telegram.texts_to(OWNER) == []

    await bot.press(OWNER, callbacks.toggle_notices(0, 0, token))
    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.UNMUTED
    assert "الإشعارات: مفعّلة" in bot.telegram.edited_texts()[-1]


async def test_toggling_a_gone_link_falls_back_to_the_list(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    await bot.deps.links.disable(token, OWNER)

    await bot.press(OWNER, callbacks.toggle_notices(0, 0, token))

    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.LINK_GONE
    assert bot.telegram.edited_texts()[-1] == texts.NO_LINKS


async def test_one_time_links_have_no_mute_option(bot):
    token = await bot.create(OWNER, LinkMode.ONCE, text="x")
    await bot.press(OWNER, callbacks.view(0, 0, token))
    detail = bot.telegram.calls_to("editMessageText")[-1]
    assert "الإشعارات" not in detail["text"]
    assert texts.BUTTON_MUTE not in [b["text"] for b in buttons(detail)]

    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    [notice] = [p for p in bot.telegram.calls_to("sendMessage") if int(p["chat_id"]) == OWNER]
    assert texts.BUTTON_MUTE not in [b["text"] for b in buttons(notice)]


async def test_link_page_hides_notices_when_they_are_off(make_bot):
    harness = await make_bot(notify_opens=False)
    token = await harness.create(OWNER, LinkMode.PERMANENT, text="x")
    await harness.press(OWNER, callbacks.view(0, 0, token))
    detail = harness.telegram.calls_to("editMessageText")[-1]
    assert "الإشعارات" not in detail["text"]
    assert texts.BUTTON_MUTE not in [b["text"] for b in buttons(detail)]


async def test_close_clears_the_buttons_when_the_notice_is_too_old_to_delete(bot):
    bot.telegram.fail_next("deleteMessage", 400, "Bad Request: message can't be deleted")

    await bot.feed(bot.updates.callback(OWNER, callbacks.CLOSE, panel_id=321))

    [edit] = bot.telegram.calls_to("editMessageReplyMarkup")
    assert int(edit["message_id"]) == 321
    assert "reply_markup" not in edit


def sent_protection(bot: Harness, chat: int) -> list[bool]:
    return [
        bool(params["protect_content"])
        for name, params in bot.telegram.calls
        if name.startswith("send")
        and int(params["chat_id"]) == chat
        and "protect_content" in params
    ]


async def test_the_lock_is_chosen_when_creating_a_link(bot):
    await bot.press(OWNER, callbacks.CREATE)
    choose = bot.telegram.calls_to("editMessageText")[-1]
    assert texts.lock_button(False) in [b["text"] for b in buttons(choose)]

    await bot.press(OWNER, callbacks.create_lock(True))
    choose = bot.telegram.calls_to("editMessageText")[-1]
    assert choose["text"] == texts.CHOOSE_MODE
    datas = [b["callback_data"] for b in buttons(choose)]
    assert callbacks.create_with(LinkMode.PERMANENT, True) in datas
    assert callbacks.create_lock(False) in datas

    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, True))
    await bot.feed(bot.updates.message(OWNER, text="secret"))
    token = (await bot.deps.links.page(OWNER, 0)).items[0].token
    await bot.press(OWNER, callbacks.finish(token))
    assert bot.telegram.edited_texts()[-1].endswith(texts.protection_line(True))

    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    assert sent_protection(bot, FRIEND) == [True]


async def test_the_lock_starts_from_the_global_setting(make_bot):
    harness = await make_bot(protect_content=True)
    await harness.press(OWNER, callbacks.CREATE)
    choose = harness.telegram.calls_to("editMessageText")[-1]
    assert texts.lock_button(True) in [b["text"] for b in buttons(choose)]

    await harness.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    await harness.feed(harness.updates.message(OWNER, text="open"))
    token = (await harness.deps.links.page(OWNER, 0)).items[0].token
    harness.telegram.clear()
    await harness.command(FRIEND, f"/start {token}")
    assert sent_protection(harness, FRIEND) == [False]


async def test_a_rejected_message_keeps_the_chosen_lock(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.ONCE, True))
    await bot.feed(bot.updates.photo(OWNER, caption="x" * 1100))
    assert (await bot.deps.links.page(OWNER, 0)).total == 0
    await bot.feed(bot.updates.photo(OWNER, caption="short"))

    [link] = (await bot.deps.links.page(OWNER, 0)).items
    resolved = await bot.deps.links.resolve(link.token)
    assert resolved is not None and resolved.protected and resolved.single_use


async def test_the_lock_can_be_switched_from_the_link_page(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    await bot.press(OWNER, callbacks.view(0, 0, token))
    assert texts.protection_line(False) in bot.telegram.edited_texts()[-1]

    await bot.press(OWNER, callbacks.toggle_protect(0, 0, token))
    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.LOCKED
    detail = bot.telegram.calls_to("editMessageText")[-1]
    assert texts.protection_line(True) in detail["text"]
    assert texts.lock_button(True) in [b["text"] for b in buttons(detail)]

    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    await bot.press(OWNER, callbacks.toggle_protect(0, 0, token))
    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.UNLOCKED
    await bot.command(FRIEND, f"/start {token}")
    assert sent_protection(bot, FRIEND) == [True, False]


async def test_only_the_owner_can_switch_the_lock(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")

    await bot.press(STRANGER, callbacks.toggle_protect(0, 0, token))

    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.LINK_GONE
    link = await bot.deps.links.resolve(token)
    assert link is not None and not link.protected


async def start_link(bot: Harness, **message: Any) -> str:
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    await bot.feed(bot.updates.message(OWNER, **message))
    return (await bot.deps.links.page(OWNER, 0)).items[0].token


def typed(bot: Harness, text: str, seconds: int = 2) -> dict[str, Any]:
    return bot.updates.message(OWNER, text=text, date=int(time.time()) + seconds)


def ask_panels(bot: Harness) -> list[dict[str, Any]]:
    return [p for _, p in bot.telegram.calls if texts.ASK_NAME in str(p.get("text", ""))]


async def test_a_link_can_be_named_right_after_its_content(bot):
    token = await start_link(bot, text="x")
    [asked] = ask_panels(bot)
    assert asked["text"] == f"{texts.SAVED}\n\n{texts.ASK_NAME}"
    assert buttons(asked) == [
        {"text": texts.BUTTON_FINISH, "callback_data": callbacks.finish(token), "style": "success"}
    ]

    named = typed(bot, "  صور   الرحلة ")
    await bot.feed(named)

    assert named["message"]["message_id"] in bot.telegram.deleted_ids()
    assert "الاسم: صور الرحلة" in bot.telegram.panel_texts()[-1]
    link = await bot.deps.links.resolve(token)
    assert link is not None and link.name == "صور الرحلة"

    await bot.press(OWNER, callbacks.links_list(0))
    listing = bot.telegram.calls_to("editMessageText")[-1]
    assert "رابط 1 · صور الرحلة" in [b["text"] for b in buttons(listing)]

    bot.telegram.clear()
    await bot.command(FRIEND, f"/start {token}")
    [notice] = bot.telegram.texts_to(OWNER)
    assert "الرابط: \u2068صور الرحلة\u2069" in notice


async def test_finishing_without_a_name(bot):
    token = await start_link(bot, text="x")

    await bot.press(OWNER, callbacks.finish(token))

    assert bot.telegram.edited_texts()[-1].startswith("تم إنشاء الرابط")
    await bot.feed(typed(bot, "not a name"))
    link = await bot.deps.links.resolve(token)
    assert link is not None and link.name is None
    assert bot.telegram.panel_texts()[-1] == texts.CREATE_FIRST


async def test_a_bad_name_asks_again(bot):
    token = await start_link(bot, text="x")

    await bot.feed(typed(bot, "ا" * 33))
    assert bot.telegram.panel_texts()[-1] == f"{texts.name_too_long(32)}\n\n{texts.ASK_NAME}"
    await bot.feed(bot.updates.photo(OWNER, date=int(time.time()) + 2))
    assert bot.telegram.panel_texts()[-1] == f"{texts.NAME_NOT_TEXT}\n\n{texts.ASK_NAME}"
    assert (await bot.deps.links.page(OWNER, 0)).total == 1

    await bot.feed(typed(bot, "ا" * 32))
    link = await bot.deps.links.resolve(token)
    assert link is not None and link.name == "ا" * 32


async def test_opening_a_friends_link_does_not_lose_the_new_one(bot):
    friends = await bot.create(FRIEND, LinkMode.PERMANENT, text="friend's whisper")
    token = await start_link(bot, text="x")

    await bot.command(OWNER, f"/start {friends}")
    assert bot.telegram.texts_to(OWNER)[-1] == "friend's whisper"
    await bot.feed(typed(bot, "for sara"))

    link = await bot.deps.links.resolve(token)
    assert link is not None and link.name == "for sara"
    assert bot.telegram.panel_texts()[-1].startswith("تم إنشاء الرابط")


async def test_messages_sent_together_are_not_taken_as_the_name(bot):
    token = await start_link(bot, text="the real secret")
    burst = bot.updates.text(OWNER, "see you at 8")
    await bot.feed(burst)

    link = await bot.deps.links.resolve(token)
    assert link is not None and link.name is None
    assert burst["message"]["message_id"] not in bot.telegram.deleted_ids()
    assert bot.telegram.panel_texts()[-1] == f"{texts.EXTRA_IGNORED}\n\n{texts.ASK_NAME}"


async def test_messages_racing_the_link_are_reported_with_the_prompt(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    sessions = bot.deps.sessions
    real = sessions.begin_create
    racing = bot.updates.text(OWNER, "second")

    async def interleaved(user_id: int, group: str | None, sent_at: float) -> Any:
        turn = await real(user_id, group, sent_at)
        if turn.state is CreateState.READY:
            await bot.feed(racing)
        return turn

    sessions.begin_create = interleaved
    try:
        await bot.feed(bot.updates.text(OWNER, "first"))
    finally:
        del sessions.begin_create

    [item] = (await bot.deps.links.page(OWNER, 0)).items
    link = await bot.deps.links.resolve(item.token)
    assert link is not None and link.content.text == "first" and link.name is None
    [asked] = ask_panels(bot)
    assert texts.EXTRA_IGNORED in asked["text"]


async def test_the_rest_of_an_album_does_not_end_the_naming_step(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    album = [bot.updates.photo(OWNER, f, media_group_id="album-9") for f in ("a", "b", "c")]
    await asyncio.gather(*(bot.feed(item) for item in album))
    assert bot.telegram.panel_texts()[-1] == "\n\n".join(
        ["تم حفظ الألبوم (3 عناصر).", texts.ASK_NAME]
    )

    await bot.feed(typed(bot, "album"))

    [item] = (await bot.deps.links.page(OWNER, 0)).items
    assert item.name == "album"


async def test_finishing_a_link_that_is_gone(bot):
    token = await start_link(bot, text="x")
    await bot.deps.links.disable(token, OWNER)

    await bot.press(OWNER, callbacks.finish(token))

    assert bot.telegram.calls_to("answerCallbackQuery")[-1]["text"] == texts.LINK_GONE
    assert bot.telegram.edited_texts()[-1] == texts.LINK_DISABLED


async def test_the_link_page_counts_opens_by_others(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    await bot.command(FRIEND, f"/start {token}")
    await bot.command(STRANGER, f"/start {token}")
    await bot.command(OWNER, f"/start {token}")
    await bot.press(OWNER, callbacks.preview(0, 0, token))

    await bot.press(OWNER, callbacks.view(0, 0, token))
    assert "مرات الفتح: 2" in bot.telegram.edited_texts()[-1]


async def test_a_failed_count_does_not_spoil_the_delivery(bot, monkeypatch, caplog):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    bot.telegram.clear()

    async def broken(token: str) -> None:
        raise RuntimeError("disk I/O error")

    monkeypatch.setattr(bot.deps.links, "record_open", broken)
    await bot.command(FRIEND, f"/start {token}")

    assert bot.telegram.texts_to(FRIEND) == ["x"]
    assert any("could not count an open" in r.getMessage() for r in caplog.records)


async def test_the_name_is_wiped_with_the_content(bot):
    token = await start_link(bot, text="x")
    await bot.feed(typed(bot, "secret name"))
    link = await bot.deps.links.resolve(token)
    assert link is not None and link.name == "secret name"

    await bot.deps.links.disable(token, OWNER)

    row = await bot.deps.db.fetch_one("SELECT name FROM links WHERE token = ?", (token,))
    assert row["name"] is None


async def test_naming_a_link_that_is_gone(bot):
    token = await start_link(bot, text="x")
    await bot.deps.links.disable(token, OWNER)

    await bot.feed(typed(bot, "late name"))

    assert bot.telegram.panel_texts()[-1] == texts.LINK_DISABLED
    await bot.feed(typed(bot, "again", 3))
    assert bot.telegram.panel_texts()[-1] == texts.CREATE_FIRST


async def test_voice_is_deleted_on_the_usual_timer(bot):
    voice = {"file_id": "v", "file_unique_id": "uv", "duration": 40}
    token = await bot.create(OWNER, LinkMode.PERMANENT, voice=voice)

    before = time.time()
    await bot.command(FRIEND, f"/start {token}")

    rows = await bot.deps.db.fetch_all("SELECT delete_at FROM pending_deletions")
    [delete_at] = [r["delete_at"] for r in rows]
    assert 4 <= delete_at - before <= 6


async def test_disabling_asks_first_from_the_created_panel(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    created = bot.telegram.calls_to("editMessageText")[-1]
    assert callbacks.confirm_disable(token) in [b.get("callback_data") for b in buttons(created)]

    await bot.press(OWNER, callbacks.confirm_disable(token))
    confirm = bot.telegram.calls_to("editMessageText")[-1]
    assert confirm["text"] == texts.CONFIRM_DISABLE
    assert [b["callback_data"] for b in buttons(confirm)] == [
        callbacks.disable(token),
        callbacks.finish(token),
    ]

    await bot.press(OWNER, callbacks.finish(token))
    assert bot.telegram.edited_texts()[-1].startswith("تم إنشاء الرابط")
    assert await bot.deps.links.resolve(token) is not None

    await bot.press(OWNER, callbacks.disable(token))
    assert await bot.deps.links.resolve(token) is None


async def test_disabling_asks_first_from_the_link_page(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    await bot.press(OWNER, callbacks.view(0, 0, token))
    detail = bot.telegram.calls_to("editMessageText")[-1]
    assert callbacks.confirm_remove(0, 0, token) in [
        b.get("callback_data") for b in buttons(detail)
    ]

    await bot.press(OWNER, callbacks.confirm_remove(0, 0, token))
    confirm = bot.telegram.calls_to("editMessageText")[-1]
    assert [b["callback_data"] for b in buttons(confirm)] == [
        callbacks.remove(0, token),
        callbacks.view(0, 0, token),
    ]
    await bot.press(OWNER, callbacks.view(0, 0, token))
    assert await bot.deps.links.resolve(token) is not None


async def test_strangers_cannot_reach_the_disable_confirmation(bot):
    token = await bot.create(OWNER, LinkMode.PERMANENT, text="x")
    await bot.press(STRANGER, callbacks.confirm_disable(token))
    await bot.press(STRANGER, callbacks.confirm_remove(0, 0, token))
    answers = [p.get("text") for p in bot.telegram.calls_to("answerCallbackQuery")[-2:]]
    assert answers == [texts.LINK_GONE, texts.LINK_GONE]


async def test_a_link_opened_while_the_bot_was_down_is_not_used_up(bot):
    token = await bot.create(OWNER, LinkMode.ONCE, text="whisper")
    bot.telegram.clear()

    stale = bot.updates.command(FRIEND, f"/start {token}")
    stale["message"]["date"] = int(time.time()) - 3 * 3600
    await bot.feed(stale)

    assert bot.telegram.texts_to(FRIEND) == [texts.STALE_OPEN]
    assert bot.telegram.texts_to(OWNER) == []
    await bot.command(FRIEND, f"/start {token}")
    assert bot.telegram.texts_to(FRIEND)[-1] == "whisper"


async def test_a_friend_without_voice_messages_is_told_why(bot):
    voice = {"file_id": "v", "file_unique_id": "uv", "duration": 4}
    once = await bot.create(OWNER, LinkMode.ONCE, voice=voice)
    permanent = await bot.create(OWNER, LinkMode.PERMANENT, voice=voice)
    bot.telegram.clear()

    for token in (once, permanent):
        bot.telegram.fail_next("sendVoice", 400, "Bad Request: VOICE_MESSAGES_FORBIDDEN")
        await bot.command(FRIEND, f"/start {token}")

    assert bot.telegram.texts_to(FRIEND) == [texts.NO_VOICE, texts.NO_VOICE]
    assert bot.telegram.texts_to(OWNER) == []
    assert await bot.deps.links.resolve(once) is not None


async def test_a_throttled_preview_says_to_wait(make_bot):
    harness = await make_bot(delivery_limit=1)
    token = await harness.create(OWNER, LinkMode.PERMANENT, text="x")

    await harness.press(OWNER, callbacks.preview(0, 0, token))
    await harness.press(OWNER, callbacks.preview(0, 0, token))

    toasts = [p.get("text") for p in harness.telegram.calls_to("answerCallbackQuery")[-2:]]
    assert toasts == [None, texts.PREVIEW_SLOW]


def test_help_mentions_open_notices():
    assert "يصلك إشعار باسمه" in texts.help_text(5)


async def test_a_forwarded_post_keeps_its_links(bot):
    token = await bot.create(
        OWNER,
        LinkMode.PERMANENT,
        text="news https://example.com 🙂",
        entities=[
            {"type": "text_link", "offset": 0, "length": 4, "url": "https://example.com/n"},
            {"type": "custom_emoji", "offset": 25, "length": 2, "custom_emoji_id": "5368"},
        ],
        link_preview_options={"prefer_small_media": True, "show_above_text": True},
        reply_markup={
            "inline_keyboard": [
                [{"text": "read", "url": "https://example.com"}],
                [{"text": "like", "callback_data": "like:1"}],
            ]
        },
    )
    bot.telegram.clear()

    await bot.command(FRIEND, f"/start {token}")

    [sent] = [
        p for n, p in bot.telegram.calls if n == "sendMessage" and int(p["chat_id"]) == FRIEND
    ]
    assert [e["type"] for e in sent["entities"]] == ["text_link", "custom_emoji"]
    assert sent["link_preview_options"] == {"prefer_small_media": True, "show_above_text": True}
    assert buttons(sent) == [{"text": "read", "url": "https://example.com"}]


async def make_album(bot: Harness, mode: LinkMode, group: str = "g-1", **first: Any) -> str:
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(mode, True))
    album = [
        bot.updates.photo(OWNER, "p1", media_group_id=group, **first),
        bot.updates.message(
            OWNER,
            media_group_id=group,
            video={
                "file_id": "v1",
                "file_unique_id": "uv1",
                "width": 1,
                "height": 1,
                "duration": 3,
            },
        ),
        bot.updates.photo(OWNER, "p2", media_group_id=group),
    ]
    await asyncio.gather(*(bot.feed(item) for item in album))
    [item] = (await bot.deps.links.page(OWNER, 0)).items
    await bot.press(OWNER, callbacks.finish(item.token))
    return item.token


async def test_a_friend_gets_the_whole_album_and_it_is_deleted(bot):
    token = await make_album(bot, LinkMode.PERMANENT)
    bot.telegram.clear()

    await bot.command(FRIEND, f"/start {token}")

    [group] = bot.telegram.calls_to("sendMediaGroup")
    media = group["media"]
    assert [m["type"] for m in media] == ["photo", "video", "photo"]
    assert group["protect_content"] is True
    rows = await bot.deps.db.fetch_all("SELECT chat_id FROM pending_deletions")
    assert [r["chat_id"] for r in rows] == [FRIEND, FRIEND, FRIEND]
    [notice] = bot.telegram.texts_to(OWNER)
    assert "النوع: ألبوم (3 عناصر)" in notice


async def test_a_one_time_album_is_used_up_once(bot):
    token = await make_album(bot, LinkMode.ONCE)

    await bot.command(FRIEND, f"/start {token}")
    await bot.command(STRANGER, f"/start {token}")

    assert len(bot.telegram.calls_to("sendMediaGroup")) == 1
    assert bot.telegram.texts_to(STRANGER)[-1] == texts.ALREADY_USED


async def test_a_failed_album_send_keeps_a_one_time_link(bot):
    token = await make_album(bot, LinkMode.ONCE)
    bot.telegram.fail_next("sendMediaGroup", 403, "Forbidden: bot was blocked by the user")

    await bot.command(FRIEND, f"/start {token}")

    assert await bot.deps.links.resolve(token) is not None


async def test_an_album_with_a_long_caption_is_refused_whole(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    album = [
        bot.updates.photo(OWNER, "p1", media_group_id="g-2"),
        bot.updates.photo(OWNER, "p2", media_group_id="g-2", caption="x" * 1100),
    ]
    await asyncio.gather(*(bot.feed(item) for item in album))

    assert (await bot.deps.links.page(OWNER, 0)).total == 0
    assert "التعليق في العنصر 2" in bot.telegram.panel_texts()[-1]
    assert not {item["message"]["message_id"] for item in album} & bot.telegram.deleted_ids()


async def test_an_album_item_that_arrives_late_is_still_cleaned_up(bot):
    await bot.press(OWNER, callbacks.CREATE)
    await bot.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
    on_time = bot.updates.photo(OWNER, "p1", media_group_id="g-3")
    late = bot.updates.photo(OWNER, "p2", media_group_id="g-3")

    await bot.feed(on_time)
    await bot.feed(late)

    [item] = (await bot.deps.links.page(OWNER, 0)).items
    link = await bot.deps.links.resolve(item.token)
    assert link is not None and link.content.kind is ContentType.PHOTO
    assert late["message"]["message_id"] in bot.telegram.deleted_ids()


async def test_previewing_an_album(bot):
    token = await make_album(bot, LinkMode.PERMANENT)
    await bot.press(OWNER, callbacks.preview(0, 0, token))
    assert len(bot.telegram.calls_to("sendMediaGroup")) == 1


async def test_two_albums_sent_together_keep_the_first_whole(make_bot):
    for run in range(10):
        harness = await make_bot()
        await harness.press(OWNER, callbacks.CREATE)
        await harness.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
        first = [harness.updates.photo(OWNER, f"a{n}", media_group_id=f"A{run}") for n in (1, 2, 3)]
        second = [
            harness.updates.photo(OWNER, f"b{n}", media_group_id=f"B{run}") for n in (1, 2, 3)
        ]
        await asyncio.gather(*(harness.feed(item) for item in first + second))

        [item] = (await harness.deps.links.page(OWNER, 0)).items
        link = await harness.deps.links.resolve(item.token)
        assert link is not None
        assert [i["file_id"] for i in link.content.meta["items"]] == ["a1", "a2", "a3"]
        deleted = harness.telegram.deleted_ids()
        assert {u["message"]["message_id"] for u in first} <= deleted
        assert not {u["message"]["message_id"] for u in second} & deleted
        assert texts.EXTRA_IGNORED in harness.telegram.panel_texts()[-1]


async def test_two_messages_sent_together_keep_the_first(make_bot):
    for _ in range(10):
        harness = await make_bot()
        await harness.press(OWNER, callbacks.CREATE)
        await harness.press(OWNER, callbacks.create_with(LinkMode.PERMANENT, False))
        await asyncio.gather(
            harness.feed(harness.updates.text(OWNER, "first")),
            harness.feed(harness.updates.text(OWNER, "second")),
        )
        [item] = (await harness.deps.links.page(OWNER, 0)).items
        link = await harness.deps.links.resolve(item.token)
        assert link is not None and link.content.text == "first"


async def test_a_refused_link_button_is_dropped_not_fatal(bot):
    token = await bot.create(
        OWNER,
        LinkMode.ONCE,
        text="post",
        reply_markup={"inline_keyboard": [[{"text": "me", "url": "tg://user?id=42"}]]},
    )
    bot.telegram.clear()
    bot.telegram.fail_next("sendMessage", 400, "Bad Request: BUTTON_USER_PRIVACY_RESTRICTED")

    await bot.command(FRIEND, f"/start {token}")

    sent = [p for n, p in bot.telegram.calls if n == "sendMessage" and int(p["chat_id"]) == FRIEND]
    assert [("reply_markup" in p) for p in sent] == [True, False]
    assert bot.telegram.texts_to(FRIEND)[-1] == "post"


async def test_an_unknown_preview_field_does_not_break_the_link(bot):
    token = await bot.create(
        OWNER,
        LinkMode.ONCE,
        text="read https://example.com",
        link_preview_options={"prefer_small_media": True, "some_new_field": True},
    )
    bot.telegram.clear()

    await bot.command(FRIEND, f"/start {token}")

    assert bot.telegram.texts_to(FRIEND) == ["read https://example.com"]


def test_buttons_are_coloured_by_what_they_do():
    def styles(markup):
        return {b.text: b.style for row in markup.inline_keyboard for b in row}

    ref = callbacks.LinkRef(0, 0, "AbCdEfGh")
    home = styles(keyboards.HOME)
    assert home[texts.BUTTON_CREATE] == "success"
    assert home[texts.BUTTON_MY_LINKS] == "primary"
    assert home[texts.BUTTON_HELP] is None

    created = styles(keyboards.created_link("https://t.me/b?start=x", "AbCdEfGh"))
    assert created[texts.BUTTON_COPY] == "primary"
    assert created[texts.BUTTON_DISABLE_LINK] == "danger"
    assert created[texts.BUTTON_BACK] is None

    detail = styles(keyboards.link_detail(ref, "https://t.me/b?start=x", False, True))
    assert detail[texts.BUTTON_DISABLE] == "danger"
    assert detail[texts.BUTTON_PREVIEW] is None

    confirm = styles(keyboards.confirm_remove(ref))
    assert confirm == {texts.BUTTON_CONFIRM_DISABLE: "danger", texts.BUTTON_CANCEL: None}
    assert styles(keyboards.confirm_forget(1))[texts.BUTTON_FORGET] == "danger"
    assert styles(keyboards.finish("AbCdEfGh"))[texts.BUTTON_FINISH] == "success"
    notice = styles(keyboards.open_notice("tg://user?id=1", None))
    assert notice == {texts.BUTTON_OPEN_CHAT: "primary", texts.BUTTON_CLOSE: None}
