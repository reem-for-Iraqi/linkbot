import asyncio
import logging
from weakref import WeakValueDictionary

from telegram import Bot, CallbackQuery, InlineKeyboardMarkup, Message
from telegram.constants import ParseMode
from telegram.error import BadRequest, TelegramError

from linkbot.storage import SessionRepository

log = logging.getLogger(__name__)


async def discard(message: Message | None) -> None:
    if message is None:
        return
    try:
        await message.delete()
    except TelegramError as exc:
        log.debug("could not delete message %s: %s", message.message_id, exc)


async def answer(query: CallbackQuery | None, text: str | None = None) -> None:
    if query is None:
        return
    try:
        await query.answer(text)
    except TelegramError as exc:
        log.debug("callback answer failed: %s", exc)


class Panel:
    def __init__(self, sessions: SessionRepository) -> None:
        self._sessions = sessions
        self._locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()

    async def show(
        self,
        bot: Bot,
        user_id: int,
        chat_id: int,
        text: str,
        markup: InlineKeyboardMarkup | None = None,
        parse_mode: ParseMode | None = None,
    ) -> None:
        async with self._lock(user_id):
            try:
                sent = await bot.send_message(
                    chat_id=chat_id, text=text, reply_markup=markup, parse_mode=parse_mode
                )
            except TelegramError as exc:
                log.info("could not show the panel to %s: %s", user_id, exc)
                return
            await self._replace(bot, user_id, chat_id, sent.message_id)

    async def edit(
        self,
        query: CallbackQuery,
        user_id: int,
        text: str,
        markup: InlineKeyboardMarkup | None = None,
        parse_mode: ParseMode | None = None,
        remember: bool = True,
    ) -> None:
        message = query.message
        if message is None:
            return
        async with self._lock(user_id):
            try:
                await query.edit_message_text(text, reply_markup=markup, parse_mode=parse_mode)
            except BadRequest as exc:
                if "not modified" not in str(exc).lower():
                    log.info("could not edit the panel: %s", exc)
                    return
            except TelegramError as exc:
                log.info("could not edit the panel: %s", exc)
                return
            if remember:
                await self._replace(query.get_bot(), user_id, message.chat.id, message.message_id)

    async def _replace(self, bot: Bot, user_id: int, chat_id: int, message_id: int) -> None:
        previous = await self._sessions.get_panel(user_id)
        await self._sessions.set_panel(user_id, chat_id, message_id)
        if previous is None or previous == (chat_id, message_id):
            return
        try:
            await bot.delete_message(chat_id=previous[0], message_id=previous[1])
        except TelegramError as exc:
            log.debug("could not remove the previous panel: %s", exc)

    def _lock(self, user_id: int) -> asyncio.Lock:
        lock = self._locks.get(user_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[user_id] = lock
        return lock
