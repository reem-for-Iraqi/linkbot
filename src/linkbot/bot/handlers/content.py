import logging

from telegram import Message, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from linkbot.bot import callbacks, keyboards, texts, views
from linkbot.bot.deps import Deps, get_deps
from linkbot.bot.panel import answer, discard
from linkbot.bot.updates import message_from, query_from
from linkbot.models import ContentTooLong, CreateState, Draft, UnsupportedContent
from linkbot.services import content as content_service
from linkbot.services import tokens
from linkbot.services.links import NAME_LIMIT, clean_name

log = logging.getLogger(__name__)


async def on_content(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, user = message_from(update)
    deps = get_deps(context)
    group = message.media_group_id
    album = f"{user.id}:{group}" if group else None

    turn = await deps.sessions.begin_create(user.id, group, message.date.timestamp())
    state = turn.state
    if state is CreateState.DUPLICATE:
        if album and not deps.albums.join(album, message) and await deps.albums.linked(album):
            await discard(message)
        return
    if state is CreateState.IGNORED:
        return
    if state is CreateState.EXTRA:
        if turn.naming:
            await _ask_name(
                deps, context, user.id, message.chat_id, turn.naming, texts.EXTRA_IGNORED
            )
        return
    if turn.naming:
        await _name(deps, context, message, user.id, turn.naming)
        return
    if state is not CreateState.READY:
        hint = texts.WAIT_EXPIRED if state is CreateState.EXPIRED else texts.CREATE_FIRST
        await deps.panel.show(context.bot, user.id, message.chat_id, hint, keyboards.HOME)
        return

    linked = False
    try:
        messages = await deps.albums.collect(album, message) if album else [message]
        linked = await _create(deps, context, messages, user.id, turn.draft)
    finally:
        if album:
            deps.albums.settle(album, linked)


async def _create(
    deps: Deps,
    context: ContextTypes.DEFAULT_TYPE,
    messages: list[Message],
    user_id: int,
    draft: Draft,
) -> bool:
    chat_id = messages[0].chat_id
    group = messages[0].media_group_id
    try:
        content = content_service.extract_album(messages)
    except ContentTooLong as exc:
        await _ask_again(deps, context, user_id, chat_id, draft, group, texts.too_long(exc))
        return False
    except UnsupportedContent:
        await _ask_again(deps, context, user_id, chat_id, draft, group, texts.UNSUPPORTED)
        return False

    problem = await deps.links.quota_problem(user_id)
    if problem:
        await deps.sessions.clear_awaiting(user_id)
        await deps.panel.show(context.bot, user_id, chat_id, texts.QUOTA[problem], keyboards.HOME)
        return False

    try:
        token = await deps.links.create(user_id, content, draft.mode, draft.protected)
    except Exception:
        log.exception("could not create a link for %s", user_id)
        await _ask_again(deps, context, user_id, chat_id, draft, group, texts.FAILED)
        return False

    for message in messages:
        await discard(message)
    extra = await deps.sessions.start_naming(user_id, token)
    notes = [texts.saved(content)]
    if extra:
        notes.append(texts.EXTRA_IGNORED)
    await _ask_name(deps, context, user_id, chat_id, token, *notes)
    return True


async def _ask_name(
    deps: Deps,
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    chat_id: int,
    token: str,
    *notes: str,
) -> None:
    text = "\n\n".join([*notes, texts.ASK_NAME])
    await deps.panel.show(context.bot, user_id, chat_id, text, keyboards.finish(token))


async def on_finish(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query, user = query_from(update)
    deps = get_deps(context)

    view = await _created(deps, context, user.id, callbacks.parse_token(query.data))
    if view is None:
        await answer(query, texts.LINK_GONE)
        await deps.panel.edit(query, user.id, texts.LINK_DISABLED, keyboards.HOME)
        return
    await answer(query)
    await deps.panel.edit(query, user.id, *view, parse_mode=ParseMode.HTML)


async def _name(
    deps: Deps,
    context: ContextTypes.DEFAULT_TYPE,
    message: Message,
    user_id: int,
    token: str,
) -> None:
    name = clean_name(message.text or "")
    if not name or len(name) > NAME_LIMIT:
        problem = texts.name_too_long(NAME_LIMIT) if name else texts.NAME_NOT_TEXT
        await _ask_name(deps, context, user_id, message.chat_id, token, problem)
        return

    await deps.links.set_name(token, user_id, name)
    await discard(message)
    view = await _created(deps, context, user_id, token)
    if view is None:
        view = texts.LINK_DISABLED, keyboards.HOME
    await deps.panel.show(context.bot, user_id, message.chat_id, *view, parse_mode=ParseMode.HTML)


async def _created(
    deps: Deps, context: ContextTypes.DEFAULT_TYPE, user_id: int, token: str
) -> views.View | None:
    await deps.sessions.end_naming(user_id)
    link = await deps.links.resolve_owned(token, user_id)
    if link is None:
        return None
    return views.created_link(link, tokens.link_url(context.bot.username, link.token))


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
