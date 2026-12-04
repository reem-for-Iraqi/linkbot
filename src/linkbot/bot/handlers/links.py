from telegram import CallbackQuery, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from linkbot.bot import callbacks, keyboards, texts, views
from linkbot.bot.callbacks import LinkRef
from linkbot.bot.deps import Deps, get_deps
from linkbot.bot.panel import answer
from linkbot.bot.updates import query_from
from linkbot.services import tokens
from linkbot.services.links import DisableResult


async def on_list_page(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    await answer(query)
    await _show_list(get_deps(context), query, user.id, callbacks.parse_list(query.data))


async def on_view(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)
    await answer(query)

    ref = callbacks.parse_ref(query.data)
    if ref is None:
        return

    view = await _detail(deps, context, user.id, ref)
    if view is None:
        await _show_list(deps, query, user.id, ref.offset)
        return
    await deps.panel.edit(query, user.id, *view, parse_mode=ParseMode.HTML)


async def on_preview(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)

    ref = callbacks.parse_ref(query.data)
    if ref is None or query.message is None:
        await answer(query)
        return

    link = await deps.links.resolve_owned(ref.token, user.id)
    if link is None:
        await answer(query, texts.LINK_GONE)
        return
    chat_id = query.message.chat.id
    shown = await deps.delivery.preview(context.bot, chat_id, link)
    await answer(query, None if shown else texts.PREVIEW_FAILED)

    view = await _detail(deps, context, user.id, ref)
    if view is not None:
        await deps.panel.show(context.bot, user.id, chat_id, *view, parse_mode=ParseMode.HTML)


async def on_disable(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)

    result = await deps.links.disable(callbacks.parse_disable(query.data), user.id)
    await answer(query, texts.DISABLE_TOAST[result])
    if result is not DisableResult.NOT_FOUND:
        await deps.panel.edit(query, user.id, texts.LINK_DISABLED, keyboards.BACK)


async def on_remove(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)

    parsed = callbacks.parse_remove(query.data)
    if parsed is None:
        await answer(query)
        return

    offset, token = parsed
    result = await deps.links.disable(token, user.id)
    await answer(query, texts.DISABLE_TOAST[result])
    await _show_list(deps, query, user.id, offset)


async def _show_list(deps: Deps, query: CallbackQuery, user_id: int, offset: int) -> None:
    page = await deps.links.page(user_id, offset)
    text, markup = views.links_page(page, deps.settings.timezone)
    await deps.panel.edit(query, user_id, text, markup)


async def _detail(
    deps: Deps,
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    ref: LinkRef,
) -> views.View | None:
    link = await deps.links.resolve_owned(ref.token, user_id)
    if link is None:
        return None
    url = tokens.link_url(context.bot.username, link.token)
    return views.link_detail(link, ref, url, deps.settings.timezone)
