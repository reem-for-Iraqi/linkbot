import asyncio
import logging
import os
import sqlite3
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar

from linkbot.storage.migrations import migrate

log = logging.getLogger(__name__)

T = TypeVar("T")
Params = Sequence[Any]


class Database:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None

    def open(self) -> None:
        in_memory = self.path == ":memory:"
        if not in_memory:
            Path(self.path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)

        conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn = conn
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA secure_delete=ON")
            with self._transaction() as tx:
                migrate(tx)
            self._checkpoint()
        except BaseException:
            self.close()
            raise

        if not in_memory:
            self._restrict_permissions()

    def close(self) -> None:
        with self._lock:
            if self._conn is None:
                return
            try:
                self._conn.close()
            except sqlite3.Error as exc:
                log.warning("database did not close cleanly: %s", exc)
            self._conn = None

    async def checkpoint(self) -> None:
        await asyncio.to_thread(self._checkpoint)

    async def fetch_all(self, sql: str, params: Params = ()) -> list[sqlite3.Row]:
        return await asyncio.to_thread(self._fetch_all, sql, params)

    async def fetch_one(self, sql: str, params: Params = ()) -> sqlite3.Row | None:
        rows = await self.fetch_all(sql, params)
        return rows[0] if rows else None

    async def execute(self, sql: str, params: Params = ()) -> int:
        return await self.transact(lambda tx: tx.execute(sql, params).rowcount)

    async def transact(self, work: Callable[[sqlite3.Connection], T]) -> T:
        return await asyncio.to_thread(self._run_in_transaction, work)

    def _checkpoint(self) -> None:
        with self._lock:
            self._connection().execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def _fetch_all(self, sql: str, params: Params) -> list[sqlite3.Row]:
        with self._lock:
            return self._connection().execute(sql, params).fetchall()

    def _run_in_transaction(self, work: Callable[[sqlite3.Connection], T]) -> T:
        with self._transaction() as tx:
            return work(tx)

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self._connection()
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        log.exception("rollback failed")
                raise

    def _connection(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("database is not open")
        return self._conn

    def _restrict_permissions(self) -> None:
        for path in (self.path, f"{self.path}-wal", f"{self.path}-shm"):
            if not os.path.exists(path):
                continue
            try:
                os.chmod(path, 0o600)
            except OSError as exc:
                log.warning("could not restrict permissions on %s: %s", path, exc)
