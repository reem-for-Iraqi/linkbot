import logging
from collections.abc import Callable
from enum import StrEnum

import httpx
from telegram import Bot
from telegram.error import BadRequest, Forbidden, NetworkError, RetryAfter, TelegramError

from linkbot.models import Content, ContentType, Link, UnsupportedContent
from linkbot.services import tokens
from linkbot.services.content import ContentSender
from linkbot.services.deletion import DeletionService
from linkbot.services.links import LinkService
from linkbot.services.throttle import Throttle

log = logging.getLogger(__name__)


class Delivery(StrEnum):
    SENT = "sent"
    UNAVAILABLE = "unavailable"
    BLOCKED = "blocked"
    THROTTLED = "throttled"
    USED = "used"
    TRY_AGAIN = "try_again"
    ONCE_FAILED = "once_failed"
    OPENING = "opening"
    NO_VOICE = "no_voice"


class _Send(StrEnum):
    SENT = "sent"
    BLOCKED = "blocked"
    NO_VOICE = "no_voice"
    BUSY = "busy"
    UNREACHABLE = "unreachable"
    BROKEN = "broken"
    UNCERTAIN = "uncertain"


NOT_SENT = frozenset({_Send.BLOCKED, _Send.NO_VOICE, _Send.BUSY, _Send.UNREACHABLE})
REFUSED = {_Send.BLOCKED: Delivery.BLOCKED, _Send.NO_VOICE: Delivery.NO_VOICE}
PLAYABLE = frozenset(
    {ContentType.VOICE, ContentType.VIDEO, ContentType.VIDEO_NOTE, ContentType.AUDIO}
)
ANNOUNCED = frozenset({Delivery.SENT, Delivery.ONCE_FAILED})

OnOpened = Callable[[Link, bool], None]
NEVER_LEFT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


class DeliveryService:
    def __init__(
        self,
        links: LinkService,
        sender: ContentSender,
        deletion: DeletionService,
        throttle: Throttle,
    ) -> None:
        self._links = links
        self._sender = sender
        self._deletion = deletion
        self._throttle = throttle

    async def open_link(
        self,
        bot: Bot,
        chat_id: int,
        user_id: int,
        token: str,
        on_opened: OnOpened | None = None,
    ) -> Delivery:
        if not self._throttle.allow(user_id):
            return Delivery.THROTTLED

        link = await self._links.resolve(token)
        if link is None:
            return await self._missing(token, user_id)
        if link.single_use:
            result = await self._open_once(bot, chat_id, user_id, link)
        else:
            result = await self._open_permanent(bot, chat_id, link)

        if result is Delivery.SENT and user_id != link.owner_id:
            await self._count_open(link.token)
        if on_opened is not None and result in ANNOUNCED:
            on_opened(link, result is Delivery.SENT)
        return result

    async def _count_open(self, token: str) -> None:
        try:
            await self._links.record_open(token)
        except Exception:
            log.exception("could not count an open of %s", tokens.redact(token))

    async def preview(self, bot: Bot, chat_id: int, link: Link) -> Delivery:
        if not self._throttle.allow(link.owner_id):
            return Delivery.THROTTLED
        result, _ = await self._send(bot, chat_id, link)
        return Delivery.SENT if result is _Send.SENT else Delivery.UNAVAILABLE

    async def _open_permanent(self, bot: Bot, chat_id: int, link: Link) -> Delivery:
        result, message_id = await self._send(bot, chat_id, link)
        if result in REFUSED:
            return REFUSED[result]
        if result is _Send.BROKEN:
            return Delivery.UNAVAILABLE
        if message_id is None:
            return Delivery.TRY_AGAIN

        if await self._links.resolve(link.token) is None:
            log.info(
                "link %s was disabled mid-delivery, removing the copy now",
                tokens.redact(link.token),
            )
            await self._deletion.schedule(chat_id, message_id, delay=0)
        return Delivery.SENT

    async def _open_once(self, bot: Bot, chat_id: int, user_id: int, link: Link) -> Delivery:
        claim = await self._links.claim(link.token, user_id)
        if claim is None:
            return await self._missing(link.token, user_id)

        result = _Send.UNCERTAIN
        try:
            result, _ = await self._send(bot, chat_id, link)
        finally:
            released = await self._links.settle_claim(claim, nothing_sent=result in NOT_SENT)

        label = tokens.redact(link.token)
        if released:
            log.info("one-time link %s was not delivered (%s) and stays valid", label, result)
            return REFUSED.get(result, Delivery.TRY_AGAIN)
        log.info("one-time link %s consumed (%s)", label, result)
        if result is _Send.SENT:
            return Delivery.SENT
        if result in NOT_SENT:
            return Delivery.UNAVAILABLE
        return Delivery.ONCE_FAILED

    async def _missing(self, token: str, user_id: int) -> Delivery:
        claimer = self._links.claimed_by(token)
        if claimer is not None:
            return Delivery.OPENING if claimer == user_id else Delivery.TRY_AGAIN
        if await self._links.was_consumed(token):
            return Delivery.USED
        return Delivery.UNAVAILABLE

    async def _send(self, bot: Bot, chat_id: int, link: Link) -> tuple[_Send, int | None]:
        label = tokens.redact(link.token)
        try:
            sent = await self._sender.send(bot, chat_id, link.content, link.protected)
        except Forbidden:
            log.info("delivery to %s blocked by the recipient", chat_id)
            return _Send.BLOCKED, None
        except RetryAfter as exc:
            log.warning("delivery of %s refused by flood control: %s", label, exc)
            return _Send.BUSY, None
        except UnsupportedContent:
            log.error("link %s has an unusable content type", label)
            return _Send.BROKEN, None
        except BadRequest as exc:
            if "voice_messages_forbidden" in str(exc).lower():
                log.info("%s does not accept voice or video messages", chat_id)
                return _Send.NO_VOICE, None
            log.error("telegram rejected the content of link %s: %s", label, exc)
            return _Send.BROKEN, None
        except NetworkError as exc:
            if isinstance(exc.__cause__, NEVER_LEFT):
                log.warning("delivery of %s could not reach telegram: %s", label, exc)
                return _Send.UNREACHABLE, None
            log.error(
                "delivery of %s hit a network error (%s); if the message arrived "
                "it has no deletion timer",
                label,
                exc,
            )
            return _Send.UNCERTAIN, None
        except TelegramError as exc:
            log.warning("delivery of %s failed: %s", label, exc)
            return _Send.UNCERTAIN, None

        lifetime = self._deletion.lifetime(_playback(link.content))
        await self._deletion.schedule(chat_id, sent.message_id, lifetime)
        return _Send.SENT, sent.message_id


def _playback(content: Content) -> float:
    duration = content.meta.get("duration") if content.kind in PLAYABLE else None
    return float(duration) if isinstance(duration, int | float) else 0.0
