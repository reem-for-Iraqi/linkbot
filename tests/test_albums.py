import asyncio
import time
from datetime import UTC, datetime

from telegram import Chat, Message

from linkbot.bot.albums import Albums


def item(message_id: int) -> Message:
    return Message(message_id, datetime.now(UTC), Chat(1, Chat.PRIVATE))


async def test_waiters_learn_the_outcome():
    albums = Albums(quiet=0.05)
    waiter = asyncio.create_task(albums.linked("1:g"))
    await asyncio.sleep(0)
    albums.settle("1:g", True)
    assert await waiter is True


async def test_outcome_settled_before_anyone_waits_is_kept():
    albums = Albums(quiet=0.05)
    albums.settle("1:g", False)
    assert await albums.linked("1:g") is False


async def test_waiting_gives_up_safely():
    albums = Albums(quiet=0.05, wait_limit=0.01)
    assert await albums.linked("1:never") is False


async def test_albums_are_separate():
    albums = Albums(quiet=0.05)
    albums.settle("1:a", True)
    albums.settle("1:b", False)
    assert await albums.linked("1:a") is True
    assert await albums.linked("1:b") is False


async def test_items_arriving_together_are_collected_in_order():
    albums = Albums(quiet=0.05)
    collecting = asyncio.create_task(albums.collect("1:g", item(12)))
    await asyncio.sleep(0.01)
    assert albums.join("1:g", item(11))
    assert albums.join("1:g", item(13))

    collected = await collecting
    assert [m.message_id for m in collected] == [11, 12, 13]
    assert not albums.join("1:g", item(14))


async def test_an_item_that_beats_the_collector_still_counts():
    albums = Albums(quiet=0.05)
    assert albums.join("1:g", item(2))
    collected = await albums.collect("1:g", item(1))
    assert [m.message_id for m in collected] == [1, 2]


async def test_collecting_stops_at_the_limit():
    albums = Albums(quiet=0.05, collect_limit=0.12)
    started = time.monotonic()
    collecting = asyncio.create_task(albums.collect("1:g", item(1)))
    while not collecting.done():
        albums.join("1:g", item(2))
        await asyncio.sleep(0.02)
    assert time.monotonic() - started < 0.3
