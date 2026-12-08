from dataclasses import replace
from datetime import UTC, datetime

import pytest
from telegram import (
    Animation,
    Audio,
    Chat,
    Document,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaLivePhoto,
    InputMediaPhoto,
    LinkPreviewOptions,
    LivePhoto,
    Message,
    MessageEntity,
    PhotoSize,
    Video,
)
from telegram.error import BadRequest, RetryAfter

from linkbot.models import Content, ContentTooLong, ContentType, UnsupportedContent
from linkbot.services.content import ContentSender, album_items, extract, extract_album
from tests.fakes import assert_real_call

CHAT = Chat(1, Chat.PRIVATE)


def message(**kwargs) -> Message:
    return Message(message_id=1, date=datetime.now(UTC), chat=CHAT, **kwargs)


def test_plain_text():
    content = extract(message(text="hello"))
    assert content.kind == ContentType.TEXT
    assert content.text == "hello"
    assert content.entities is None


def test_custom_emoji_entities_are_kept():
    entities = (
        MessageEntity(MessageEntity.BOLD, 0, 2),
        MessageEntity(MessageEntity.CUSTOM_EMOJI, 3, 2, custom_emoji_id="1"),
    )
    content = extract(message(text="hi 🙂", entities=entities))
    assert [e["type"] for e in content.entities] == ["bold", "custom_emoji"]


def test_link_previews_and_link_buttons_are_kept():
    preview = LinkPreviewOptions(url="https://example.com", prefer_large_media=True)
    markup = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("site", url="https://example.com")],
            [InlineKeyboardButton("vote", callback_data="v1")],
            [
                InlineKeyboardButton("a", url="https://a.example"),
                InlineKeyboardButton("b", callback_data="b"),
            ],
        ]
    )
    content = extract(
        message(text="read https://example.com", link_preview_options=preview, reply_markup=markup)
    )
    assert content.meta["preview"] == {"url": "https://example.com", "prefer_large_media": True}
    assert content.meta["buttons"] == [
        [{"text": "site", "url": "https://example.com"}],
        [{"text": "a", "url": "https://a.example"}],
    ]
    assert "buttons" not in extract(message(text="plain")).meta


def test_video_cover_and_start_are_kept():
    covers = (PhotoSize("small", "s", 90, 90), PhotoSize("big", "b", 1280, 720))
    video = Video("vid", "uv", 1280, 720, 30, cover=covers, start_timestamp=12)
    content = extract(message(video=video))
    assert content.meta["cover"] == "big"
    assert content.meta["start_timestamp"] == 12


def test_largest_photo_wins():
    photos = (PhotoSize("small", "s", 90, 90), PhotoSize("large", "l", 1280, 720))
    content = extract(message(photo=photos, caption="look"))
    assert content.kind == ContentType.PHOTO
    assert content.file_id == "large"
    assert content.text == "look"


def test_animation_beats_document():
    animation = Animation("anim", "a", 320, 240, 3)
    document = Document("doc", "d")
    content = extract(message(animation=animation, document=document))
    assert content.kind == ContentType.ANIMATION
    assert content.meta == {"duration": 3, "width": 320, "height": 240}


def test_spoiler_is_kept():
    photo = (PhotoSize("p", "p", 10, 10),)
    content = extract(message(photo=photo, has_media_spoiler=True))
    assert content.meta == {"has_spoiler": True}


def test_long_caption_is_rejected():
    photo = (PhotoSize("p", "p", 10, 10),)
    with pytest.raises(ContentTooLong) as exc:
        extract(message(photo=photo, caption="x" * 1025))
    assert exc.value.field == "caption"
    assert exc.value.limit == 1024


def test_unsupported_message():
    with pytest.raises(UnsupportedContent):
        extract(message())


class FakeBot:
    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.calls: list[dict] = []

    async def send_message(self, **kwargs):
        assert_real_call("send_message", kwargs)
        self.calls.append(kwargs)
        if self.errors:
            raise self.errors.pop(0)
        return message(text=kwargs["text"])


@pytest.fixture
def sender(settings) -> ContentSender:
    return ContentSender(settings)


TEXT_WITH_BOLD = Content(
    kind=ContentType.TEXT, text="hello", entities=[{"type": "bold", "offset": 0, "length": 5}]
)


async def test_saving_is_allowed_by_default(sender):
    bot = FakeBot()
    await sender.send(bot, 1, TEXT_WITH_BOLD)
    assert bot.calls[0]["protect_content"] is False
    assert bot.calls[0]["entities"][0].type == MessageEntity.BOLD


async def test_protection_can_be_turned_on(sender):
    bot = FakeBot()
    await sender.send(bot, 1, TEXT_WITH_BOLD, protected=True)
    assert bot.calls[0]["protect_content"] is True


async def test_bad_entities_fall_back_to_plain_text(sender):
    bot = FakeBot(BadRequest("Can't parse entities: unsupported start tag"))
    await sender.send(bot, 1, TEXT_WITH_BOLD)
    assert len(bot.calls) == 2
    assert bot.calls[1]["entities"] is None


async def test_unrelated_bad_request_is_not_retried(sender):
    bot = FakeBot(BadRequest("Chat not found"))
    with pytest.raises(BadRequest):
        await sender.send(bot, 1, TEXT_WITH_BOLD)
    assert len(bot.calls) == 1


async def test_short_rate_limit_is_waited_out(settings):
    sender = ContentSender(replace(settings, send_retry_cap=1))
    bot = FakeBot(RetryAfter(0))
    await sender.send(bot, 1, TEXT_WITH_BOLD)
    assert len(bot.calls) == 2


async def test_long_rate_limit_is_not_slept_on(settings):
    sender = ContentSender(replace(settings, send_retry_cap=1))
    bot = FakeBot(RetryAfter(60))
    with pytest.raises(RetryAfter):
        await sender.send(bot, 1, TEXT_WITH_BOLD)
    assert len(bot.calls) == 1


async def test_media_without_file_is_unsupported(sender):
    with pytest.raises(UnsupportedContent):
        await sender.send(FakeBot(), 1, Content(kind=ContentType.PHOTO))


MEDIA = [
    ("video", {"file_id": "v", "file_unique_id": "v", "width": 1, "height": 2, "duration": 3}),
    ("audio", {"file_id": "a", "file_unique_id": "a", "duration": 3, "title": "song"}),
    ("voice", {"file_id": "o", "file_unique_id": "o", "duration": 3}),
    ("document", {"file_id": "d", "file_unique_id": "d"}),
    ("video_note", {"file_id": "n", "file_unique_id": "n", "length": 240, "duration": 3}),
    (
        "sticker",
        {
            "file_id": "s",
            "file_unique_id": "s",
            "width": 512,
            "height": 512,
            "is_animated": False,
            "is_video": False,
            "type": "regular",
        },
    ),
]


@pytest.mark.parametrize(("kind", "payload"), MEDIA)
def test_every_media_type_is_extracted(kind, payload):
    raw = {
        "message_id": 1,
        "date": 0,
        "chat": {"id": 1, "type": "private"},
        kind: payload,
        "caption": "c",
    }
    content = extract(Message.de_json(raw, None))
    assert content.kind == kind
    assert content.file_id == payload["file_id"]
    captionable = kind not in {"video_note", "sticker"}
    assert content.text == ("c" if captionable else None)


class RecordingBot:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def __getattr__(self, name: str):
        async def send(**kwargs):
            assert_real_call(name, kwargs)
            self.calls.append((name, kwargs))
            return message(text="ok")

        return send


@pytest.mark.parametrize(
    ("kind", "method", "field"),
    [
        (ContentType.PHOTO, "send_photo", "photo"),
        (ContentType.VIDEO, "send_video", "video"),
        (ContentType.ANIMATION, "send_animation", "animation"),
        (ContentType.AUDIO, "send_audio", "audio"),
        (ContentType.VOICE, "send_voice", "voice"),
        (ContentType.DOCUMENT, "send_document", "document"),
        (ContentType.VIDEO_NOTE, "send_video_note", "video_note"),
        (ContentType.STICKER, "send_sticker", "sticker"),
    ],
)
async def test_every_media_type_is_sent_with_its_method(sender, kind, method, field):
    bot = RecordingBot()
    await sender.send(bot, 7, Content(kind=kind, file_id="file", meta={"has_spoiler": True}))
    [(name, kwargs)] = bot.calls
    assert name == method
    assert kwargs[field] == "file"
    assert kwargs["chat_id"] == 7


async def test_spoiler_only_goes_to_media_that_supports_it(sender):
    bot = RecordingBot()
    await sender.send(
        bot, 7, Content(kind=ContentType.DOCUMENT, file_id="f", meta={"has_spoiler": True})
    )
    assert "has_spoiler" not in bot.calls[0][1]


async def test_empty_text_is_unsupported(sender):
    with pytest.raises(UnsupportedContent):
        await sender.send(RecordingBot(), 1, Content(kind=ContentType.TEXT, text=""))


async def test_corrupt_stored_entities_are_dropped(sender):
    bot = FakeBot()
    content = Content(kind=ContentType.TEXT, text="hi", entities=[{"nonsense": True}])
    await sender.send(bot, 1, content)
    assert bot.calls[0]["entities"] is None


def test_fakes_reject_parameters_telegram_does_not_have():
    with pytest.raises(TypeError):
        assert_real_call("send_photo", {"chat_id": 1, "photo": "x", "spoiler": True})


def test_caption_above_media_is_kept(sender):
    photo = (PhotoSize("p", "p", 10, 10),)
    content = extract(message(photo=photo, caption="top", show_caption_above_media=True))
    assert content.meta == {"caption_above": True}


async def test_caption_above_media_is_sent(sender):
    bot = RecordingBot()
    content = Content(kind=ContentType.VIDEO, file_id="v", text="top", meta={"caption_above": True})
    await sender.send(bot, 1, content)
    assert bot.calls[0][1]["show_caption_above_media"] is True


async def test_media_caption_entities_fall_back_too(sender):
    calls = []

    class Picky:
        async def send_photo(self, **kwargs):
            assert_real_call("send_photo", kwargs)
            calls.append(kwargs)
            if kwargs["caption_entities"]:
                raise BadRequest("Can't parse entities: bad offset")
            return message(text="ok")

    content = Content(
        kind=ContentType.PHOTO,
        file_id="p",
        text="caption",
        entities=[{"type": "bold", "offset": 0, "length": 3}],
    )
    await sender.send(Picky(), 1, content)
    assert [c["caption_entities"] is None for c in calls] == [False, True]


def test_caption_length_is_measured_like_telegram():
    photo = (PhotoSize("p", "p", 10, 10),)
    with pytest.raises(ContentTooLong) as exc:
        extract(message(photo=photo, caption="😀" * 600))
    assert exc.value.actual == 1200
    assert extract(message(photo=photo, caption="😀" * 512)).text == "😀" * 512


async def test_previews_and_link_buttons_are_sent_back(sender):
    bot = FakeBot()
    content = Content(
        kind=ContentType.TEXT,
        text="read https://example.com",
        meta={
            "preview": {"is_disabled": True},
            "buttons": [[{"text": "site", "url": "https://example.com"}]],
        },
    )
    await sender.send(bot, 1, content)
    [call] = bot.calls
    assert call["link_preview_options"] == LinkPreviewOptions(is_disabled=True)
    assert call["reply_markup"] == InlineKeyboardMarkup(
        [[InlineKeyboardButton("site", url="https://example.com")]]
    )


async def test_rejected_custom_emoji_are_dropped_before_the_rest(sender):
    bot = FakeBot(
        BadRequest("Can't parse entities: custom emoji not allowed"),
        BadRequest("Can't parse entities: still bad"),
    )
    content = Content(
        kind=ContentType.TEXT,
        text="hi 🙂",
        entities=[
            {"type": "bold", "offset": 0, "length": 2},
            {"type": "custom_emoji", "offset": 3, "length": 2, "custom_emoji_id": "1"},
        ],
    )
    await sender.send(bot, 1, content)
    assert [len(c["entities"] or []) for c in bot.calls] == [2, 1, 0]


async def test_a_video_keeps_its_cover(sender):
    calls = []

    class VideoBot:
        async def send_video(self, **kwargs):
            assert_real_call("send_video", kwargs)
            calls.append(kwargs)
            return message(text="sent")

    content = Content(
        kind=ContentType.VIDEO,
        file_id="vid",
        meta={"duration": 30, "cover": "big", "start_timestamp": 12},
    )
    await sender.send(VideoBot(), 1, content)
    assert calls[0]["cover"] == "big"
    assert calls[0]["start_timestamp"] == 12


def album_message(message_id: int, **kwargs) -> Message:
    return Message(
        message_id, datetime.now(UTC), Chat(1, Chat.PRIVATE), media_group_id="g", **kwargs
    )


def photo(file_id: str) -> tuple[PhotoSize, ...]:
    return (PhotoSize(file_id, f"u{file_id}", 800, 600),)


def test_an_album_keeps_every_item_in_order():
    bold = (MessageEntity(MessageEntity.BOLD, 0, 3),)
    messages = [
        album_message(1, photo=photo("p1"), caption="one", caption_entities=bold),
        album_message(2, video=Video("v1", "uv", 640, 480, 9), has_media_spoiler=True),
        album_message(3, photo=photo("p2")),
    ]
    content = extract_album(messages)
    assert content.kind is ContentType.ALBUM
    items = album_items(content)
    assert [(i.kind, i.file_id) for i in items] == [
        (ContentType.PHOTO, "p1"),
        (ContentType.VIDEO, "v1"),
        (ContentType.PHOTO, "p2"),
    ]
    assert items[0].text == "one" and items[0].entities[0]["type"] == "bold"
    assert items[1].meta["has_spoiler"] is True


def test_a_single_item_is_not_an_album():
    content = extract_album([album_message(1, photo=photo("p1"))])
    assert content.kind is ContentType.PHOTO


def test_a_long_caption_names_its_item():
    messages = [
        album_message(1, photo=photo("p1")),
        album_message(2, photo=photo("p2"), caption="x" * 1100),
    ]
    with pytest.raises(ContentTooLong) as error:
        extract_album(messages)
    assert error.value.item == 2


def test_items_that_cannot_share_an_album_are_refused():
    messages = [
        album_message(1, photo=photo("p1")),
        album_message(2, animation=Animation("a", "ua", 1, 1, 1)),
    ]
    with pytest.raises(UnsupportedContent):
        extract_album(messages)


def test_a_damaged_album_is_refused():
    with pytest.raises(UnsupportedContent):
        album_items(Content(kind=ContentType.ALBUM, meta={"items": [{"kind": "photo"}]}))
    with pytest.raises(UnsupportedContent):
        album_items(Content(kind=ContentType.ALBUM))


def test_a_live_photo_keeps_its_still():
    live = LivePhoto("live", "ulive", 1080, 1920, 3, photo=photo("still"))
    content = extract(message(live_photo=live, caption="hi"))
    assert content.kind is ContentType.LIVE_PHOTO
    assert content.file_id == "live"
    assert content.meta["photo"] == "still"


class AlbumBot:
    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.calls: list[dict] = []

    async def send_media_group(self, **kwargs):
        assert_real_call("send_media_group", kwargs)
        self.calls.append(kwargs)
        if self.errors:
            raise self.errors.pop(0)
        return tuple(message(text=str(n)) for n, _ in enumerate(kwargs["media"]))

    async def send_live_photo(self, **kwargs):
        assert_real_call("send_live_photo", kwargs)
        self.calls.append(kwargs)
        return message(text="live")


async def test_an_album_is_sent_as_one_group(sender):
    content = extract_album(
        [
            album_message(
                1,
                photo=photo("p1"),
                caption="hey 🙂",
                caption_entities=(
                    MessageEntity(MessageEntity.CUSTOM_EMOJI, 4, 2, custom_emoji_id="9"),
                ),
            ),
            album_message(2, live_photo=LivePhoto("lv", "ulv", 1, 1, 2, photo=photo("st"))),
        ]
    )
    bot = AlbumBot(BadRequest("Can't parse entities: custom emoji not allowed"))
    sent = await sender.send(bot, 1, content, protected=True)

    assert len(sent) == 2
    first, retry = bot.calls
    assert first["protect_content"] is True
    assert isinstance(retry["media"][0], InputMediaPhoto)
    assert retry["media"][0].caption_entities in (None, ())
    assert isinstance(retry["media"][1], InputMediaLivePhoto)
    assert retry["media"][1].photo == "st"


async def test_a_live_photo_is_sent_with_its_still(sender):
    bot = AlbumBot()
    content = Content(kind=ContentType.LIVE_PHOTO, file_id="lv", meta={"photo": "st"})
    await sender.send(bot, 1, content)
    assert bot.calls[0]["live_photo"] == "lv"
    assert bot.calls[0]["photo"] == "st"


async def test_document_and_audio_albums(sender):
    bot = AlbumBot()
    documents = extract_album(
        [
            album_message(1, document=Document("d1", "ud1")),
            album_message(2, document=Document("d2", "ud2"), caption="notes"),
        ]
    )
    audio = extract_album(
        [
            album_message(1, audio=Audio("a1", "ua1", 60, title="one")),
            album_message(2, audio=Audio("a2", "ua2", 90, performer="me")),
        ]
    )
    await sender.send(bot, 1, documents)
    await sender.send(bot, 1, audio)
    assert [type(m).__name__ for m in bot.calls[0]["media"]] == ["InputMediaDocument"] * 2
    assert [m.title for m in bot.calls[1]["media"]] == ["one", None]


def test_a_live_photo_without_a_still_is_refused():
    with pytest.raises(UnsupportedContent):
        extract(message(live_photo=LivePhoto("live", "ulive", 1, 1, 3)))


async def test_entity_errors_without_entities_are_not_retried(sender):
    bot = FakeBot(BadRequest("Can't parse entities: odd"))
    with pytest.raises(BadRequest):
        await sender.send(bot, 1, Content(kind=ContentType.TEXT, text="plain"))
    assert len(bot.calls) == 1
