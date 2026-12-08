import logging
from contextlib import suppress

from telegram import Update
from telegram.error import TelegramError
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from linkbot.bot import callbacks, keyboards, texts
from linkbot.bot.deps import BotApplication, get_deps
from linkbot.bot.handlers import commands, content, links, menu

log = logging.getLogger(__name__)


def register(app: BotApplication) -> None:
    private = filters.ChatType.PRIVATE
    messages = private & filters.UpdateType.MESSAGE

    app.add_handlers(
        [
            CommandHandler("start", commands.start, filters=private),
            CommandHandler("help", commands.help_command, filters=private),
            CommandHandler("links", commands.links_command, filters=private),
            CommandHandler("disable", commands.disable_command, filters=private),
            CommandHandler("forget", commands.forget_command, filters=private),
            CallbackQueryHandler(menu.on_home, pattern=f"^{callbacks.HOME}$"),
            CallbackQueryHandler(menu.on_help, pattern=f"^{callbacks.HELP}$"),
            CallbackQueryHandler(menu.on_developer, pattern=f"^{callbacks.DEVELOPER}$"),
            CallbackQueryHandler(menu.on_create, pattern=f"^{callbacks.CREATE}$"),
            CallbackQueryHandler(menu.on_forget, pattern=callbacks.FORGET_PATTERN),
            CallbackQueryHandler(menu.on_close, pattern=f"^{callbacks.CLOSE}$"),
            CallbackQueryHandler(menu.on_create_mode, pattern=callbacks.CREATE_MODE_PATTERN),
            CallbackQueryHandler(menu.on_create_lock, pattern=callbacks.CREATE_LOCK_PATTERN),
            CallbackQueryHandler(links.on_list_page, pattern=callbacks.LIST_PATTERN),
            CallbackQueryHandler(links.on_view, pattern=callbacks.VIEW_PATTERN),
            CallbackQueryHandler(links.on_preview, pattern=callbacks.PREVIEW_PATTERN),
            CallbackQueryHandler(links.on_remove, pattern=callbacks.REMOVE_PATTERN),
            CallbackQueryHandler(links.on_disable, pattern=callbacks.DISABLE_PATTERN),
            CallbackQueryHandler(links.on_confirm_disable, pattern=callbacks.CONFIRM_PATTERN),
            CallbackQueryHandler(links.on_mute, pattern=callbacks.MUTE_PATTERN),
            CallbackQueryHandler(content.on_finish, pattern=callbacks.FINISH_PATTERN),
            CallbackQueryHandler(links.on_toggle_notices, pattern=callbacks.NOTICES_PATTERN),
            CallbackQueryHandler(links.on_toggle_protect, pattern=callbacks.PROTECT_PATTERN),
            CallbackQueryHandler(menu.on_stale_button),
            MessageHandler(messages & filters.COMMAND, commands.unknown_command),
            MessageHandler(messages & ~filters.COMMAND, content.on_content),
        ]
    )
    app.add_error_handler(on_error)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("unhandled error while processing an update", exc_info=context.error)
    if not isinstance(update, Update):
        return
    if update.callback_query:
        with suppress(TelegramError):
            await update.callback_query.answer(texts.ERROR_SHORT)

    chat, user = update.effective_chat, update.effective_user
    if chat is None or user is None:
        return
    try:
        await get_deps(context).panel.show(
            context.bot, user.id, chat.id, texts.ERROR, keyboards.HOME
        )
    except Exception:
        log.warning("could not show the error panel, sending a plain message", exc_info=True)
        with suppress(TelegramError):
            await context.bot.send_message(chat.id, texts.ERROR)
