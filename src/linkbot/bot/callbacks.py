from dataclasses import dataclass

from linkbot.models import Draft, LinkMode

HOME = "home"
HELP = "help"
DEVELOPER = "dev"
CREATE = "create"
CLOSE = "close"

CREATE_MODE_PATTERN = r"^create:(permanent|once):[01]$"
CREATE_LOCK_PATTERN = r"^create:lock:[01]$"
FORGET_PATTERN = r"^forget:\d+$"
LIST_PATTERN = r"^links:\d+$"
VIEW_PATTERN = r"^v:\d+:\d+:"
PREVIEW_PATTERN = r"^p:\d+:\d+:"
REMOVE_PATTERN = r"^d:\d+:"
DISABLE_PATTERN = r"^disable:"
MUTE_PATTERN = r"^mute:"
FINISH_PATTERN = r"^finish:"
CONFIRM_PATTERN = r"^(xd:|xr:\d+:\d+:)"
NOTICES_PATTERN = r"^n:\d+:\d+:"
PROTECT_PATTERN = r"^l:\d+:\d+:"


@dataclass(frozen=True, slots=True)
class LinkRef:
    offset: int
    position: int
    token: str

    @property
    def number(self) -> int:
        return self.offset + self.position + 1


def create_with(mode: LinkMode, protected: bool) -> str:
    return f"create:{mode}:{int(protected)}"


def create_lock(protected: bool) -> str:
    return f"create:lock:{int(protected)}"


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


def finish(token: str) -> str:
    return f"finish:{token}"


def confirm_disable(token: str) -> str:
    return f"xd:{token}"


def confirm_remove(offset: int, position: int, token: str) -> str:
    return f"xr:{offset}:{position}:{token}"


def toggle_notices(offset: int, position: int, token: str) -> str:
    return f"n:{offset}:{position}:{token}"


def toggle_protect(offset: int, position: int, token: str) -> str:
    return f"l:{offset}:{position}:{token}"


def parse_create(data: str | None) -> Draft | None:
    parts = (data or "").split(":")
    if len(parts) != 3 or parts[2] not in ("0", "1"):
        return None
    try:
        return Draft(LinkMode(parts[1]), parts[2] == "1")
    except ValueError:
        return None


def parse_create_lock(data: str | None) -> bool:
    return (data or "").endswith(":1")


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


def parse_token(data: str | None) -> str:
    return (data or "").partition(":")[2]


def _non_negative(raw: str) -> int | None:
    try:
        return max(0, int(raw))
    except ValueError:
        return None
