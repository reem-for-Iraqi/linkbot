import sqlite3
from collections.abc import Callable

SCHEMA_VERSION = 11

INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_links_owner_created "
    "ON links (owner_id, is_active, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_links_created ON links (owner_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_links_disabled ON links (is_active, disabled_at)",
    "CREATE INDEX IF NOT EXISTS idx_pending_delete_at ON pending_deletions (delete_at)",
    "CREATE INDEX IF NOT EXISTS idx_pending_created_at ON pending_deletions (created_at)",
    "CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions (awaiting, updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_creations_owner ON creations (owner_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_creations_created ON creations (created_at)",
)


class SchemaTooNew(Exception):
    pass


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise SchemaTooNew(
            f"database schema is version {version}, this build only knows {SCHEMA_VERSION}"
        )

    for target, step in STEPS:
        if version < target:
            step(conn)
            conn.execute(f"PRAGMA user_version = {target}")

    for statement in INDEXES:
        conn.execute(statement)


def _to_v5(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS links (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            token        TEXT    NOT NULL UNIQUE,
            owner_id     INTEGER NOT NULL,
            content_type TEXT    NOT NULL,
            file_id      TEXT,
            text         TEXT,
            entities     TEXT,
            is_active    INTEGER NOT NULL DEFAULT 1,
            created_at   REAL    NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pending_deletions (
            chat_id    INTEGER NOT NULL,
            message_id INTEGER NOT NULL,
            delete_at  REAL    NOT NULL,
            PRIMARY KEY (chat_id, message_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            user_id    INTEGER PRIMARY KEY,
            awaiting   INTEGER NOT NULL DEFAULT 0,
            last_group TEXT,
            updated_at REAL    NOT NULL
        )
        """
    )
    _add_column(conn, "links", "meta", "TEXT")
    _add_column(conn, "links", "disabled_at", "REAL")
    _add_column(conn, "pending_deletions", "attempts", "INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "pending_deletions", "created_at", "REAL NOT NULL DEFAULT 0")
    _add_column(conn, "sessions", "panel_chat_id", "INTEGER")
    _add_column(conn, "sessions", "panel_message_id", "INTEGER")
    conn.execute("UPDATE pending_deletions SET created_at = delete_at WHERE created_at = 0")


def _to_v6(conn: sqlite3.Connection) -> None:
    _add_column(conn, "links", "mode", "TEXT NOT NULL DEFAULT 'permanent'")
    _add_column(conn, "links", "consumed_at", "REAL")
    _add_column(conn, "sessions", "create_mode", "TEXT")


def _to_v7(conn: sqlite3.Connection) -> None:
    _add_column(conn, "sessions", "group_accepted", "INTEGER NOT NULL DEFAULT 0")
    conn.execute("DROP INDEX IF EXISTS idx_links_owner")
    conn.execute("DROP INDEX IF EXISTS idx_links_once_inactive")


def _to_v8(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS creations (
            owner_id   INTEGER NOT NULL,
            created_at REAL    NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO creations (owner_id, created_at) SELECT owner_id, created_at FROM links "
        "WHERE created_at >= CAST(strftime('%s', 'now') AS REAL) - 86400"
    )
    conn.execute(
        "UPDATE links SET disabled_at = COALESCE(disabled_at, created_at), "
        "file_id = NULL, text = NULL, entities = NULL, meta = NULL WHERE is_active = 0"
    )
    conn.execute("DROP INDEX IF EXISTS idx_links_active_created")


def _to_v9(conn: sqlite3.Connection) -> None:
    _add_column(conn, "links", "muted", "INTEGER NOT NULL DEFAULT 0")


def _to_v10(conn: sqlite3.Connection) -> None:
    _add_column(conn, "links", "protected", "INTEGER")
    _add_column(conn, "sessions", "create_protected", "INTEGER")


def _to_v11(conn: sqlite3.Connection) -> None:
    _add_column(conn, "links", "name", "TEXT")
    _add_column(conn, "links", "opens", "INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "sessions", "naming_token", "TEXT")
    _add_column(conn, "sessions", "naming_at", "REAL")
    _add_column(conn, "sessions", "creating_at", "REAL")
    _add_column(conn, "sessions", "extra", "INTEGER NOT NULL DEFAULT 0")


STEPS: tuple[tuple[int, Callable[[sqlite3.Connection], None]], ...] = (
    (5, _to_v5),
    (6, _to_v6),
    (7, _to_v7),
    (8, _to_v8),
    (9, _to_v9),
    (10, _to_v10),
    (11, _to_v11),
)


def _add_column(conn: sqlite3.Connection, table: str, name: str, definition: str) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if name not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
