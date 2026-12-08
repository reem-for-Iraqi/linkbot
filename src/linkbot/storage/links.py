import json
import logging
import sqlite3
import time
from collections.abc import Collection
from typing import Any

from linkbot.models import Content, ContentType, Link, LinkMode, LinkSummary
from linkbot.storage.database import Database

log = logging.getLogger(__name__)


class LinkRepository:
    def __init__(self, db: Database, protect_by_default: bool = False) -> None:
        self._db = db
        self._protect_by_default = protect_by_default

    async def insert(
        self,
        token: str,
        owner_id: int,
        content: Content,
        mode: LinkMode = LinkMode.PERMANENT,
        protected: bool = False,
    ) -> bool:
        now = time.time()

        def work(tx: sqlite3.Connection) -> None:
            tx.execute(
                "INSERT INTO links (token, owner_id, content_type, file_id, text, entities, meta, "
                "mode, protected, is_active, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
                (
                    token,
                    owner_id,
                    str(content.kind),
                    content.file_id,
                    content.text,
                    _dump(content.entities),
                    _dump(content.meta),
                    str(mode),
                    int(protected),
                    now,
                ),
            )
            tx.execute(
                "INSERT INTO creations (owner_id, created_at) VALUES (?, ?)", (owner_id, now)
            )

        try:
            await self._db.transact(work)
        except sqlite3.IntegrityError:
            return False
        return True

    async def get_active(self, token: str) -> Link | None:
        row = await self._db.fetch_one(
            "SELECT * FROM links WHERE token = ? AND is_active = 1", (token,)
        )
        return _to_link(row, self._protect_by_default) if row else None

    async def disable(self, token: str, owner_id: int) -> bool:
        now = time.time()

        def work(tx: sqlite3.Connection) -> bool:
            changed = tx.execute(
                f"UPDATE links SET is_active = 0, disabled_at = ?, {_WIPE} "
                "WHERE token = ? AND owner_id = ? AND is_active = 1",
                (now, token, owner_id),
            ).rowcount
            if changed:
                return True
            tx.execute(
                "UPDATE links SET disabled_at = ? WHERE token = ? AND owner_id = ? "
                "AND is_active = 0 AND consumed_at IS NOT NULL AND disabled_at = consumed_at",
                (now, token, owner_id),
            )
            return False

        disabled = await self._db.transact(work)
        await self._db.checkpoint()
        return disabled

    async def set_muted(self, token: str, owner_id: int, muted: bool) -> bool:
        changed = await self._db.execute(
            "UPDATE links SET muted = ? WHERE token = ? AND owner_id = ? AND is_active = 1",
            (int(muted), token, owner_id),
        )
        return changed > 0

    async def set_protected(self, token: str, owner_id: int, protected: bool) -> bool:
        changed = await self._db.execute(
            "UPDATE links SET protected = ? WHERE token = ? AND owner_id = ? AND is_active = 1",
            (int(protected), token, owner_id),
        )
        return changed > 0

    async def set_name(self, token: str, owner_id: int, name: str) -> bool:
        changed = await self._db.execute(
            "UPDATE links SET name = ? WHERE token = ? AND owner_id = ? AND is_active = 1",
            (name, token, owner_id),
        )
        return changed > 0

    async def record_open(self, token: str) -> None:
        await self._db.execute("UPDATE links SET opens = opens + 1 WHERE token = ?", (token,))

    async def claim(self, token: str) -> float | None:
        stamp = time.time()
        changed = await self._db.execute(
            "UPDATE links SET is_active = 0, disabled_at = ?, consumed_at = ? "
            "WHERE token = ? AND mode = ? AND is_active = 1",
            (stamp, stamp, token, str(LinkMode.ONCE)),
        )
        return stamp if changed else None

    async def release(self, token: str, stamp: float) -> bool:
        changed = await self._db.execute(
            "UPDATE links SET is_active = 1, disabled_at = NULL, consumed_at = NULL "
            f"WHERE token = ? AND is_active = 0 AND consumed_at = ? AND disabled_at = ? AND {_HAS}",
            (token, stamp, stamp),
        )
        return changed > 0

    async def wipe(self, token: str) -> None:
        await self._db.execute(
            f"UPDATE links SET {_WIPE} WHERE token = ? AND is_active = 0", (token,)
        )
        await self._db.checkpoint()

    async def wipe_inactive_before(self, cutoff: float, keep: Collection[str] = ()) -> int:
        spared = ", ".join("?" * len(keep))
        wiped = await self._db.execute(
            f"UPDATE links SET {_WIPE} WHERE is_active = 0 AND disabled_at < ? AND {_HAS}"
            + (f" AND token NOT IN ({spared})" if keep else ""),
            (cutoff, *keep),
        )
        if wiped:
            await self._db.checkpoint()
        return wiped

    async def was_consumed(self, token: str) -> bool:
        row = await self._db.fetch_one(
            "SELECT 1 FROM links WHERE token = ? AND consumed_at IS NOT NULL", (token,)
        )
        return row is not None

    async def exists_for_owner(self, token: str, owner_id: int) -> bool:
        row = await self._db.fetch_one(
            "SELECT 1 FROM links WHERE token = ? AND owner_id = ?", (token, owner_id)
        )
        return row is not None

    async def count_active(self, owner_id: int) -> int:
        row = await self._db.fetch_one(
            "SELECT COUNT(*) FROM links WHERE owner_id = ? AND is_active = 1", (owner_id,)
        )
        return row[0] if row else 0

    async def count_created_since(self, owner_id: int, since: float) -> int:
        row = await self._db.fetch_one(
            "SELECT COUNT(*) FROM creations WHERE owner_id = ? AND created_at >= ?",
            (owner_id, since),
        )
        return row[0] if row else 0

    async def list_active(self, owner_id: int, limit: int, offset: int) -> list[LinkSummary]:
        rows = await self._db.fetch_all(
            "SELECT token, content_type, created_at, mode, name FROM links "
            "WHERE owner_id = ? AND is_active = 1 "
            "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (owner_id, limit, offset),
        )
        return [
            LinkSummary(
                r["token"],
                ContentType(r["content_type"]),
                r["created_at"],
                LinkMode(r["mode"]),
                r["name"],
            )
            for r in rows
        ]

    async def delete_all_for_owner(self, owner_id: int) -> int:
        removed = await self._db.execute("DELETE FROM links WHERE owner_id = ?", (owner_id,))
        await self._db.checkpoint()
        return removed

    async def purge_disabled_before(self, cutoff: float) -> int:
        return await self._db.execute(
            "DELETE FROM links WHERE is_active = 0 AND COALESCE(disabled_at, created_at) < ?",
            (cutoff,),
        )

    async def purge_creations_before(self, cutoff: float) -> int:
        return await self._db.execute("DELETE FROM creations WHERE created_at < ?", (cutoff,))


_WIPE = "file_id = NULL, text = NULL, entities = NULL, meta = NULL, name = NULL"
_HAS = "(file_id IS NOT NULL OR text IS NOT NULL OR entities IS NOT NULL OR meta IS NOT NULL)"


def _dump(value: Any) -> str | None:
    return json.dumps(value, ensure_ascii=False) if value else None


def _load(raw: str | None, expected: type) -> Any:
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        log.warning("ignoring a stored value that is not valid JSON")
        return None
    return value if isinstance(value, expected) else None


def _to_link(row: sqlite3.Row, protect_by_default: bool) -> Link:
    content = Content(
        kind=ContentType(row["content_type"]),
        file_id=row["file_id"],
        text=row["text"],
        entities=_load(row["entities"], list),
        meta=_load(row["meta"], dict) or {},
    )
    return Link(
        token=row["token"],
        owner_id=row["owner_id"],
        content=content,
        created_at=row["created_at"],
        mode=LinkMode(row["mode"]),
        muted=bool(row["muted"]),
        protected=protect_by_default if row["protected"] is None else bool(row["protected"]),
        name=row["name"],
        opens=row["opens"],
    )
