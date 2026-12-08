import os
import sqlite3

import pytest

from linkbot.config import Settings
from linkbot.storage import Database, LinkRepository, PendingRepository, SessionRepository
from tests.fakes import TEST_TOKEN, FakeJobQueue

os.environ["PTB_TIMEDELTA"] = "1"


@pytest.fixture
def settings() -> Settings:
    return Settings(bot_token=TEST_TOKEN, sweep_pause=0, album_wait=0.05)


@pytest.fixture
def db():
    database = Database(":memory:")
    database.open()
    yield database
    database.close()


@pytest.fixture
def link_repo(db: Database) -> LinkRepository:
    return LinkRepository(db)


@pytest.fixture
def pending_repo(db: Database) -> PendingRepository:
    return PendingRepository(db)


@pytest.fixture
def session_repo(db: Database) -> SessionRepository:
    return SessionRepository(db, awaiting_timeout=3600)


@pytest.fixture
def job_queue() -> FakeJobQueue:
    return FakeJobQueue()


@pytest.fixture
def raw_sqlite():
    opened: list[sqlite3.Connection] = []

    def connect(path) -> sqlite3.Connection:
        conn = sqlite3.connect(path)
        opened.append(conn)
        return conn

    yield connect
    for conn in opened:
        conn.close()
