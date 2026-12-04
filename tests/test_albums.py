import asyncio

from linkbot.bot.albums import Albums


async def test_waiters_learn_the_outcome():
    albums = Albums()
    waiter = asyncio.create_task(albums.linked("1:g"))
    await asyncio.sleep(0)
    albums.settle("1:g", True)
    assert await waiter is True


async def test_outcome_settled_before_anyone_waits_is_kept():
    albums = Albums()
    albums.settle("1:g", False)
    assert await albums.linked("1:g") is False


async def test_waiting_gives_up_safely():
    albums = Albums(wait_limit=0.01)
    assert await albums.linked("1:never") is False


async def test_albums_are_separate():
    albums = Albums()
    albums.settle("1:a", True)
    albums.settle("1:b", False)
    assert await albums.linked("1:a") is True
    assert await albums.linked("1:b") is False
