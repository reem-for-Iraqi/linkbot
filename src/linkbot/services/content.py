import asyncio
import logging
from collections.abc import Sequence
from datetime import timedelta
from enum import IntEnum
from typing import Any, assert_never

from telegram import (
    Bot,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaAudio,
    InputMediaDocument,
    InputMediaLivePhoto,
    InputMediaPhoto,
    InputMediaVideo,
    LinkPreviewOptions,
    Message,
    MessageEntity,
    PhotoSize,
)
from telegram.error import BadRequest, RetryAfter

from linkbot.config import Settings
from linkbot.models import (
    ALBUM_KINDS,
    ALBUM_LIMIT,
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

AlbumMedia = (
    InputMediaAudio | InputMediaDocument | InputMediaPhoto | InputMediaVideo | InputMediaLivePhoto
)


class _Strip(IntEnum):
    NOTHING = 0
    CUSTOM_EMOJI = 1
    ALL = 2


def extract_album(messages: Sequence[Message]) -> Content:
    contents = []
    for number, message in enumerate(messages, 1):
        try:
            contents.append(extract(message))
        except ContentTooLong as exc:
            raise ContentTooLong(exc.field, exc.limit, exc.actual, number) from exc
    if len(contents) == 1:
        return contents[0]
    if len(contents) > ALBUM_LIMIT or any(c.kind not in ALBUM_KINDS for c in contents):
        raise UnsupportedContent(ContentType.ALBUM)
    return Content(kind=ContentType.ALBUM, meta={"items": [_dump_item(c) for c in contents]})


def album_items(content: Content) -> list[Content]:
    raw = content.meta.get("items")
    if not isinstance(raw, list) or not raw:
        raise UnsupportedContent(ContentType.ALBUM)
    try:
        return [
            Content(
                kind=ContentType(item["kind"]),
                file_id=item["file_id"],
                text=item.get("text"),
                entities=item.get("entities"),
                meta=item.get("meta", {}),
            )
            for item in raw
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise UnsupportedContent(ContentType.ALBUM) from exc


def _dump_item(content: Content) -> dict[str, Any]:
    item = {
        "kind": str(content.kind),
        "file_id": content.file_id,
        "text": content.text,
        "entities": content.entities,
        "meta": {k: v for k, v in content.meta.items() if k != "buttons"},
    }
    return {k: v for k, v in item.items() if v}


def extract(message: Message) -> Content:
    content = _extract(message)
    buttons = _link_buttons(message.reply_markup)
    if buttons:
        content.meta["buttons"] = buttons
    return content


def _extract(message: Message) -> Content:
    if message.live_photo:
        live = message.live_photo
        still = _largest(live.photo or message.photo)
        if still is None:
            raise UnsupportedContent(ContentType.LIVE_PHOTO)
        return _media(ContentType.LIVE_PHOTO, live.file_id, message, photo=still.file_id)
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
    if photo := _largest(message.photo):
        return _media(ContentType.PHOTO, photo.file_id, message)
    if message.video:
        v = message.video
        cover = _largest(v.cover)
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


def _largest(sizes: Sequence[PhotoSize] | None) -> PhotoSize | None:
    if not sizes:
        return None
    return max(sizes, key=lambda p: (p.width * p.height, p.file_size or 0))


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


def _load_entities(
    raw: list[dict[str, Any]] | None, bot: Bot, strip: _Strip
) -> list[MessageEntity] | None:
    if not raw or strip is _Strip.ALL:
        return None
    try:
        entities = [MessageEntity.de_json(item, bot) for item in raw]
    except (KeyError, TypeError, ValueError):
        log.warning("stored entities could not be parsed, sending unformatted")
        return None
    kept = [e for e in entities if e is not None]
    if strip is _Strip.CUSTOM_EMOJI:
        kept = [e for e in kept if e.type != MessageEntity.CUSTOM_EMOJI]
    return kept or None


def _next_strip(pieces: Sequence[Content], strip: _Strip) -> _Strip | None:
    raw = [entity for piece in pieces for entity in piece.entities or []]
    if strip is _Strip.NOTHING and any(e.get("type") == "custom_emoji" for e in raw):
        return _Strip.CUSTOM_EMOJI
    if strip is not _Strip.ALL and raw:
        return _Strip.ALL
    return None


class ContentSender:
    def __init__(self, settings: Settings) -> None:
        self._max_retries = settings.send_max_retries
        self._retry_cap = settings.send_retry_cap

    async def send(
        self, bot: Bot, chat_id: int, content: Content, protected: bool = False
    ) -> list[Message]:
        pieces = album_items(content) if content.kind is ContentType.ALBUM else [content]
        strip = _Strip.NOTHING
        buttons = bool(content.meta.get("buttons"))
        retries = 0
        while True:
            try:
                if content.kind is ContentType.ALBUM:
                    return await self._album(bot, chat_id, pieces, protected, strip)
                single = await self._single(bot, chat_id, content, protected, strip, buttons)
                return [single]
            except RetryAfter as exc:
                wait = retry_after_seconds(exc)
                retries += 1
                if retries > self._max_retries or wait > self._retry_cap:
                    raise
                log.info("delivery to %s rate limited, retrying in %.1fs", chat_id, wait)
                await asyncio.sleep(wait)
            except BadRequest as exc:
                reason = str(exc).lower()
                if buttons and "button" in reason:
                    log.warning("telegram rejected the link buttons, resending without them")
                    buttons = False
                    continue
                weaker = _next_strip(pieces, strip) if "entit" in reason else None
                if weaker is None:
                    raise
                log.warning("telegram rejected stored entities, resending with less formatting")
                strip = weaker

    async def _album(
        self,
        bot: Bot,
        chat_id: int,
        items: Sequence[Content],
        protected: bool,
        strip: _Strip,
    ) -> list[Message]:
        media = [_album_media(item, _load_entities(item.entities, bot, strip)) for item in items]
        sent = await bot.send_media_group(chat_id=chat_id, media=media, protect_content=protected)
        return list(sent)

    async def _single(
        self,
        bot: Bot,
        chat_id: int,
        content: Content,
        protected: bool,
        strip: _Strip,
        buttons: bool,
    ) -> Message:
        entities = _load_entities(content.entities, bot, strip)
        meta = content.meta
        base: dict[str, Any] = {"chat_id": chat_id, "protect_content": protected}
        if buttons:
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
                link_preview_options=LinkPreviewOptions.de_json(preview, bot) if preview else None,
                **base,
            )
        if kind is ContentType.ALBUM or not content.file_id:
            raise UnsupportedContent(kind)

        file_id = content.file_id
        captioned: dict[str, Any] = {
            **base,
            "caption": content.text,
            "caption_entities": entities,
        }
        visual = _visual(meta)

        match kind:
            case ContentType.PHOTO:
                return await bot.send_photo(photo=file_id, **captioned, **visual)
            case ContentType.LIVE_PHOTO:
                return await bot.send_live_photo(
                    live_photo=file_id, photo=meta["photo"], **captioned, **visual
                )
            case ContentType.VIDEO:
                return await bot.send_video(
                    video=file_id, **captioned, **visual, **_video_details(meta)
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
                return await bot.send_audio(audio=file_id, **captioned, **_audio_details(meta))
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


def _album_media(item: Content, entities: list[MessageEntity] | None) -> AlbumMedia:
    meta = item.meta
    shared: dict[str, Any] = {
        "media": item.file_id,
        "caption": item.text,
        "caption_entities": entities,
    }
    match item.kind:
        case ContentType.PHOTO:
            return InputMediaPhoto(**shared, **_visual(meta))
        case ContentType.LIVE_PHOTO:
            return InputMediaLivePhoto(**shared, **_visual(meta), photo=meta["photo"])
        case ContentType.VIDEO:
            return InputMediaVideo(**shared, **_visual(meta), **_video_details(meta))
        case ContentType.DOCUMENT:
            return InputMediaDocument(**shared)
        case ContentType.AUDIO:
            return InputMediaAudio(**shared, **_audio_details(meta))
        case _:
            raise UnsupportedContent(item.kind)


def _visual(meta: dict[str, Any]) -> dict[str, Any]:
    visual: dict[str, Any] = {}
    if meta.get("has_spoiler"):
        visual["has_spoiler"] = True
    if meta.get("caption_above"):
        visual["show_caption_above_media"] = True
    return visual


def _video_details(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "duration": meta.get("duration"),
        "width": meta.get("width"),
        "height": meta.get("height"),
        "cover": meta.get("cover"),
        "start_timestamp": meta.get("start_timestamp"),
    }


def _audio_details(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "duration": meta.get("duration"),
        "performer": meta.get("performer"),
        "title": meta.get("title"),
    }
