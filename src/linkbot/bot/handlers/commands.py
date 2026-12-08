import time

from telegram import Update
from telegram.ext import ContextTypes

from linkbot.bot import keyboards, texts, views
from linkbot.bot.deps import get_deps
from linkbot.bot.panel import discard
from linkbot.bot.updates import message_from
from linkbot.models import Link
from linkbot.services import tokens
from linkbot.services.delivery import Delivery

DELIVERY_REPLIES = {
    Delivery.UNAVAILABLE: texts.NOT_AVAILABLE,
    Delivery.THROTTLED: texts.SLOW_DOWN,
    Delivery.USED: texts.ALREADY_USED,
    Delivery.TRY_AGAIN: texts.TRY_AGAIN,
    Delivery.ONCE_FAILED: texts.ONCE_FAILED,
    Delivery.NO_VOICE: texts.NO_VOICE,
}
STALE_START = 120


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, user = message_from(update)
    deps = get_deps(context)

    await deps.sessions.clear_awaiting(user.id)
    waited = time.time() - message.date.timestamp()
    if context.args and waited > STALE_START + deps.settings.clock_skew_grace:
        await discard(message)
        await deps.panel.show(
            context.bot, user.id, message.chat_id, texts.STALE_OPEN, keyboards.HOME
        )
        return
    if context.args:

        def announce(link: Link, delivered: bool) -> None:
            deps.notices.opened(link, user, delivered)

        result = await deps.delivery.open_link(
            context.bot,
            message.chat_id,
            user.id,
            context.args[0],
            on_opened=announce if deps.settings.notify_opens else None,
        )
        await discard(message)
        reply = DELIVERY_REPLIES.get(result)
        if reply:
            await deps.panel.show(context.bot, user.id, message.chat_id, reply, keyboards.HOME)
        return

    await discard(message)
    await deps.panel.show(
        context.bot,
        user.id,
        message.chat_id,
        texts.welcome(deps.settings.delete_after),
        keyboards.HOME,
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, user = message_from(update)
    deps = get_deps(context)
    await deps.sessions.clear_awaiting(user.id)
    settings = deps.settings
    await discard(message)
    await deps.panel.show(
        context.bot,
        user.id,
        message.chat_id,
        texts.help_text(settings.delete_after),
        keyboards.BACK,
    )


async def links_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, user = message_from(update)
    deps = get_deps(context)
    await deps.sessions.clear_awaiting(user.id)
    await discard(message)
    page = await deps.links.page(user.id, 0)
    text, markup = views.links_page(page, deps.settings.timezone)
    await deps.panel.show(context.bot, user.id, message.chat_id, text, markup)


async def disable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, user = message_from(update)
    deps = get_deps(context)
    await deps.sessions.clear_awaiting(user.id)
    await discard(message)

    if not context.args:
        await deps.panel.show(
            context.bot, user.id, message.chat_id, texts.DISABLE_USAGE, keyboards.HOME
        )
        return

    token = tokens.from_user_input(context.args[0])
    result = await deps.links.disable(token, user.id)
    await deps.panel.show(
        context.bot, user.id, message.chat_id, texts.DISABLE_REPLY[result], keyboards.HOME
    )


async def forget_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, user = message_from(update)
    deps = get_deps(context)
    await deps.sessions.clear_awaiting(user.id)
    await discard(message)
    await deps.panel.show(
        context.bot,
        user.id,
        message.chat_id,
        texts.FORGET_CONFIRM,
        keyboards.confirm_forget(int(time.time())),
    )


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, user = message_from(update)
    deps = get_deps(context)
    await deps.sessions.clear_awaiting(user.id)
    await discard(message)
    await deps.panel.show(
        context.bot, user.id, message.chat_id, texts.UNKNOWN_COMMAND, keyboards.HOME
    )
