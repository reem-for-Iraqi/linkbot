import time
from dataclasses import replace

import pytest
from apscheduler.jobstores.base import JobLookupError
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter, TelegramError

from linkbot.services.deletion import DeletionService, Outcome, attempt_delete
from tests.fakes import assert_real_call


class FakeBot:
    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.deleted: list[tuple[int, int]] = []
        self.attempts = 0

    async def delete_message(self, chat_id: int, message_id: int) -> bool:
        assert_real_call("delete_message", {"chat_id": chat_id, "message_id": message_id})
        self.attempts += 1
        if self.errors:
            raise self.errors.pop(0)
        self.deleted.append((chat_id, message_id))
        return True


@pytest.fixture
def service(pending_repo, settings, job_queue) -> DeletionService:
    deletion = DeletionService(pending_repo, settings)
    deletion.start(job_queue)
    return deletion


async def pending(db):
    return await db.fetch_all("SELECT * FROM pending_deletions")


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (None, Outcome.DONE),
        (BadRequest("Message to delete not found"), Outcome.DONE),
        (BadRequest("Message can't be deleted for everyone"), Outcome.GIVE_UP),
        (Forbidden("bot was blocked by the user"), Outcome.GIVE_UP),
        (NetworkError("timed out"), Outcome.RETRY),
        (TelegramError("something odd"), Outcome.RETRY),
    ],
)
async def test_attempt_outcomes(error, expected):
    bot = FakeBot(error) if error else FakeBot()
    outcome, wait = await attempt_delete(bot, 1, 2)
    assert outcome is expected
    assert wait is None


async def test_rate_limit_reports_the_wait():
    outcome, wait = await attempt_delete(FakeBot(RetryAfter(7)), 1, 2)
    assert outcome is Outcome.RETRY
    assert wait == 7


def test_backoff_doubles_and_caps(service, settings):
    assert service.backoff(1) == settings.delete_backoff_base
    assert service.backoff(2) == settings.delete_backoff_base * 2
    assert service.backoff(50) == settings.delete_backoff_max


async def test_scheduled_copy_is_deleted_on_time(service, job_queue, db, settings):
    await service.schedule(1, 2)
    assert len(await pending(db)) == 1
    [job] = job_queue.active
    assert job.when == settings.delete_after

    bot = FakeBot()
    await job_queue.fire(job, bot)

    assert bot.deleted == [(1, 2)]
    assert await pending(db) == []
    assert job_queue.active == []


async def test_rescheduling_replaces_the_previous_job(service, job_queue):
    await service.schedule(1, 2)
    await service.schedule(1, 2, delay=0)
    assert [job.when for job in job_queue.active] == [0]


async def test_failed_attempt_is_retried_with_backoff(service, job_queue, db, settings):
    await service.schedule(1, 2)
    await job_queue.fire(job_queue.active[0], FakeBot(NetworkError("down")))

    [retry] = job_queue.active
    assert retry.when == settings.delete_backoff_base
    assert (await pending(db))[0]["attempts"] == 1

    bot = FakeBot()
    await job_queue.fire(retry, bot)
    assert bot.deleted == [(1, 2)]
    assert await pending(db) == []


async def test_rate_limit_wait_is_respected(service, job_queue):
    await service.schedule(1, 2)
    await job_queue.fire(job_queue.active[0], FakeBot(RetryAfter(42)))
    assert [job.when for job in job_queue.active] == [42]


async def test_job_hands_over_to_the_sweeper(service, job_queue, db, settings):
    await service.schedule(1, 2)
    bot = FakeBot(*[NetworkError("down")] * settings.delete_max_retries)
    for _ in range(settings.delete_max_retries):
        await job_queue.fire(job_queue.active[0], bot)

    assert job_queue.active == []
    assert len(await pending(db)) == 1


async def test_permanent_refusal_is_not_retried(service, job_queue, db):
    await service.schedule(1, 2)
    await job_queue.fire(job_queue.active[0], FakeBot(BadRequest("Message can't be deleted")))
    assert job_queue.active == []
    assert await pending(db) == []


async def test_gives_up_after_max_attempts(pending_repo, settings, job_queue, db):
    deletion = DeletionService(
        pending_repo, replace(settings, pending_max_attempts=2, delete_max_retries=2)
    )
    deletion.start(job_queue)
    await deletion.schedule(1, 2)

    bot = FakeBot(NetworkError("down"), NetworkError("down"))
    await job_queue.fire(job_queue.active[0], bot)
    await job_queue.fire(job_queue.active[0], bot)

    assert job_queue.active == []
    assert await pending(db) == []


async def test_sweep_handles_overdue_rows(service, pending_repo, job_queue, db):
    await pending_repo.add(1, 2, time.time() - 3600)
    await pending_repo.add(1, 3, time.time() + 3600)
    bot = FakeBot()

    await job_queue.fire_repeating("deletion-sweep", bot)

    assert bot.deleted == [(1, 2)]
    assert [row["message_id"] for row in await pending(db)] == [3]


async def test_sweep_stops_on_rate_limit(service, pending_repo, job_queue, db):
    for message_id in (1, 2, 3):
        await pending_repo.add(1, message_id, time.time() - 3600)
    bot = FakeBot(RetryAfter(30))

    await job_queue.fire_repeating("deletion-sweep", bot)

    assert bot.attempts == 1
    assert len(await pending(db)) == 3


async def test_sweep_drops_rows_past_telegram_limit(service, db, job_queue):
    old = time.time() - 49 * 3600
    await db.execute(
        "INSERT INTO pending_deletions (chat_id, message_id, delete_at, attempts, created_at) "
        "VALUES (1, 2, ?, 0, ?)",
        (old, old),
    )
    bot = FakeBot()
    await job_queue.fire_repeating("deletion-sweep", bot)
    assert bot.attempts == 0
    assert await pending(db) == []


async def test_recover_requeues_and_clamps_far_future(service, pending_repo, job_queue):
    now = time.time()
    await pending_repo.add(1, 1, now - 10)
    await pending_repo.add(1, 2, now + 10_000)
    await pending_repo.add(1, 3, now + 60)

    await service.recover()

    delays = sorted(round(job.when) for job in job_queue.active)
    assert delays == [0, 0, 60]


async def test_without_job_queue_rows_wait_for_the_sweeper(pending_repo, settings, db):
    deletion = DeletionService(pending_repo, settings)
    await deletion.schedule(1, 2)
    assert len(await pending(db)) == 1


async def test_recovery_keeps_long_configured_delays(pending_repo, settings, job_queue):
    deletion = DeletionService(pending_repo, replace(settings, delete_after=600))
    deletion.start(job_queue)
    await pending_repo.add(1, 2, time.time() + 590)

    await deletion.recover()

    [job] = job_queue.active
    assert 580 < job.when <= 590


async def test_recovery_spreads_overdue_rows(service, pending_repo, job_queue):
    for message_id in range(5):
        await pending_repo.add(1, message_id, time.time() - 10)

    await service.recover()

    delays = sorted(job.when for job in job_queue.active)
    assert delays[0] == 0
    assert delays == sorted(set(delays))


async def test_recovery_continues_the_backoff(service, pending_repo, job_queue, db, settings):
    await pending_repo.add(1, 2, time.time() - 10)
    await db.execute("UPDATE pending_deletions SET attempts = 1")

    await service.recover()
    await job_queue.fire(job_queue.active[0], FakeBot(NetworkError("down")))

    [retry] = job_queue.active
    assert retry.when == service.backoff(2)
    assert (await pending(db))[0]["attempts"] == 2


async def test_recovery_beyond_the_limit_is_left_to_the_sweeper(
    pending_repo, settings, job_queue, db
):
    deletion = DeletionService(pending_repo, replace(settings, recovery_limit=2))
    deletion.start(job_queue)
    for message_id in range(5):
        await pending_repo.add(1, message_id, time.time() - 3600)

    await deletion.recover()
    assert len(job_queue.active) == 2

    bot = FakeBot()
    await job_queue.fire_repeating("deletion-sweep", bot)
    assert len(bot.deleted) == 5


async def test_replacing_a_job_that_just_fired_is_harmless(service, job_queue):
    await service.schedule(1, 2)

    def gone() -> None:
        raise JobLookupError("already running")

    job_queue.active[0].schedule_removal = gone
    await service.schedule(1, 2, delay=0)
    assert job_queue.active[-1].when == 0
