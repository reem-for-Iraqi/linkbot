from dataclasses import dataclass

from linkbot.models import LinkMode

HOME = "home"
HELP = "help"
DEVELOPER = "dev"
CREATE = "create"
CLOSE = "close"

CREATE_MODE_PATTERN = r"^create:(permanent|once)$"
FORGET_PATTERN = r"^forget:\d+$"
LIST_PATTERN = r"^links:\d+$"
VIEW_PATTERN = r"^v:\d+:\d+:"
PREVIEW_PATTERN = r"^p:\d+:\d+:"
REMOVE_PATTERN = r"^d:\d+:"
DISABLE_PATTERN = r"^disable:"
MUTE_PATTERN = r"^mute:"
NOTICES_PATTERN = r"^n:\d+:\d+:"


@dataclass(frozen=True, slots=True)
class LinkRef:
    offset: int
    position: int
    token: str

    @property
    def number(self) -> int:
        return self.offset + self.position + 1


def create_with(mode: LinkMode) -> str:
    return f"create:{mode}"


def forget(issued_at: int) -> str:
    return f"forget:{issued_at}"


def links_list(offset: int) -> str:
    return f"links:{offset}"


def view(offset: int, position: int, token: str) -> str:
    return f"v:{offset}:{position}:{token}"


def preview(offset: int, position: int, token: str) -> str:
    return f"p:{offset}:{position}:{token}"


def remove(offset: int, token: str) -> str:
    return f"d:{offset}:{token}"


def disable(token: str) -> str:
    return f"disable:{token}"


def mute(token: str) -> str:
    return f"mute:{token}"


def toggle_notices(offset: int, position: int, token: str) -> str:
    return f"n:{offset}:{position}:{token}"


def parse_create(data: str | None) -> LinkMode | None:
    _, _, raw = (data or "").partition(":")
    try:
        return LinkMode(raw)
    except ValueError:
        return None


def parse_forget(data: str | None) -> int | None:
    return _non_negative((data or "").partition(":")[2])


def parse_list(data: str | None) -> int:
    _, _, raw = (data or "").partition(":")
    return _non_negative(raw) or 0


def parse_ref(data: str | None) -> LinkRef | None:
    parts = (data or "").split(":", 3)
    if len(parts) != 4 or not parts[3]:
        return None
    offset, position = _non_negative(parts[1]), _non_negative(parts[2])
    if offset is None or position is None:
        return None
    return LinkRef(offset, position, parts[3])


def parse_remove(data: str | None) -> tuple[int, str] | None:
    parts = (data or "").split(":", 2)
    if len(parts) != 3 or not parts[2]:
        return None
    return _non_negative(parts[1]) or 0, parts[2]


def parse_disable(data: str | None) -> str:
    return (data or "").partition(":")[2]


def parse_mute(data: str | None) -> str:
    return (data or "").partition(":")[2]


def _non_negative(raw: str) -> int | None:
    try:
        return max(0, int(raw))
    except ValueError:
        return None
