import logging
from dataclasses import dataclass

from telegram import Bot, InlineKeyboardMarkup, User
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import ContextTypes, JobQueue

from linkbot.bot import keyboards, texts, views
from linkbot.config import Settings
from linkbot.models import Link
from linkbot.services.deletion import RUN_EVEN_IF_LATE
from linkbot.services.throttle import Throttle

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Opening:
    link: Link
    viewer: User
    delivered: bool


class Notices:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._budget = Throttle(settings.notice_limit, settings.notice_window)
        self._held: dict[int, int] = {}
        self._job_queue: JobQueue[ContextTypes.DEFAULT_TYPE] | None = None

    def start(self, job_queue: JobQueue[ContextTypes.DEFAULT_TYPE]) -> None:
        self._job_queue = job_queue

    def opened(self, link: Link, viewer: User, delivered: bool) -> None:
        if viewer.id == link.owner_id or link.muted:
            return
        if self._job_queue is None:
            raise RuntimeError("open notices were used before the bot started")

        owner = link.owner_id
        if self._budget.allow(owner):
            self._job_queue.run_once(
                self._announce,
                when=0,
                data=Opening(link, viewer, delivered),
                name="open-notice",
                job_kwargs=RUN_EVEN_IF_LATE,
            )
            return

        held = self._held.get(owner, 0)
        self._held[owner] = held + 1
        if not held:
            self._job_queue.run_once(
                self._summarise,
                when=self._settings.notice_window,
                data=owner,
                name="open-summary",
                job_kwargs=RUN_EVEN_IF_LATE,
            )

    def prune(self) -> int:
        return self._budget.prune()

    async def _announce(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        opening = context.job.data if context.job else None
        if not isinstance(opening, Opening):
            return
        link, viewer = opening.link, opening.viewer
        text = texts.link_opened(
            viewer.full_name,
            link.content.kind,
            views.format_time(link.created_at, self._settings.timezone),
            link.token,
            link.single_use,
            opening.delivered,
        )
        mute = None if link.single_use else link.token
        attempts = [(text, keyboards.open_notice(f"tg://user?id={viewer.id}", mute))]
        if viewer.username:
            attempts.append((text, keyboards.open_notice(f"https://t.me/{viewer.username}", mute)))
        attempts.append((f"{text}\n\n{texts.NO_CHAT_LINK}", keyboards.open_notice(None, mute)))

        for message, markup in attempts:
            if not await _send(context.bot, link.owner_id, message, markup):
                return
        log.warning("every open notice for %s was refused, none was sent", link.owner_id)

    async def _summarise(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        owner = context.job.data if context.job else None
        if not isinstance(owner, int):
            return
        count = self._held.pop(owner, 0)
        if count:
            text = texts.opens_held(count)
            await _send(context.bot, owner, text, keyboards.CLOSE)


async def _send(bot: Bot, owner_id: int, text: str, markup: InlineKeyboardMarkup) -> bool:
    try:
        await bot.send_message(chat_id=owner_id, text=text, reply_markup=markup)
    except BadRequest as exc:
        if "privacy" in str(exc).lower():
            return True
        log.warning("could not send an open notice to %s: %s", owner_id, exc)
    except Forbidden:
        log.info("owner %s blocked the bot, their open notice was dropped", owner_id)
    except TelegramError as exc:
        log.warning("could not send an open notice to %s: %s", owner_id, exc)
    return False
