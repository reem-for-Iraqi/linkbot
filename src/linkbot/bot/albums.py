import asyncio
import time
from dataclasses import dataclass, field

from telegram import Message

KEEP_OUTCOMES_FOR = 120.0
WAIT_LIMIT = 30.0
COLLECT_LIMIT = 10.0


@dataclass
class _Basket:
    messages: list[Message] = field(default_factory=list)
    last: float = field(default_factory=time.monotonic)

    def add(self, message: Message) -> None:
        self.messages.append(message)
        self.last = time.monotonic()


class Albums:
    def __init__(
        self,
        quiet: float,
        collect_limit: float = COLLECT_LIMIT,
        wait_limit: float = WAIT_LIMIT,
    ) -> None:
        self._quiet = quiet
        self._collect_limit = collect_limit
        self._wait_limit = wait_limit
        self._baskets: dict[str, _Basket] = {}
        self._closed: dict[str, float] = {}
        self._outcomes: dict[str, tuple[asyncio.Future[bool], float]] = {}

    def join(self, key: str, message: Message) -> bool:
        self._forget_old()
        if key in self._closed:
            return False
        self._baskets.setdefault(key, _Basket()).add(message)
        return True

    async def collect(self, key: str, message: Message) -> list[Message]:
        basket = self._baskets.setdefault(key, _Basket())
        basket.add(message)
        deadline = time.monotonic() + self._collect_limit
        while (now := time.monotonic()) < deadline and now - basket.last < self._quiet:
            await asyncio.sleep(min(basket.last + self._quiet, deadline) - now)
        del self._baskets[key]
        self._closed[key] = time.monotonic()
        return sorted(basket.messages, key=lambda m: m.message_id)

    def settle(self, key: str, linked: bool) -> None:
        outcome = self._outcome(key)
        if not outcome.done():
            outcome.set_result(linked)

    async def linked(self, key: str) -> bool:
        outcome = self._outcome(key)
        try:
            return await asyncio.wait_for(asyncio.shield(outcome), self._wait_limit)
        except TimeoutError:
            return False

    def _outcome(self, key: str) -> asyncio.Future[bool]:
        self._forget_old()
        entry = self._outcomes.get(key)
        if entry is None:
            entry = (asyncio.get_running_loop().create_future(), time.monotonic())
            self._outcomes[key] = entry
        return entry[0]

    def _forget_old(self) -> None:
        cutoff = time.monotonic() - KEEP_OUTCOMES_FOR
        for key, (_, created) in list(self._outcomes.items()):
            if created < cutoff:
                del self._outcomes[key]
        for key, closed in list(self._closed.items()):
            if closed < cutoff:
                del self._closed[key]
