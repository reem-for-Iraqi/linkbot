import sqlite3
import time

from linkbot.models import PendingDeletion
from linkbot.storage.database import Database


class PendingRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def add(self, chat_id: int, message_id: int, delete_at: float) -> None:
        await self._db.execute(
            "INSERT INTO pending_deletions (chat_id, message_id, delete_at, attempts, created_at) "
            "VALUES (?, ?, ?, 0, ?) "
            "ON CONFLICT(chat_id, message_id) DO UPDATE SET delete_at = excluded.delete_at",
            (chat_id, message_id, delete_at, time.time()),
        )

    async def remove(self, chat_id: int, message_id: int) -> None:
        await self._db.execute(
            "DELETE FROM pending_deletions WHERE chat_id = ? AND message_id = ?",
            (chat_id, message_id),
        )

    async def bump(self, chat_id: int, message_id: int, next_at: float) -> int | None:
        def work(tx: sqlite3.Connection) -> int | None:
            tx.execute(
                "UPDATE pending_deletions SET attempts = attempts + 1, delete_at = ? "
                "WHERE chat_id = ? AND message_id = ?",
                (next_at, chat_id, message_id),
            )
            row = tx.execute(
                "SELECT attempts FROM pending_deletions WHERE chat_id = ? AND message_id = ?",
                (chat_id, message_id),
            ).fetchone()
            return row[0] if row else None

        return await self._db.transact(work)

    async def earliest(self, limit: int) -> list[PendingDeletion]:
        rows = await self._db.fetch_all(
            "SELECT * FROM pending_deletions ORDER BY delete_at LIMIT ?", (limit,)
        )
        return [_to_pending(r) for r in rows]

    async def due_before(self, cutoff: float, limit: int) -> list[PendingDeletion]:
        rows = await self._db.fetch_all(
            "SELECT * FROM pending_deletions WHERE delete_at <= ? ORDER BY delete_at LIMIT ?",
            (cutoff, limit),
        )
        return [_to_pending(r) for r in rows]

    async def purge_exhausted(self, created_before: float, max_attempts: int) -> int:
        return await self._db.execute(
            "DELETE FROM pending_deletions WHERE created_at < ? OR attempts >= ?",
            (created_before, max_attempts),
        )


def _to_pending(row: sqlite3.Row) -> PendingDeletion:
    return PendingDeletion(
        chat_id=row["chat_id"],
        message_id=row["message_id"],
        delete_at=row["delete_at"],
        attempts=row["attempts"],
    )
