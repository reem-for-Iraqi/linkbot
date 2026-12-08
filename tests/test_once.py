import asyncio
import time
from datetime import UTC, datetime

import httpx
import pytest
from telegram import Chat, Message
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter

from linkbot.models import Content, ContentType, LinkMode
from linkbot.services.content import ContentSender
from linkbot.services.deletion import DeletionService
from linkbot.services.delivery import Delivery, DeliveryService
from linkbot.services.links import STALE_CLAIM_AFTER, DisableResult, LinkService
from linkbot.services.throttle import Throttle
from tests.fakes import assert_real_call

SECRET = Content(
    kind=ContentType.PHOTO,
    file_id="photo-file-id",
    text="caption",
    entities=[{"type": "bold", "offset": 0, "length": 3}],
    meta={"has_spoiler": True},
)


class FakeBot:
    def __init__(self, error: Exception | None = None, delay: float = 0) -> None:
        self.error = error
        self.delay = delay
        self.sent: list[int] = []

    async def send_photo(self, chat_id, **kwargs):
        assert_real_call("send_photo", {"chat_id": chat_id, **kwargs})
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        self.sent.append(chat_id)
        return Message(len(self.sent), datetime.now(UTC), Chat(chat_id, Chat.PRIVATE))


@pytest.fixture
def links(link_repo, settings) -> LinkService:
    return LinkService(link_repo, settings)


@pytest.fixture
def delivery(links, pending_repo, settings, job_queue) -> DeliveryService:
    deletion = DeletionService(pending_repo, settings)
    deletion.start(job_queue)
    return DeliveryService(links, ContentSender(settings), deletion, Throttle(100, 60))


async def stored_content(db, token):
    return await db.fetch_one(
        "SELECT file_id, text, entities, meta, is_active, consumed_at FROM links WHERE token = ?",
        (token,),
    )


async def test_first_click_gets_content_second_sees_used(links, delivery, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    bot = FakeBot()

    assert await delivery.open_link(bot, 10, 10, token) is Delivery.SENT
    assert await delivery.open_link(bot, 11, 11, token) is Delivery.USED
    assert bot.sent == [10]


async def test_content_is_wiped_after_delivery(links, delivery, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    await delivery.open_link(FakeBot(), 10, 10, token)

    row = await stored_content(db, token)
    assert row["file_id"] is None
    assert row["text"] is None
    assert row["entities"] is None
    assert row["meta"] is None
    assert row["is_active"] == 0
    assert row["consumed_at"] is not None


async def test_owner_click_burns_the_link(links, delivery):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    assert await delivery.open_link(FakeBot(), 1, 1, token) is Delivery.SENT
    assert await delivery.open_link(FakeBot(), 2, 2, token) is Delivery.USED


async def test_simultaneous_clicks_deliver_once(links, delivery):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    bot = FakeBot(delay=0.01)

    results = await asyncio.gather(
        *(delivery.open_link(bot, chat, chat, token) for chat in range(10, 20))
    )

    assert results.count(Delivery.SENT) == 1
    assert set(results) <= {Delivery.SENT, Delivery.TRY_AGAIN, Delivery.USED}
    assert len(bot.sent) == 1
    assert await delivery.open_link(bot, 99, 99, token) is Delivery.USED


@pytest.mark.parametrize("error", [BadRequest("wrong file id"), NetworkError("timed out")])
async def test_failed_send_still_burns_the_link(links, delivery, db, error):
    token = await links.create(1, SECRET, LinkMode.ONCE)

    assert await delivery.open_link(FakeBot(error), 10, 10, token) is Delivery.ONCE_FAILED
    assert await delivery.open_link(FakeBot(), 11, 11, token) is Delivery.USED
    assert (await stored_content(db, token))["file_id"] is None


async def test_blocked_recipient_keeps_the_link_valid(links, delivery, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    error = Forbidden("bot was blocked by the user")
    assert await delivery.open_link(FakeBot(error), 10, 10, token) is Delivery.BLOCKED
    assert (await stored_content(db, token))["file_id"] == SECRET.file_id
    assert await delivery.open_link(FakeBot(), 11, 11, token) is Delivery.SENT


async def test_flood_control_keeps_the_link_valid(links, delivery, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    assert await delivery.open_link(FakeBot(RetryAfter(60)), 10, 10, token) is Delivery.TRY_AGAIN
    row = await stored_content(db, token)
    assert row["is_active"] == 1
    assert row["consumed_at"] is None
    assert await delivery.open_link(FakeBot(), 11, 11, token) is Delivery.SENT


async def test_owner_disabling_mid_delivery_beats_the_release(links, delivery, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)

    class DisableThenRefuse(FakeBot):
        async def send_photo(self, chat_id, **kwargs):
            assert await links.disable(token, 1) is DisableResult.ALREADY_DISABLED
            raise RetryAfter(60)

    assert await delivery.open_link(DisableThenRefuse(), 10, 10, token) is Delivery.UNAVAILABLE
    row = await stored_content(db, token)
    assert row["is_active"] == 0
    assert row["file_id"] is None
    assert await delivery.open_link(FakeBot(), 11, 11, token) is Delivery.USED


async def test_startup_wipes_even_fresh_interrupted_claims(links, link_repo, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    assert await link_repo.claim(token) is not None
    assert await links.wipe_interrupted() == 0
    assert await links.wipe_interrupted(grace=0) == 1
    assert (await stored_content(db, token))["file_id"] is None


async def test_throttled_click_does_not_burn(links, pending_repo, settings, job_queue):
    deletion = DeletionService(pending_repo, settings)
    deletion.start(job_queue)
    delivery = DeliveryService(links, ContentSender(settings), deletion, Throttle(1, 60))
    other = await links.create(1, SECRET)
    token = await links.create(1, SECRET, LinkMode.ONCE)

    await delivery.open_link(FakeBot(), 10, 10, other)
    assert await delivery.open_link(FakeBot(), 10, 10, token) is Delivery.THROTTLED
    assert await links.resolve(token) is not None


async def test_owner_disable_wipes_and_reads_as_unavailable(links, delivery, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    await links.disable(token, 1)

    assert (await stored_content(db, token))["file_id"] is None
    assert await delivery.open_link(FakeBot(), 10, 10, token) is Delivery.UNAVAILABLE


async def test_disabling_a_permanent_link_wipes_it_too(links, db):
    token = await links.create(1, SECRET)
    await links.disable(token, 1)
    row = await stored_content(db, token)
    assert row["file_id"] is None
    assert row["text"] is None


async def test_preview_does_not_consume(links, delivery):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    link = await links.resolve_owned(token, 1)

    assert await delivery.preview(FakeBot(), 1, link)
    assert await links.resolve(token) is not None


async def test_interrupted_claim_is_wiped_by_housekeeping(links, link_repo, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    assert await link_repo.claim(token) is not None
    await db.execute(
        "UPDATE links SET disabled_at = ? WHERE token = ?",
        (time.time() - STALE_CLAIM_AFTER - 1, token),
    )

    assert await links.wipe_interrupted() == 1
    assert (await stored_content(db, token))["file_id"] is None
    assert await links.wipe_interrupted() == 0


async def test_recent_claim_is_left_alone(links, link_repo):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    await link_repo.claim(token)
    assert await links.wipe_interrupted() == 0


async def test_claim_ignores_permanent_links(links, link_repo):
    token = await links.create(1, SECRET)
    assert await link_repo.claim(token) is None
    assert await links.resolve(token) is not None


async def test_listing_shows_mode(links):
    await links.create(1, SECRET, LinkMode.ONCE)
    page = await links.page(1, 0)
    assert page.items[0].mode == LinkMode.ONCE


async def test_housekeeping_leaves_running_deliveries_alone(links, link_repo, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    claim = await links.claim(token, 10)
    await db.execute("UPDATE links SET disabled_at = 1, consumed_at = 1 WHERE token = ?", (token,))

    assert await links.wipe_interrupted() == 0
    assert (await stored_content(db, token))["file_id"] == SECRET.file_id
    assert claim is not None


async def test_a_release_never_revives_an_empty_link(links, link_repo, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    stamp = await link_repo.claim(token)
    await link_repo.wipe(token)

    assert not await link_repo.release(token, stamp)
    assert (await stored_content(db, token))["is_active"] == 0


async def test_clicks_during_a_delivery_are_asked_to_retry(links, delivery):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    second: list[Delivery] = []

    class SlowBot(FakeBot):
        async def send_photo(self, chat_id, **kwargs):
            second.append(await delivery.open_link(FakeBot(), 20, 20, token))
            raise RetryAfter(60)

    assert await delivery.open_link(SlowBot(), 10, 10, token) is Delivery.TRY_AGAIN
    assert second == [Delivery.TRY_AGAIN]
    assert await delivery.open_link(FakeBot(), 30, 30, token) is Delivery.SENT


@pytest.mark.parametrize(
    "cause",
    [httpx.ConnectError("refused"), httpx.ConnectTimeout("slow"), httpx.PoolTimeout("busy")],
)
async def test_failing_to_reach_telegram_keeps_the_link(links, delivery, db, cause):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    error = NetworkError("could not connect")
    error.__cause__ = cause

    assert await delivery.open_link(FakeBot(error), 10, 10, token) is Delivery.TRY_AGAIN
    assert (await stored_content(db, token))["file_id"] == SECRET.file_id


async def test_a_read_timeout_still_burns_the_link(links, delivery, db, caplog):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    error = NetworkError("timed out")
    error.__cause__ = httpx.ReadTimeout("no answer")

    assert await delivery.open_link(FakeBot(error), 10, 10, token) is Delivery.ONCE_FAILED
    assert (await stored_content(db, token))["file_id"] is None


async def test_on_opened_runs_after_the_claim_is_settled(links, delivery, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    seen = []

    def record(link, delivered):
        seen.append((links.claimed_by(token) is not None, delivered))

    assert await delivery.open_link(FakeBot(), 10, 10, token, on_opened=record) is Delivery.SENT
    assert seen == [(False, True)]
    assert (await stored_content(db, token))["file_id"] is None


async def test_a_failed_wipe_still_counts_as_delivered_and_is_cleaned_up_later(
    links, link_repo, delivery, db, monkeypatch, caplog
):
    token = await links.create(1, SECRET, LinkMode.ONCE)

    async def broken_wipe(token):
        raise RuntimeError("disk I/O error")

    monkeypatch.setattr(link_repo, "wipe", broken_wipe)
    assert await delivery.open_link(FakeBot(), 10, 10, token) is Delivery.SENT
    assert not links.claimed_by(token) is not None
    assert any("housekeeping will wipe it" in r.getMessage() for r in caplog.records)

    monkeypatch.undo()
    assert await delivery.open_link(FakeBot(), 11, 11, token) is Delivery.USED
    await links.wipe_interrupted(grace=0)
    assert (await stored_content(db, token))["file_id"] is None


async def test_an_unsure_one_time_delivery_is_reported_to_the_owner(links, delivery):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    seen = []

    def record(link, delivered):
        seen.append(delivered)

    error = NetworkError("Bad Gateway")
    result = await delivery.open_link(FakeBot(error), 10, 10, token, on_opened=record)
    assert result is Delivery.ONCE_FAILED
    assert seen == [False]


async def test_using_a_one_time_link_wipes_its_name(links, delivery, db):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    assert await links.set_name(token, 1, "for Sara")

    assert await delivery.open_link(FakeBot(), 10, 10, token) is Delivery.SENT

    row = await db.fetch_one("SELECT name FROM links WHERE token = ?", (token,))
    assert row["name"] is None


async def test_a_double_tap_by_the_same_person_gets_no_error(links, delivery):
    token = await links.create(1, SECRET, LinkMode.ONCE)
    bot = FakeBot(delay=0.05)

    opening = asyncio.create_task(delivery.open_link(bot, 10, 10, token))
    while not links.claimed_by(token) is not None:
        await asyncio.sleep(0.001)
    again = await delivery.open_link(bot, 10, 10, token)
    other = await delivery.open_link(bot, 11, 11, token)

    assert await opening is Delivery.SENT
    assert again is Delivery.OPENING
    assert other is Delivery.TRY_AGAIN
    assert bot.sent == [10]


async def test_a_recipient_without_voice_messages_keeps_the_link_valid(links, delivery, db):
    voice = Content(kind=ContentType.VOICE, file_id="voice-1", meta={"duration": 40})
    token = await links.create(1, voice, LinkMode.ONCE)

    class NoVoice:
        async def send_voice(self, chat_id, **kwargs):
            assert_real_call("send_voice", {"chat_id": chat_id, **kwargs})
            raise BadRequest("Voice_messages_forbidden")

    assert await delivery.open_link(NoVoice(), 10, 10, token) is Delivery.NO_VOICE
    assert (await stored_content(db, token))["is_active"] == 1
