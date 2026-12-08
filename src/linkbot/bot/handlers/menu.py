import logging
import time

from telegram import Message, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from linkbot.bot import callbacks, keyboards, texts
from linkbot.bot.deps import get_deps
from linkbot.bot.panel import answer
from linkbot.bot.updates import query_from

log = logging.getLogger(__name__)

FORGET_CONFIRM_TTL = 600


async def on_home(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)
    await answer(query)
    await deps.sessions.clear_awaiting(user.id)
    await deps.panel.edit(query, user.id, texts.welcome(deps.settings.delete_after), keyboards.HOME)


async def on_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)
    settings = deps.settings
    await answer(query)
    await deps.panel.edit(
        query,
        user.id,
        texts.help_text(settings.delete_after),
        keyboards.BACK,
    )


async def on_developer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)
    await answer(query)
    await deps.panel.edit(
        query, user.id, texts.DEVELOPER, keyboards.developer(deps.settings.developer_url)
    )


async def on_create(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)
    await answer(query)
    await deps.sessions.clear_awaiting(user.id)
    protected = deps.settings.protect_content
    await deps.panel.edit(query, user.id, texts.CHOOSE_MODE, keyboards.choose_mode(protected))


async def on_create_lock(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)
    await answer(query)
    await deps.sessions.clear_awaiting(user.id)
    protected = callbacks.parse_create_lock(query.data)
    await deps.panel.edit(query, user.id, texts.CHOOSE_MODE, keyboards.choose_mode(protected))


async def on_create_mode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)
    await answer(query)

    draft = callbacks.parse_create(query.data)
    if draft is None:
        return
    await deps.sessions.start_awaiting(user.id, draft.mode, draft.protected)
    back = keyboards.back_to_mode(draft.protected)
    await deps.panel.edit(query, user.id, texts.awaiting(draft.mode), back)


async def on_forget(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)

    issued_at = callbacks.parse_forget(query.data)
    now = int(time.time())
    if issued_at is None or not 0 <= now - issued_at <= FORGET_CONFIRM_TTL:
        await answer(query, texts.FORGET_EXPIRED)
        await deps.panel.edit(query, user.id, texts.FORGET_CONFIRM, keyboards.confirm_forget(now))
        return

    await answer(query)
    await deps.links.forget_owner(user.id)
    await deps.panel.edit(query, user.id, texts.FORGET_DONE, keyboards.HOME, remember=False)
    await deps.sessions.delete(user.id)


async def on_stale_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, _ = query_from(update)
    await answer(query)


async def on_close(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, _ = query_from(update)
    await answer(query)
    message = query.message
    if not isinstance(message, Message):
        return
    try:
        await message.delete()
        return
    except TelegramError as exc:
        log.debug("could not delete message %s, clearing its buttons: %s", message.message_id, exc)
    try:
        await message.edit_reply_markup(None)
    except TelegramError as exc:
        log.debug("could not clear the buttons of %s: %s", message.message_id, exc)
