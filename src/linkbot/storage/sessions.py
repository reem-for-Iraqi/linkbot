import asyncio
import sqlite3
import time
from typing import Any

from linkbot.models import CreateState, Draft, LinkMode, Turn
from linkbot.storage.database import Database

CREATING_GRACE = 60


class SessionRepository:
    def __init__(
        self, db: Database, awaiting_timeout: float, protect_by_default: bool = False
    ) -> None:
        self._db = db
        self._awaiting_timeout = awaiting_timeout
        self._protect_by_default = protect_by_default
        self._arrivals = asyncio.Lock()

    async def start_awaiting(
        self,
        user_id: int,
        mode: LinkMode = LinkMode.PERMANENT,
        protected: bool = False,
        rejected_group: str | None = None,
    ) -> None:
        await self._db.transact(
            lambda tx: _upsert(
                tx,
                user_id,
                awaiting=1,
                naming_token=None,
                creating_at=None,
                create_mode=str(mode),
                create_protected=int(protected),
                last_group=rejected_group,
                group_accepted=0,
            )
        )

    async def clear_awaiting(self, user_id: int) -> None:
        await self._db.transact(lambda tx: _upsert(tx, user_id, awaiting=0, creating_at=None))

    async def start_naming(self, user_id: int, token: str) -> bool:
        def work(tx: sqlite3.Connection) -> bool:
            row = tx.execute("SELECT extra FROM sessions WHERE user_id = ?", (user_id,)).fetchone()
            _upsert(
                tx, user_id, naming_token=token, naming_at=time.time(), creating_at=None, extra=0
            )
            return bool(row and row["extra"])

        return await self._db.transact(work)

    async def end_naming(self, user_id: int) -> None:
        await self._db.transact(lambda tx: _upsert(tx, user_id, naming_token=None))

    async def set_panel(self, user_id: int, chat_id: int | None, message_id: int | None) -> None:
        await self._db.transact(
            lambda tx: _upsert(tx, user_id, panel_chat_id=chat_id, panel_message_id=message_id)
        )

    async def get_panel(self, user_id: int) -> tuple[int, int] | None:
        row = await self._db.fetch_one(
            "SELECT panel_chat_id, panel_message_id FROM sessions WHERE user_id = ?",
            (user_id,),
        )
        if row is None or row["panel_chat_id"] is None or row["panel_message_id"] is None:
            return None
        return row["panel_chat_id"], row["panel_message_id"]

    async def begin_create(self, user_id: int, group: str | None, sent_at: float) -> Turn:
        timeout, protect = self._awaiting_timeout, self._protect_by_default
        async with self._arrivals:
            return await self._db.transact(
                lambda tx: _begin_create(tx, user_id, group, sent_at, timeout, protect)
            )

    async def delete(self, user_id: int) -> None:
        await self._db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))

    async def purge_idle(self, updated_before: float) -> int:
        stale_awaiting = time.time() - self._awaiting_timeout
        return await self._db.execute(
            "DELETE FROM sessions WHERE updated_at < ? AND (awaiting = 0 OR updated_at < ?)",
            (updated_before, stale_awaiting),
        )


def _begin_create(
    tx: sqlite3.Connection,
    user_id: int,
    group: str | None,
    sent_at: float,
    awaiting_timeout: float,
    protect_by_default: bool,
) -> Turn:
    row = tx.execute(
        "SELECT awaiting, last_group, create_mode, create_protected, group_accepted, updated_at, "
        "naming_token, naming_at, creating_at FROM sessions WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    session = dict(row) if row else {}
    now = time.time()
    mode = LinkMode.ONCE if session.get("create_mode") == LinkMode.ONCE else LinkMode.PERMANENT
    stored = session.get("create_protected")
    draft = Draft(mode, protect_by_default if stored is None else bool(stored))

    if group and group == session.get("last_group"):
        state = CreateState.DUPLICATE if session["group_accepted"] else CreateState.IGNORED
        return Turn(state, draft)

    naming_at = session.get("naming_at") or 0.0
    naming = session.get("naming_token") if now - naming_at <= awaiting_timeout else None
    creating_at = session.get("creating_at")
    creating = creating_at is not None and now - creating_at <= CREATING_GRACE

    if naming:
        state = CreateState.EXTRA if sent_at <= naming_at else CreateState.NAMING
    elif creating:
        state = CreateState.EXTRA
    elif not session.get("awaiting"):
        state = CreateState.IDLE
    elif now - session["updated_at"] > awaiting_timeout:
        state = CreateState.EXPIRED
    else:
        _upsert(
            tx, user_id, awaiting=0, last_group=group, group_accepted=1, creating_at=now, extra=0
        )
        return Turn(CreateState.READY, draft)

    keeps_group = group and not creating
    changes: dict[str, Any] = {"last_group": group, "group_accepted": 0} if keeps_group else {}
    if state is CreateState.EXTRA and not naming:
        changes["extra"] = 1
    if state is CreateState.EXPIRED:
        changes["awaiting"] = 0
    if changes:
        _upsert(tx, user_id, **changes)
    return Turn(state, draft, naming)


def _upsert(tx: sqlite3.Connection, user_id: int, **values: Any) -> None:
    values["updated_at"] = time.time()
    columns = ", ".join(values)
    placeholders = ", ".join("?" * len(values))
    updates = ", ".join(f"{name} = excluded.{name}" for name in values)
    tx.execute(
        f"INSERT INTO sessions (user_id, {columns}) VALUES (?, {placeholders}) "
        f"ON CONFLICT(user_id) DO UPDATE SET {updates}",
        (user_id, *values.values()),
    )
