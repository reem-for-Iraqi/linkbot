from datetime import UTC, datetime

import pytest
from telegram import Chat, Message
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter

from linkbot.models import Content, ContentType
from linkbot.services.content import ContentSender
from linkbot.services.deletion import DeletionService
from linkbot.services.delivery import Delivery, DeliveryService
from linkbot.services.links import LinkService
from linkbot.services.throttle import Throttle
from tests.fakes import assert_real_call


class FakeBot:
    def __init__(self, on_send=None) -> None:
        self.on_send = on_send
        self.sent = 0

    async def send_message(self, **kwargs):
        assert_real_call("send_message", kwargs)
        self.sent += 1
        if self.on_send:
            await self.on_send()
        return Message(self.sent, datetime.now(UTC), Chat(kwargs["chat_id"], Chat.PRIVATE))


@pytest.fixture
def links(link_repo, settings) -> LinkService:
    return LinkService(link_repo, settings)


@pytest.fixture
def deletion(pending_repo, settings, job_queue) -> DeletionService:
    service = DeletionService(pending_repo, settings)
    service.start(job_queue)
    return service


def make_delivery(links, deletion, settings, limit=10) -> DeliveryService:
    return DeliveryService(links, ContentSender(settings), deletion, Throttle(limit, 60))


async def test_open_link_sends_and_schedules_deletion(links, deletion, settings, job_queue):
    token = await links.create(1, Content(kind=ContentType.TEXT, text="hi"))
    delivery = make_delivery(links, deletion, settings)

    assert await delivery.open_link(FakeBot(), 5, 5, token) is Delivery.SENT
    [job] = job_queue.active
    assert job.name == "delete-copy"
    assert job.when == settings.delete_after


async def test_unknown_link(links, deletion, settings):
    delivery = make_delivery(links, deletion, settings)
    result = await delivery.open_link(FakeBot(), 5, 5, "doesnotexist123")
    assert result is Delivery.UNAVAILABLE


async def test_throttled_user(links, deletion, settings):
    token = await links.create(1, Content(kind=ContentType.TEXT, text="hi"))
    delivery = make_delivery(links, deletion, settings, limit=1)
    assert await delivery.open_link(FakeBot(), 5, 5, token) is Delivery.SENT
    assert await delivery.open_link(FakeBot(), 5, 5, token) is Delivery.THROTTLED


async def test_link_disabled_mid_delivery_is_removed_at_once(links, deletion, settings, job_queue):
    token = await links.create(1, Content(kind=ContentType.TEXT, text="hi"))
    delivery = make_delivery(links, deletion, settings)

    async def disable_now():
        await links.disable(token, 1)

    assert await delivery.open_link(FakeBot(disable_now), 5, 5, token) is Delivery.SENT
    assert [job.when for job in job_queue.active] == [0]


async def test_blocked_recipient(links, deletion, settings, job_queue):
    token = await links.create(1, Content(kind=ContentType.TEXT, text="hi"))
    delivery = make_delivery(links, deletion, settings)

    async def blocked():
        raise Forbidden("bot was blocked by the user")

    assert await delivery.open_link(FakeBot(blocked), 5, 5, token) is Delivery.BLOCKED
    assert job_queue.active == []


@pytest.mark.parametrize("error", [NetworkError("timed out"), RetryAfter(60)])
async def test_temporary_failure_asks_to_try_again(links, deletion, settings, error):
    token = await links.create(1, Content(kind=ContentType.TEXT, text="hi"))
    delivery = make_delivery(links, deletion, settings)

    async def fail():
        raise error

    assert await delivery.open_link(FakeBot(fail), 5, 5, token) is Delivery.TRY_AGAIN
    assert await links.resolve(token) is not None


async def test_rejected_content_reads_as_unavailable(links, deletion, settings):
    token = await links.create(1, Content(kind=ContentType.TEXT, text="hi"))
    delivery = make_delivery(links, deletion, settings)

    async def fail():
        raise BadRequest("Bad Request: wrong file identifier")

    assert await delivery.open_link(FakeBot(fail), 5, 5, token) is Delivery.UNAVAILABLE


async def test_previews_count_towards_the_throttle(links, deletion, settings):
    token = await links.create(1, Content(kind=ContentType.TEXT, text="hi"))
    delivery = make_delivery(links, deletion, settings, limit=1)
    link = await links.resolve_owned(token, 1)
    assert await delivery.preview(FakeBot(), 1, link) is Delivery.SENT
    assert await delivery.preview(FakeBot(), 1, link) is Delivery.THROTTLED


async def test_broken_content_reads_as_unavailable(links, deletion, settings):
    token = await links.create(1, Content(kind=ContentType.PHOTO))
    delivery = make_delivery(links, deletion, settings)
    assert await delivery.open_link(FakeBot(), 5, 5, token) is Delivery.UNAVAILABLE


async def test_on_opened_runs_only_after_a_successful_delivery(links, deletion, settings):
    token = await links.create(1, Content(kind=ContentType.TEXT, text="hi"))
    delivery = make_delivery(links, deletion, settings)
    announced: list[tuple[str, bool]] = []

    def record(link, delivered):
        announced.append((link.token, delivered))

    async def fail():
        raise BadRequest("Bad Request: wrong file identifier")

    await delivery.open_link(FakeBot(fail), 5, 5, token, on_opened=record)
    await delivery.open_link(FakeBot(), 5, 5, "doesNotExist123", on_opened=record)
    assert announced == []

    await delivery.open_link(FakeBot(), 5, 5, token, on_opened=record)
    assert announced == [(token, True)]
