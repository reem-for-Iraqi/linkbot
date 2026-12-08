import asyncio
import logging
from collections.abc import Sequence
from datetime import timedelta
from typing import Any, assert_never

from telegram import (
    Bot,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
    MessageEntity,
)
from telegram.error import BadRequest, RetryAfter

from linkbot.config import Settings
from linkbot.models import (
    CAPTIONABLE,
    SPOILERABLE,
    Content,
    ContentTooLong,
    ContentType,
    UnsupportedContent,
)
from linkbot.services.retry import retry_after_seconds

log = logging.getLogger(__name__)

MAX_CAPTION_LENGTH = 1024


def extract(message: Message) -> Content:
    content = _extract(message)
    buttons = _link_buttons(message.reply_markup)
    if buttons:
        content.meta["buttons"] = buttons
    return content


def _extract(message: Message) -> Content:
    if message.animation:
        animation = message.animation
        return _media(
            ContentType.ANIMATION,
            animation.file_id,
            message,
            duration=_seconds(animation.duration),
            width=animation.width,
            height=animation.height,
        )
    if message.photo:
        largest = max(message.photo, key=lambda p: (p.width * p.height, p.file_size or 0))
        return _media(ContentType.PHOTO, largest.file_id, message)
    if message.video:
        v = message.video
        cover = max(v.cover, key=lambda p: p.width * p.height) if v.cover else None
        return _media(
            ContentType.VIDEO,
            v.file_id,
            message,
            duration=_seconds(v.duration),
            width=v.width,
            height=v.height,
            cover=cover.file_id if cover else None,
            start_timestamp=_seconds(v.start_timestamp),
        )
    if message.audio:
        audio = message.audio
        return _media(
            ContentType.AUDIO,
            audio.file_id,
            message,
            duration=_seconds(audio.duration),
            performer=audio.performer,
            title=audio.title,
        )
    if message.voice:
        return _media(
            ContentType.VOICE,
            message.voice.file_id,
            message,
            duration=_seconds(message.voice.duration),
        )
    if message.document:
        return _media(ContentType.DOCUMENT, message.document.file_id, message)
    if message.video_note:
        n = message.video_note
        return _media(
            ContentType.VIDEO_NOTE,
            n.file_id,
            message,
            duration=_seconds(n.duration),
            length=n.length,
        )
    if message.sticker:
        return _media(ContentType.STICKER, message.sticker.file_id, message)
    if message.text:
        preview = message.link_preview_options
        return Content(
            kind=ContentType.TEXT,
            text=message.text,
            entities=_dump_entities(message.entities),
            meta={"preview": preview.to_dict()} if preview else {},
        )
    raise UnsupportedContent


def _media(kind: ContentType, file_id: str, message: Message, **meta: Any) -> Content:
    caption = message.caption if kind in CAPTIONABLE else None
    if caption and (length := _telegram_length(caption)) > MAX_CAPTION_LENGTH:
        raise ContentTooLong("caption", MAX_CAPTION_LENGTH, length)
    if kind in SPOILERABLE and message.has_media_spoiler:
        meta["has_spoiler"] = True
    if kind in SPOILERABLE and caption and message.show_caption_above_media:
        meta["caption_above"] = True
    return Content(
        kind=kind,
        file_id=file_id,
        text=caption,
        entities=_dump_entities(message.caption_entities) if caption else None,
        meta={k: v for k, v in meta.items() if v is not None},
    )


def _seconds(value: int | timedelta | None) -> int | None:
    if isinstance(value, timedelta):
        return int(value.total_seconds())
    return value


def _telegram_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _link_buttons(markup: InlineKeyboardMarkup | None) -> list[list[dict[str, str]]]:
    if markup is None:
        return []
    rows = (
        [{"text": b.text, "url": b.url} for b in row if b.url] for row in markup.inline_keyboard
    )
    return [row for row in rows if row]


def _dump_entities(entities: Sequence[MessageEntity]) -> list[dict[str, Any]] | None:
    return [e.to_dict() for e in entities] or None


def _without_custom_emoji(entities: list[MessageEntity]) -> list[MessageEntity] | None:
    return [e for e in entities if e.type != MessageEntity.CUSTOM_EMOJI] or None


def _load_entities(raw: list[dict[str, Any]] | None, bot: Bot) -> list[MessageEntity] | None:
    if not raw:
        return None
    try:
        entities = [MessageEntity.de_json(item, bot) for item in raw]
    except (KeyError, TypeError, ValueError):
        log.warning("stored entities could not be parsed, sending unformatted")
        return None
    return [e for e in entities if e is not None] or None


class ContentSender:
    def __init__(self, settings: Settings) -> None:
        self._max_retries = settings.send_max_retries
        self._retry_cap = settings.send_retry_cap

    async def send(
        self, bot: Bot, chat_id: int, content: Content, protected: bool = False
    ) -> Message:
        entities = _load_entities(content.entities, bot)
        retries = 0
        while True:
            try:
                return await self._dispatch(bot, chat_id, content, entities, protected)
            except RetryAfter as exc:
                wait = retry_after_seconds(exc)
                retries += 1
                if retries > self._max_retries or wait > self._retry_cap:
                    raise
                log.info("delivery to %s rate limited, retrying in %.1fs", chat_id, wait)
                await asyncio.sleep(wait)
            except BadRequest as exc:
                if not entities or "entit" not in str(exc).lower():
                    raise
                plain = _without_custom_emoji(entities)
                if plain != entities and plain is not None:
                    log.warning("telegram rejected custom emoji, resending without them")
                    entities = plain
                else:
                    log.warning("telegram rejected stored entities, resending unformatted")
                    entities = None

    async def _dispatch(
        self,
        bot: Bot,
        chat_id: int,
        content: Content,
        entities: list[MessageEntity] | None,
        protected: bool,
    ) -> Message:
        meta = content.meta
        base: dict[str, Any] = {"chat_id": chat_id, "protect_content": protected}
        if meta.get("buttons"):
            base["reply_markup"] = InlineKeyboardMarkup(
                [[InlineKeyboardButton(**button) for button in row] for row in meta["buttons"]]
            )
        kind = content.kind

        if kind is ContentType.TEXT:
            if not content.text:
                raise UnsupportedContent(kind)
            preview = meta.get("preview")
            return await bot.send_message(
                text=content.text,
                entities=entities,
                link_preview_options=LinkPreviewOptions(**preview) if preview else None,
                **base,
            )

        if not content.file_id:
            raise UnsupportedContent(kind)

        file_id = content.file_id
        captioned: dict[str, Any] = {
            **base,
            "caption": content.text,
            "caption_entities": entities,
        }
        visual: dict[str, Any] = {}
        if meta.get("has_spoiler"):
            visual["has_spoiler"] = True
        if meta.get("caption_above"):
            visual["show_caption_above_media"] = True

        match kind:
            case ContentType.PHOTO:
                return await bot.send_photo(photo=file_id, **captioned, **visual)
            case ContentType.VIDEO:
                return await bot.send_video(
                    video=file_id,
                    **captioned,
                    **visual,
                    duration=meta.get("duration"),
                    width=meta.get("width"),
                    height=meta.get("height"),
                    cover=meta.get("cover"),
                    start_timestamp=meta.get("start_timestamp"),
                )
            case ContentType.ANIMATION:
                return await bot.send_animation(
                    animation=file_id,
                    **captioned,
                    **visual,
                    duration=meta.get("duration"),
                    width=meta.get("width"),
                    height=meta.get("height"),
                )
            case ContentType.AUDIO:
                return await bot.send_audio(
                    audio=file_id,
                    **captioned,
                    duration=meta.get("duration"),
                    performer=meta.get("performer"),
                    title=meta.get("title"),
                )
            case ContentType.VOICE:
                return await bot.send_voice(
                    voice=file_id, **captioned, duration=meta.get("duration")
                )
            case ContentType.DOCUMENT:
                return await bot.send_document(document=file_id, **captioned)
            case ContentType.VIDEO_NOTE:
                return await bot.send_video_note(
                    video_note=file_id,
                    **base,
                    duration=meta.get("duration"),
                    length=meta.get("length"),
                )
            case ContentType.STICKER:
                return await bot.send_sticker(sticker=file_id, **base)
            case _:
                assert_never(kind)
