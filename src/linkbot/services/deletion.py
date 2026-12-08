import asyncio
import logging
import time
from contextlib import suppress
from dataclasses import dataclass
from enum import Enum, auto

from apscheduler.jobstores.base import JobLookupError
from telegram import Bot
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter, TelegramError
from telegram.ext import ContextTypes, Job, JobQueue

from linkbot.config import HOUR, TELEGRAM_DELETE_LIMIT, Settings
from linkbot.services.retry import retry_after_seconds
from linkbot.storage import PendingRepository

log = logging.getLogger(__name__)

ALREADY_GONE = ("message to delete not found", "message_id_invalid")

RECOVERY_SPACING = 0.05
PLAYBACK_CAP = HOUR

RUN_EVEN_IF_LATE = {"misfire_grace_time": None}

Key = tuple[int, int]


@dataclass(frozen=True, slots=True)
class _Task:
    chat_id: int
    message_id: int
    attempt: int


class Outcome(Enum):
    DONE = auto()
    RETRY = auto()
    GIVE_UP = auto()


async def attempt_delete(bot: Bot, chat_id: int, message_id: int) -> tuple[Outcome, float | None]:
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except RetryAfter as exc:
        seconds = retry_after_seconds(exc)
        log.info("deleting %s/%s rate limited, retry in %.0fs", chat_id, message_id, seconds)
        return Outcome.RETRY, seconds
    except BadRequest as exc:
        if any(marker in str(exc).lower() for marker in ALREADY_GONE):
            return Outcome.DONE, None
        log.warning("telegram refused to delete %s/%s: %s", chat_id, message_id, exc)
        return Outcome.GIVE_UP, None
    except Forbidden as exc:
        log.warning(
            "cannot delete %s/%s, the chat is closed to the bot: %s", chat_id, message_id, exc
        )
        return Outcome.GIVE_UP, None
    except NetworkError as exc:
        log.info("network error while deleting %s/%s: %s", chat_id, message_id, exc)
        return Outcome.RETRY, None
    except TelegramError as exc:
        log.warning("deleting %s/%s failed: %s", chat_id, message_id, exc)
        return Outcome.RETRY, None
    return Outcome.DONE, None


class DeletionService:
    def __init__(self, pending: PendingRepository, settings: Settings) -> None:
        self._pending = pending
        self._settings = settings
        self._job_queue: JobQueue[ContextTypes.DEFAULT_TYPE] | None = None
        self._jobs: dict[Key, Job[ContextTypes.DEFAULT_TYPE]] = {}

    def start(self, job_queue: JobQueue[ContextTypes.DEFAULT_TYPE]) -> None:
        self._job_queue = job_queue
        job_queue.run_repeating(
            self._sweep,
            interval=self._settings.sweep_interval,
            first=self._settings.sweep_interval,
            name="deletion-sweep",
            job_kwargs=RUN_EVEN_IF_LATE,
        )

    def lifetime(self, playback: float = 0) -> float:
        extra = min(max(playback, 0.0), PLAYBACK_CAP)
        return min(self._settings.delete_after + extra, TELEGRAM_DELETE_LIMIT - HOUR)

    async def schedule(self, chat_id: int, message_id: int, delay: float | None = None) -> None:
        if delay is None:
            delay = self._settings.delete_after
        try:
            await self._pending.add(chat_id, message_id, time.time() + delay)
        except Exception:
            log.exception("could not persist pending deletion %s/%s", chat_id, message_id)
        previous = self._jobs.pop((chat_id, message_id), None)
        if previous is not None:
            with suppress(JobLookupError):
                previous.schedule_removal()
        self._enqueue(chat_id, message_id, delay, attempt=1)

    async def recover(self) -> None:
        now = time.time()
        dropped = await self._pending.purge_exhausted(
            now - self._settings.pending_max_age, self._settings.pending_max_attempts
        )
        rows = await self._pending.earliest(self._settings.recovery_limit)
        if not rows and not dropped:
            return

        log.info("recovering %d pending deletion(s), dropped %d", len(rows), dropped)
        longest_wait = max(self.lifetime(PLAYBACK_CAP), self._settings.delete_backoff_max)
        horizon = longest_wait + self._settings.clock_skew_grace
        for index, row in enumerate(rows):
            remaining = row.delete_at - now
            if remaining > horizon:
                log.warning(
                    "deletion of %s/%s is due %.0fs from now, treating it as overdue",
                    row.chat_id,
                    row.message_id,
                    remaining,
                )
                remaining = 0
            remaining = max(remaining, index * RECOVERY_SPACING)
            self._enqueue(row.chat_id, row.message_id, remaining, attempt=row.attempts + 1)

    def backoff(self, attempts: int) -> float:
        exponent = min(max(0, attempts - 1), 16)
        return min(
            self._settings.delete_backoff_max,
            self._settings.delete_backoff_base * float(2**exponent),
        )

    async def settle(
        self,
        chat_id: int,
        message_id: int,
        outcome: Outcome,
        wait: float | None,
        previous_attempts: int,
    ) -> float | None:
        if outcome is not Outcome.RETRY:
            await self._pending.remove(chat_id, message_id)
            return None

        delay = wait if wait is not None else self.backoff(previous_attempts + 1)
        attempts = await self._pending.bump(chat_id, message_id, time.time() + delay)
        if attempts is None:
            return None
        if attempts >= self._settings.pending_max_attempts:
            log.error(
                "gave up deleting %s/%s after %d attempts, the copy may still exist",
                chat_id,
                message_id,
                attempts,
            )
            await self._pending.remove(chat_id, message_id)
            return None
        return delay

    def _enqueue(self, chat_id: int, message_id: int, delay: float, attempt: int) -> None:
        if self._job_queue is None:
            log.error("job queue not started, %s/%s is left to the sweeper", chat_id, message_id)
            return
        self._jobs[(chat_id, message_id)] = self._job_queue.run_once(
            self._run,
            when=max(0.0, delay),
            data=_Task(chat_id, message_id, attempt),
            name="delete-copy",
            job_kwargs=RUN_EVEN_IF_LATE,
        )

    async def _run(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        task = context.job.data if context.job else None
        if not isinstance(task, _Task):
            return
        chat_id, message_id, attempt = task.chat_id, task.message_id, task.attempt
        if self._jobs.get((chat_id, message_id)) is context.job:
            del self._jobs[(chat_id, message_id)]
        outcome, wait = await attempt_delete(context.bot, chat_id, message_id)
        delay = await self.settle(chat_id, message_id, outcome, wait, attempt - 1)
        if delay is None:
            return
        if attempt >= self._settings.delete_max_retries:
            log.info("handing %s/%s to the sweeper after %d attempts", chat_id, message_id, attempt)
            return
        self._enqueue(chat_id, message_id, delay, attempt + 1)

    async def _sweep(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        now = time.time()
        dropped = await self._pending.purge_exhausted(
            now - self._settings.pending_max_age, self._settings.pending_max_attempts
        )
        if dropped:
            log.warning("dropped %d pending deletion(s) that never completed", dropped)

        due = await self._pending.due_before(
            now - self._settings.sweep_grace, self._settings.sweep_batch
        )
        for row in due:
            outcome, wait = await attempt_delete(context.bot, row.chat_id, row.message_id)
            await self.settle(row.chat_id, row.message_id, outcome, wait, row.attempts)
            if outcome is Outcome.RETRY and wait is not None:
                log.info("sweep paused by a rate limit")
                return
            if self._settings.sweep_pause > 0:
                await asyncio.sleep(self._settings.sweep_pause)
