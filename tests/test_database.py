import sqlite3
from datetime import UTC, datetime

import pytest
from telegram import Chat, Message

from linkbot.models import Content, ContentType, LinkMode
from linkbot.services.content import ContentSender
from linkbot.services.deletion import DeletionService
from linkbot.services.delivery import Delivery, DeliveryService
from linkbot.services.links import LinkService
from linkbot.services.throttle import Throttle
from linkbot.storage import Database, LinkRepository, PendingRepository


async def test_failed_transaction_rolls_back_and_connection_recovers(db):
    def fail(tx: sqlite3.Connection) -> None:
        tx.execute("INSERT INTO sessions (user_id, updated_at) VALUES (1, 0)")
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        await db.transact(fail)

    assert await db.fetch_all("SELECT * FROM sessions") == []
    await db.execute("INSERT INTO sessions (user_id, updated_at) VALUES (2, 0)")
    assert len(await db.fetch_all("SELECT * FROM sessions")) == 1


async def test_original_error_survives_an_aborted_transaction(db):
    def fail(tx: sqlite3.Connection) -> None:
        tx.execute("ROLLBACK")
        raise sqlite3.OperationalError("database or disk is full")

    with pytest.raises(sqlite3.OperationalError, match="disk is full"):
        await db.transact(fail)
    assert await db.fetch_all("SELECT 1") != []


async def test_wiped_content_does_not_linger_in_the_file(tmp_path):
    path = tmp_path / "bot.db"
    db = Database(path)
    db.open()
    repo = LinkRepository(db)
    secret = "very-private-sentence-" * 20
    await repo.insert("tokenAAAAAAAAAAA", 1, Content(kind=ContentType.TEXT, text=secret))
    await db.checkpoint()

    await repo.delete_all_for_owner(1)
    await db.checkpoint()
    db.close()

    raw = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    assert b"very-private-sentence" not in raw


def leftovers(directory, needle: bytes) -> list[str]:
    return [p.name for p in directory.iterdir() if needle in p.read_bytes()]


async def test_disabling_wipes_the_file_without_waiting_for_housekeeping(tmp_path, settings):
    db = Database(tmp_path / "bot.db")
    db.open()
    links = LinkService(LinkRepository(db), settings)
    secret = "disabled-secret-" * 20
    token = await links.create(1, Content(kind=ContentType.TEXT, text=secret))

    await links.disable(token, 1)

    assert leftovers(tmp_path, b"disabled-secret") == []
    db.close()


async def test_one_time_delivery_wipes_the_file_immediately(tmp_path, settings, job_queue):
    db = Database(tmp_path / "bot.db")
    db.open()
    links = LinkService(LinkRepository(db), settings)
    deletion = DeletionService(PendingRepository(db), settings)
    deletion.start(job_queue)
    delivery = DeliveryService(links, ContentSender(settings), deletion, Throttle(10, 60))
    secret = "once-secret-" * 20
    token = await links.create(1, Content(kind=ContentType.TEXT, text=secret), LinkMode.ONCE)

    class Bot:
        async def send_message(self, **kwargs):
            return Message(1, datetime.now(UTC), Chat(kwargs["chat_id"], Chat.PRIVATE))

    assert await delivery.open_link(Bot(), 5, 5, token) is Delivery.SENT
    assert leftovers(tmp_path, b"once-secret") == []
    db.close()
