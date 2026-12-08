import logging

from telegram import Message, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from linkbot.bot import keyboards, texts
from linkbot.bot.deps import Deps, get_deps
from linkbot.bot.panel import discard
from linkbot.bot.updates import message_from
from linkbot.models import ContentTooLong, CreateState, Draft, UnsupportedContent
from linkbot.services import content as content_service
from linkbot.services import tokens

log = logging.getLogger(__name__)


async def on_content(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, user = message_from(update)
    deps = get_deps(context)
    group = message.media_group_id
    album = f"{user.id}:{group}" if group else None

    state, draft = await deps.sessions.begin_create(user.id, group)
    if state is CreateState.DUPLICATE:
        if album and await deps.albums.linked(album):
            await discard(message)
        return
    if state is CreateState.IGNORED:
        return
    if state is CreateState.IDLE:
        await deps.panel.show(
            context.bot,
            user.id,
            message.chat_id,
            texts.welcome(deps.settings.delete_after),
            keyboards.HOME,
        )
        return

    linked = False
    try:
        linked = await _create(deps, context, message, user.id, draft)
    finally:
        if album:
            deps.albums.settle(album, linked)


async def _create(
    deps: Deps,
    context: ContextTypes.DEFAULT_TYPE,
    message: Message,
    user_id: int,
    draft: Draft,
) -> bool:
    chat_id = message.chat_id
    group = message.media_group_id
    try:
        content = content_service.extract(message)
    except ContentTooLong as exc:
        await _ask_again(deps, context, user_id, chat_id, draft, group, texts.too_long(exc))
        return False
    except UnsupportedContent:
        await _ask_again(deps, context, user_id, chat_id, draft, group, texts.UNSUPPORTED)
        return False

    problem = await deps.links.quota_problem(user_id)
    if problem:
        await deps.panel.show(context.bot, user_id, chat_id, texts.QUOTA[problem], keyboards.HOME)
        return False

    try:
        token = await deps.links.create(user_id, content, draft.mode, draft.protected)
    except Exception:
        log.exception("could not create a link for %s", user_id)
        await _ask_again(deps, context, user_id, chat_id, draft, group, texts.FAILED)
        return False

    await discard(message)
    url = tokens.link_url(context.bot.username, token)
    await deps.panel.show(
        context.bot,
        user_id,
        chat_id,
        texts.link_created(url, draft, from_album=bool(group)),
        keyboards.created_link(url, token),
        parse_mode=ParseMode.HTML,
    )
    return True


async def _ask_again(
    deps: Deps,
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    chat_id: int,
    draft: Draft,
    group: str | None,
    reason: str,
) -> None:
    await deps.sessions.start_awaiting(user_id, draft.mode, draft.protected, rejected_group=group)
    await deps.panel.show(
        context.bot,
        user_id,
        chat_id,
        f"{reason}\n\n{texts.SEND_AGAIN}",
        keyboards.back_to_mode(draft.protected),
    )
