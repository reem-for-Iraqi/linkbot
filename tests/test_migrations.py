import asyncio
import sqlite3
import stat

import pytest

from linkbot.models import Draft, LinkMode
from linkbot.storage import Database, LinkRepository, SessionRepository
from linkbot.storage.migrations import SCHEMA_VERSION, SchemaTooNew

PRE_V5 = """
CREATE TABLE links (
    id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT NOT NULL UNIQUE, owner_id INTEGER NOT NULL,
    content_type TEXT NOT NULL, file_id TEXT, text TEXT, entities TEXT,
    is_active INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL
);
CREATE TABLE pending_deletions (
    chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, delete_at REAL NOT NULL,
    PRIMARY KEY (chat_id, message_id)
);
CREATE TABLE sessions (
    user_id INTEGER PRIMARY KEY, awaiting INTEGER NOT NULL DEFAULT 0, last_group TEXT,
    updated_at REAL NOT NULL
);
"""

V5 = """
CREATE TABLE links (
    id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT NOT NULL UNIQUE, owner_id INTEGER NOT NULL,
    content_type TEXT NOT NULL, file_id TEXT, text TEXT, entities TEXT, meta TEXT,
    is_active INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL, disabled_at REAL
);
CREATE TABLE pending_deletions (
    chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, delete_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, message_id)
);
CREATE TABLE sessions (
    user_id INTEGER PRIMARY KEY, awaiting INTEGER NOT NULL DEFAULT 0, last_group TEXT,
    updated_at REAL NOT NULL, panel_chat_id INTEGER, panel_message_id INTEGER
);
CREATE INDEX idx_links_owner ON links (owner_id, is_active);
CREATE INDEX idx_links_owner_created ON links (owner_id, is_active, created_at DESC);
CREATE INDEX idx_links_created ON links (owner_id, created_at);
CREATE INDEX idx_links_active_created ON links (is_active, created_at);
CREATE INDEX idx_links_disabled ON links (is_active, disabled_at);
CREATE INDEX idx_pending_delete_at ON pending_deletions (delete_at);
CREATE INDEX idx_pending_created_at ON pending_deletions (created_at);
CREATE INDEX idx_sessions_updated ON sessions (awaiting, updated_at);
PRAGMA user_version = 5;
"""

V6 = (
    V5.replace("PRAGMA user_version = 5;", "")
    + """
ALTER TABLE links ADD COLUMN mode TEXT NOT NULL DEFAULT 'permanent';
ALTER TABLE links ADD COLUMN consumed_at REAL;
ALTER TABLE sessions ADD COLUMN create_mode TEXT;
CREATE INDEX idx_links_once_inactive ON links (mode, is_active, disabled_at);
PRAGMA user_version = 6;
"""
)

V7 = (
    V6.replace("PRAGMA user_version = 6;", "")
    + """
ALTER TABLE sessions ADD COLUMN group_accepted INTEGER NOT NULL DEFAULT 0;
DROP INDEX idx_links_owner;
DROP INDEX idx_links_once_inactive;
PRAGMA user_version = 7;
"""
)

V8 = (
    V7.replace("PRAGMA user_version = 7;", "")
    + """
DROP INDEX idx_links_active_created;
CREATE TABLE creations (owner_id INTEGER NOT NULL, created_at REAL NOT NULL);
CREATE INDEX idx_creations_owner ON creations (owner_id, created_at);
CREATE INDEX idx_creations_created ON creations (created_at);
PRAGMA user_version = 8;
"""
)

V9 = (
    V8.replace("PRAGMA user_version = 8;", "")
    + """
ALTER TABLE links ADD COLUMN muted INTEGER NOT NULL DEFAULT 0;
PRAGMA user_version = 9;
"""
)

V10 = (
    V9.replace("PRAGMA user_version = 9;", "")
    + """
ALTER TABLE links ADD COLUMN protected INTEGER;
ALTER TABLE sessions ADD COLUMN create_protected INTEGER;
PRAGMA user_version = 10;
"""
)

SAMPLE_ROWS = """
INSERT INTO links (token, owner_id, content_type, text, created_at)
    VALUES ('activeToken1', 7, 'text', 'keep me', CAST(strftime('%s', 'now') AS REAL));
INSERT INTO links (token, owner_id, content_type, text, is_active, created_at)
    VALUES ('disabledTok1', 7, 'text', 'forget me', 0, 1000);
INSERT INTO pending_deletions (chat_id, message_id, delete_at) VALUES (1, 2, 1500);
"""

BEFORE_V8 = {"pre-v5": PRE_V5, "v5": V5, "v6": V6, "v7": V7}
HISTORY = BEFORE_V8 | {"v8": V8, "v9": V9, "v10": V10}


def shape(conn: sqlite3.Connection) -> dict[str, object]:
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]
    columns = {
        table: sorted(tuple(row[1:]) for row in conn.execute(f"PRAGMA table_info({table})"))
        for table in tables
    }
    indexes = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL"
        )
    }
    return {"columns": columns, "indexes": indexes}


def open_and_close(path) -> None:
    db = Database(path)
    db.open()
    db.close()


@pytest.fixture
def fresh_shape(tmp_path, raw_sqlite):
    path = tmp_path / "fresh.db"
    open_and_close(path)
    return shape(raw_sqlite(path))


@pytest.mark.parametrize("version", HISTORY)
def test_every_old_schema_ends_up_identical_to_a_fresh_one(
    tmp_path, raw_sqlite, fresh_shape, version
):
    path = tmp_path / f"{version}.db"
    conn = raw_sqlite(path)
    conn.executescript(HISTORY[version] + SAMPLE_ROWS)
    conn.close()

    open_and_close(path)

    upgraded = raw_sqlite(path)
    assert upgraded.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert shape(upgraded) == fresh_shape


@pytest.mark.parametrize("version", BEFORE_V8)
def test_upgrades_keep_active_data_and_wipe_disabled_content(tmp_path, raw_sqlite, version):
    path = tmp_path / f"{version}.db"
    conn = raw_sqlite(path)
    conn.executescript(BEFORE_V8[version] + SAMPLE_ROWS)
    conn.close()

    open_and_close(path)

    upgraded = raw_sqlite(path)
    texts = dict(upgraded.execute("SELECT token, text FROM links").fetchall())
    assert texts == {"activeToken1": "keep me", "disabledTok1": None}
    modes = {row[0] for row in upgraded.execute("SELECT mode FROM links")}
    assert modes == {"permanent"}
    assert upgraded.execute("SELECT owner_id FROM creations").fetchall() == [(7,)]
    pending = upgraded.execute("SELECT chat_id, message_id FROM pending_deletions").fetchall()
    assert pending == [(1, 2)]
    assert b"forget me" not in path.read_bytes()


def test_existing_links_keep_their_notices_after_the_upgrade(tmp_path, raw_sqlite):
    path = tmp_path / "v8.db"
    conn = raw_sqlite(path)
    conn.executescript(V8 + SAMPLE_ROWS)
    conn.close()

    open_and_close(path)

    upgraded = raw_sqlite(path)
    assert upgraded.execute("SELECT DISTINCT muted FROM links").fetchall() == [(0,)]


@pytest.mark.parametrize("default", [True, False])
async def test_links_made_before_the_lock_keep_the_global_setting(tmp_path, raw_sqlite, default):
    path = tmp_path / "v9.db"
    conn = raw_sqlite(path)
    conn.executescript(
        V9
        + "INSERT INTO links (token, owner_id, content_type, text, created_at) "
        + "VALUES ('old', 7, 'text', 'kept', 1);"
        + "INSERT INTO sessions (user_id, awaiting, create_mode, updated_at) "
        + "VALUES (7, 1, 'once', strftime('%s','now'));"
    )
    conn.close()

    db = Database(path)
    db.open()
    try:
        link = await LinkRepository(db, protect_by_default=default).get_active("old")
        assert link is not None and link.protected is default
        sessions = SessionRepository(db, awaiting_timeout=3600, protect_by_default=default)
        turn = await sessions.begin_create(7, None, 0)
        assert turn.draft == Draft(LinkMode.ONCE, default)
    finally:
        db.close()


def test_reopening_does_not_repeat_one_off_steps(tmp_path, raw_sqlite):
    path = tmp_path / "bot.db"
    open_and_close(path)
    conn = raw_sqlite(path)
    conn.execute(
        "INSERT INTO links (token, owner_id, content_type, text, created_at) "
        "VALUES ('recentToken1', 1, 'text', 'x', CAST(strftime('%s', 'now') AS REAL))"
    )
    conn.commit()

    open_and_close(path)
    open_and_close(path)

    assert conn.execute("SELECT COUNT(*) FROM creations").fetchone()[0] == 0


def test_newer_schema_is_refused(tmp_path, raw_sqlite):
    path = tmp_path / "future.db"
    conn = raw_sqlite(path)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    conn.close()

    db = Database(path)
    with pytest.raises(SchemaTooNew):
        db.open()
    with pytest.raises(RuntimeError, match="not open"):
        asyncio.run(db.fetch_all("SELECT 1"))


def test_fresh_database_uses_wal(tmp_path, raw_sqlite):
    path = tmp_path / "bot.db"
    open_and_close(path)
    assert raw_sqlite(path).execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_missing_data_directory_is_created(tmp_path):
    path = tmp_path / "data" / "nested" / "bot.db"
    open_and_close(path)
    assert path.exists()


def test_existing_world_readable_database_is_locked_down(tmp_path):
    path = tmp_path / "bot.db"
    open_and_close(path)
    path.chmod(0o644)
    open_and_close(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
