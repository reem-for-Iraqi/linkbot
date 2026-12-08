import sqlite3
import time
from typing import Any

from linkbot.models import CreateState, Draft, LinkMode
from linkbot.storage.database import Database


class SessionRepository:
    def __init__(
        self, db: Database, awaiting_timeout: float, protect_by_default: bool = False
    ) -> None:
        self._db = db
        self._awaiting_timeout = awaiting_timeout
        self._protect_by_default = protect_by_default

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
                create_mode=str(mode),
                create_protected=int(protected),
                last_group=rejected_group,
                group_accepted=0,
            )
        )

    async def clear_awaiting(self, user_id: int) -> None:
        await self._db.transact(lambda tx: _upsert(tx, user_id, awaiting=0, naming_token=None))

    async def start_naming(self, user_id: int, token: str) -> None:
        await self._db.transact(lambda tx: _upsert(tx, user_id, naming_token=token))

    async def naming(self, user_id: int) -> str | None:
        row = await self._db.fetch_one(
            "SELECT naming_token FROM sessions WHERE user_id = ? AND updated_at >= ?",
            (user_id, time.time() - self._awaiting_timeout),
        )
        return row["naming_token"] if row else None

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

    async def begin_create(self, user_id: int, group: str | None) -> tuple[CreateState, Draft]:
        timeout, protect = self._awaiting_timeout, self._protect_by_default
        return await self._db.transact(
            lambda tx: _begin_create(tx, user_id, group, timeout, protect)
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
    awaiting_timeout: float,
    protect_by_default: bool,
) -> tuple[CreateState, Draft]:
    row = tx.execute(
        "SELECT awaiting, last_group, create_mode, create_protected, group_accepted, updated_at "
        "FROM sessions WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    mode = LinkMode.ONCE if row and row["create_mode"] == LinkMode.ONCE else LinkMode.PERMANENT
    stored = row["create_protected"] if row else None
    draft = Draft(mode, protect_by_default if stored is None else bool(stored))

    if row and group and group == row["last_group"]:
        state = CreateState.DUPLICATE if row["group_accepted"] else CreateState.IGNORED
        return state, draft

    fresh = row is not None and time.time() - row["updated_at"] <= awaiting_timeout
    if not (row and row["awaiting"] and fresh):
        if row and row["awaiting"]:
            _upsert(tx, user_id, awaiting=0)
        if group:
            _upsert(tx, user_id, last_group=group, group_accepted=0, naming_token=None)
        return CreateState.IDLE, draft

    _upsert(tx, user_id, awaiting=0, last_group=group, group_accepted=1)
    return CreateState.READY, draft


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
