import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

TRUE_WORDS = frozenset({"1", "true", "yes", "on"})
FALSE_WORDS = frozenset({"0", "false", "no", "off"})
LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
LINK_SCHEMES = ("https", "http", "tg")
TOKEN_FORMAT = re.compile(r"\d+:[A-Za-z0-9_-]{30,}")

HOUR = 3600.0
DAY = 24 * HOUR
TELEGRAM_DELETE_LIMIT = 48 * HOUR


class ConfigError(Exception):
    pass


def _read(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def _float(name: str, default: float) -> float:
    raw = _read(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from None


def _int(name: str, default: int) -> int:
    raw = _read(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from None


def _flag(name: str, default: bool) -> bool:
    raw = _read(name)
    if raw is None:
        return default
    word = raw.lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    raise ConfigError(f"{name} must be true or false, got {raw!r}")


def _optional(name: str, default: str | None) -> str | None:
    if name not in os.environ:
        return default
    return _read(name)


def _path(name: str) -> Path | None:
    raw = _read(name)
    return Path(raw) if raw else None


def _timezone(name: str) -> ZoneInfo | None:
    raw = _read(name)
    if raw is None:
        return None
    try:
        return ZoneInfo(raw)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"{name} is not a known timezone: {raw!r}") from None


@dataclass(frozen=True)
class Settings:
    bot_token: str = field(repr=False)
    db_path: Path = Path("bot.db")
    log_level: str = "INFO"

    delete_after: float = 5.0
    protect_content: bool = False
    notify_opens: bool = True
    token_bytes: int = 16

    delete_max_retries: int = 3
    delete_backoff_base: float = 15.0
    delete_backoff_max: float = 300.0

    send_max_retries: int = 2
    send_retry_cap: float = 30.0
    send_timeout: float = 60.0

    sweep_interval: float = 60.0
    sweep_grace: float = 60.0
    sweep_batch: int = 200
    sweep_pause: float = 0.05
    clock_skew_grace: float = 60.0
    recovery_limit: int = 500

    pending_max_age: float = TELEGRAM_DELETE_LIMIT
    pending_max_attempts: int = 12

    max_links_per_user: int = 10_000
    max_links_per_day: int = 1_000

    delivery_limit: int = 10
    delivery_window: float = 60.0

    notice_limit: int = 20
    notice_window: float = 60.0

    awaiting_timeout: float = HOUR
    album_wait: float = 1.0
    disabled_retention_days: float = 30.0
    session_max_age: float = DAY
    housekeeping_interval: float = HOUR

    links_page_size: int = 8
    timezone: ZoneInfo | None = None
    developer_url: str | None = "https://t.me/PZWPp"
    health_file: Path | None = None

    def __post_init__(self) -> None:
        if not self.bot_token:
            raise ConfigError("BOT_TOKEN is not set")
        if not TOKEN_FORMAT.fullmatch(self.bot_token):
            raise ConfigError("BOT_TOKEN does not look like a token from BotFather")
        if str(self.db_path) in {"", ":memory:"}:
            raise ConfigError("DB_PATH must point to a file, or every link is lost on restart")
        if self.log_level not in LOG_LEVELS:
            choices = ", ".join(sorted(LOG_LEVELS))
            raise ConfigError(f"LOG_LEVEL must be one of {choices}, got {self.log_level!r}")

        for item in fields(self):
            limits = RANGES.get(item.name)
            if limits is None:
                continue
            value = getattr(self, item.name)
            low, high = limits
            if not low <= value <= high:
                raise ConfigError(
                    f"{item.name.upper()} must be between {low:g} and {high:g}, got {value!r}"
                )

        if self.delete_backoff_base > self.delete_backoff_max:
            raise ConfigError("DELETE_BACKOFF_BASE cannot be larger than DELETE_BACKOFF_MAX")
        if self.pending_max_age < self.delete_after + self.delete_backoff_max:
            raise ConfigError(
                "PENDING_MAX_AGE must leave room for DELETE_AFTER plus one DELETE_BACKOFF_MAX, "
                "otherwise copies are given up before they are due"
            )
        if self.delete_max_retries > self.pending_max_attempts:
            raise ConfigError("DELETE_MAX_RETRIES cannot be larger than PENDING_MAX_ATTEMPTS")
        if self.developer_url is not None:
            url = urlparse(self.developer_url)
            if url.scheme not in LINK_SCHEMES or not url.netloc:
                schemes = ", ".join(f"{scheme}://" for scheme in LINK_SCHEMES)
                raise ConfigError(
                    f"DEVELOPER_URL must be a full link starting with {schemes}, "
                    f"got {self.developer_url!r}"
                )

    @classmethod
    def from_env(cls) -> "Settings":
        token = _read("BOT_TOKEN")
        if not token:
            raise ConfigError("BOT_TOKEN is not set")

        values: dict[str, Any] = {
            "bot_token": token,
            "timezone": _timezone("TIMEZONE"),
            "developer_url": _optional("DEVELOPER_URL", cls.developer_url),
            "health_file": _path("HEALTH_FILE"),
        }
        for item in fields(cls):
            if item.name in values:
                continue
            name, default = item.name.upper(), item.default
            if isinstance(default, bool):
                values[item.name] = _flag(name, default)
            elif isinstance(default, int):
                values[item.name] = _int(name, default)
            elif isinstance(default, float):
                values[item.name] = _float(name, default)
            elif isinstance(default, Path):
                values[item.name] = Path(_read(name) or default)
            elif isinstance(default, str):
                values[item.name] = _read(name) or default
        values["log_level"] = values["log_level"].upper()
        return cls(**values)


RANGES: dict[str, tuple[float, float]] = {
    "delete_after": (1, TELEGRAM_DELETE_LIMIT - HOUR),
    "token_bytes": (16, 32),
    "delete_max_retries": (1, 100),
    "delete_backoff_base": (1, HOUR),
    "delete_backoff_max": (1, DAY),
    "send_max_retries": (0, 10),
    "send_retry_cap": (0, 600),
    "send_timeout": (5, 600),
    "sweep_interval": (10, HOUR),
    "sweep_grace": (0, HOUR),
    "sweep_batch": (1, 1_000),
    "sweep_pause": (0, 1),
    "clock_skew_grace": (0, HOUR),
    "recovery_limit": (0, 100_000),
    "pending_max_age": (60, TELEGRAM_DELETE_LIMIT),
    "pending_max_attempts": (1, 1_000),
    "max_links_per_user": (0, 1_000_000_000),
    "max_links_per_day": (0, 1_000_000_000),
    "delivery_limit": (0, 10_000),
    "delivery_window": (1, DAY),
    "notice_limit": (0, 10_000),
    "notice_window": (1, DAY),
    "awaiting_timeout": (60, 7 * DAY),
    "album_wait": (0.01, 10),
    "disabled_retention_days": (0, 3_650),
    "session_max_age": (60, 365 * DAY),
    "housekeeping_interval": (60, DAY),
    "links_page_size": (1, 20),
}
