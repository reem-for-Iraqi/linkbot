import re
import secrets

_TOKEN = re.compile(r"[A-Za-z0-9_-]{8,64}")


def generate(nbytes: int) -> str:
    return secrets.token_urlsafe(nbytes)


def is_valid(token: object) -> bool:
    return isinstance(token, str) and _TOKEN.fullmatch(token) is not None


def redact(token: object) -> str:
    if not isinstance(token, str) or not token:
        return "<invalid>"
    return f"{token[:4]}...({len(token)})"


def from_user_input(raw: str) -> str:
    raw = raw.strip()
    if "?start=" in raw:
        raw = raw.split("?start=", 1)[1]
    return raw.split("&", 1)[0]


def link_url(bot_username: str, token: str) -> str:
    return f"https://t.me/{bot_username}?start={token}"
