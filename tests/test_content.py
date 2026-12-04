from dataclasses import replace
from datetime import UTC, datetime

import pytest
from telegram import Animation, Chat, Document, Message, MessageEntity, PhotoSize
from telegram.error import BadRequest, RetryAfter

from linkbot.models import Content, ContentTooLong, ContentType, UnsupportedContent
from linkbot.services.content import ContentSender, extract
from tests.fakes import assert_real_call

CHAT = Chat(1, Chat.PRIVATE)


def message(**kwargs) -> Message:
    return Message(message_id=1, date=datetime.now(UTC), chat=CHAT, **kwargs)


def test_plain_text():
    content = extract(message(text="hello"))
    assert content.kind == ContentType.TEXT
    assert content.text == "hello"
    assert content.entities is None


def test_custom_emoji_entities_are_dropped():
    entities = (
        MessageEntity(MessageEntity.BOLD, 0, 2),
        MessageEntity(MessageEntity.CUSTOM_EMOJI, 3, 2, custom_emoji_id="1"),
    )
    content = extract(message(text="hi 🙂", entities=entities))
    assert [e["type"] for e in content.entities] == ["bold"]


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


async def test_protection_can_be_turned_on(settings):
    bot = FakeBot()
    await ContentSender(replace(settings, protect_content=True)).send(bot, 1, TEXT_WITH_BOLD)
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
