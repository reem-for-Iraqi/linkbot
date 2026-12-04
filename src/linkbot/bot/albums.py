import asyncio
import time

KEEP_OUTCOMES_FOR = 120.0
WAIT_LIMIT = 30.0


class Albums:
    def __init__(self, wait_limit: float = WAIT_LIMIT) -> None:
        self._wait_limit = wait_limit
        self._outcomes: dict[str, tuple[asyncio.Future[bool], float]] = {}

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
