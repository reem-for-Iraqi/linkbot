import logging
import time
from dataclasses import dataclass
from enum import StrEnum

from linkbot.config import DAY, Settings
from linkbot.models import Content, Link, LinkMode, LinkSummary
from linkbot.services import tokens
from linkbot.storage import LinkRepository

log = logging.getLogger(__name__)

TOKEN_ATTEMPTS = 5
STALE_CLAIM_AFTER = 300
NAME_LIMIT = 32


def clean_name(raw: str) -> str:
    return " ".join(raw.split())


class DisableResult(StrEnum):
    DISABLED = "disabled"
    ALREADY_DISABLED = "already_disabled"
    NOT_FOUND = "not_found"


class QuotaProblem(StrEnum):
    TOO_MANY_ACTIVE = "too_many_active"
    TOO_MANY_TODAY = "too_many_today"


@dataclass(frozen=True, slots=True)
class LinksPage:
    total: int
    offset: int
    page_size: int
    items: list[LinkSummary]

    @property
    def has_previous(self) -> bool:
        return self.offset > 0

    @property
    def has_next(self) -> bool:
        return self.offset + self.page_size < self.total


@dataclass(frozen=True, slots=True)
class Claim:
    token: str
    stamp: float


class LinkService:
    def __init__(self, repo: LinkRepository, settings: Settings) -> None:
        self._repo = repo
        self._settings = settings
        self._in_flight: dict[str, int] = {}

    async def create(
        self,
        owner_id: int,
        content: Content,
        mode: LinkMode = LinkMode.PERMANENT,
        protected: bool = False,
    ) -> str:
        for _ in range(TOKEN_ATTEMPTS):
            token = tokens.generate(self._settings.token_bytes)
            if await self._repo.insert(token, owner_id, content, mode, protected):
                return token
        raise RuntimeError("could not generate a unique token")

    async def resolve(self, token: str) -> Link | None:
        if not tokens.is_valid(token):
            return None
        return await self._repo.get_active(token)

    async def resolve_owned(self, token: str, owner_id: int) -> Link | None:
        link = await self.resolve(token)
        if link is None or link.owner_id != owner_id:
            return None
        return link

    async def disable(self, token: str, owner_id: int) -> DisableResult:
        if not tokens.is_valid(token):
            return DisableResult.NOT_FOUND
        if await self._repo.disable(token, owner_id):
            return DisableResult.DISABLED
        if await self._repo.exists_for_owner(token, owner_id):
            return DisableResult.ALREADY_DISABLED
        return DisableResult.NOT_FOUND

    async def set_muted(self, token: str, owner_id: int, muted: bool) -> bool:
        return tokens.is_valid(token) and await self._repo.set_muted(token, owner_id, muted)

    async def set_protected(self, token: str, owner_id: int, protected: bool) -> bool:
        return tokens.is_valid(token) and await self._repo.set_protected(token, owner_id, protected)

    async def set_name(self, token: str, owner_id: int, name: str) -> bool:
        return tokens.is_valid(token) and await self._repo.set_name(token, owner_id, name)

    async def record_open(self, token: str) -> None:
        await self._repo.record_open(token)

    async def claim(self, token: str, user_id: int) -> Claim | None:
        stamp = await self._repo.claim(token)
        if stamp is None:
            return None
        self._in_flight[token] = user_id
        return Claim(token, stamp)

    async def settle_claim(self, claim: Claim, nothing_sent: bool) -> bool:
        try:
            if nothing_sent and await self._repo.release(claim.token, claim.stamp):
                return True
            await self._repo.wipe(claim.token)
        except Exception:
            log.exception(
                "could not settle one-time link %s, housekeeping will wipe it",
                tokens.redact(claim.token),
            )
        finally:
            self._in_flight.pop(claim.token, None)
        return False

    def claimed_by(self, token: str) -> int | None:
        return self._in_flight.get(token)

    async def was_consumed(self, token: str) -> bool:
        return tokens.is_valid(token) and await self._repo.was_consumed(token)

    async def quota_problem(self, owner_id: int) -> QuotaProblem | None:
        limit = self._settings.max_links_per_user
        if limit and await self._repo.count_active(owner_id) >= limit:
            return QuotaProblem.TOO_MANY_ACTIVE

        limit = self._settings.max_links_per_day
        since = time.time() - DAY
        if limit and await self._repo.count_created_since(owner_id, since) >= limit:
            return QuotaProblem.TOO_MANY_TODAY

        return None

    async def page(self, owner_id: int, offset: int) -> LinksPage:
        size = self._settings.links_page_size
        total = await self._repo.count_active(owner_id)
        if total == 0:
            return LinksPage(0, 0, size, [])

        last_page = (total - 1) // size * size
        offset = max(0, min(offset, last_page))
        items = await self._repo.list_active(owner_id, size, offset)
        return LinksPage(total, offset, size, items)

    async def forget_owner(self, owner_id: int) -> int:
        removed = await self._repo.delete_all_for_owner(owner_id)
        log.info("deleted %d link(s) at the owner's request", removed)
        return removed

    async def wipe_interrupted(self, grace: float = STALE_CLAIM_AFTER) -> int:
        cutoff = time.time() - grace
        wiped = await self._repo.wipe_inactive_before(cutoff, keep=tuple(self._in_flight))
        if wiped:
            log.warning("wiped content left behind by %d interrupted delivery(ies)", wiped)
        return wiped

    async def purge_expired(self) -> int:
        await self._repo.purge_creations_before(time.time() - DAY)
        days = self._settings.disabled_retention_days
        if not days:
            return 0
        removed = await self._repo.purge_disabled_before(time.time() - days * DAY)
        if removed:
            log.info("purged %d disabled link(s) past retention", removed)
        return removed
