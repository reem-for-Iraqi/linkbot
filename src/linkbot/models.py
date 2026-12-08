from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ContentType(StrEnum):
    TEXT = "text"
    PHOTO = "photo"
    VIDEO = "video"
    AUDIO = "audio"
    VOICE = "voice"
    DOCUMENT = "document"
    ANIMATION = "animation"
    VIDEO_NOTE = "video_note"
    STICKER = "sticker"
    LIVE_PHOTO = "live_photo"
    ALBUM = "album"


CAPTIONABLE = frozenset(
    {
        ContentType.PHOTO,
        ContentType.LIVE_PHOTO,
        ContentType.VIDEO,
        ContentType.AUDIO,
        ContentType.VOICE,
        ContentType.DOCUMENT,
        ContentType.ANIMATION,
    }
)

SPOILERABLE = frozenset(
    {ContentType.PHOTO, ContentType.VIDEO, ContentType.ANIMATION, ContentType.LIVE_PHOTO}
)

ALBUM_KINDS = frozenset(
    {
        ContentType.PHOTO,
        ContentType.VIDEO,
        ContentType.LIVE_PHOTO,
        ContentType.DOCUMENT,
        ContentType.AUDIO,
    }
)
ALBUM_LIMIT = 10


class LinkMode(StrEnum):
    PERMANENT = "permanent"
    ONCE = "once"


class CreateState(StrEnum):
    READY = "ready"
    IDLE = "idle"
    EXPIRED = "expired"
    NAMING = "naming"
    EXTRA = "extra"
    DUPLICATE = "duplicate"
    IGNORED = "ignored"


@dataclass(frozen=True, slots=True)
class Draft:
    mode: LinkMode
    protected: bool


@dataclass(frozen=True, slots=True)
class Turn:
    state: CreateState
    draft: Draft
    naming: str | None = None


@dataclass(frozen=True, slots=True)
class Content:
    kind: ContentType
    file_id: str | None = None
    text: str | None = None
    entities: list[dict[str, Any]] | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Link:
    token: str
    owner_id: int
    content: Content
    created_at: float
    mode: LinkMode = LinkMode.PERMANENT
    muted: bool = False
    protected: bool = False
    name: str | None = None
    opens: int = 0

    @property
    def single_use(self) -> bool:
        return self.mode == LinkMode.ONCE


@dataclass(frozen=True, slots=True)
class LinkSummary:
    token: str
    kind: ContentType
    created_at: float
    mode: LinkMode
    name: str | None = None


@dataclass(frozen=True, slots=True)
class PendingDeletion:
    chat_id: int
    message_id: int
    delete_at: float
    attempts: int


class UnsupportedContent(Exception):
    pass


class ContentTooLong(Exception):
    def __init__(self, field: str, limit: int, actual: int, item: int | None = None) -> None:
        super().__init__(f"{field} is {actual} characters, limit is {limit}")
        self.field = field
        self.limit = limit
        self.actual = actual
        self.item = item
