import asyncio
import logging

import pytest

from linkbot import __main__ as entry
from tests.fakes import TEST_TOKEN


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(entry.logging, "basicConfig", lambda **kwargs: None)
    telegram_logger = logging.getLogger("telegram")
    level = telegram_logger.level
    yield
    telegram_logger.setLevel(level)


@pytest.fixture
def no_dotenv(monkeypatch):
    monkeypatch.setattr(entry, "load_dotenv", lambda *args, **kwargs: None)


class FakeApp:
    def __init__(self) -> None:
        self.polled: list[str] | None = None

    def run_polling(self, allowed_updates):
        self.polled = allowed_updates
        asyncio.get_event_loop().close()


def test_missing_token_exits_with_a_clear_message(monkeypatch, no_dotenv):
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert "BOT_TOKEN" in str(exc.value)


def test_bad_setting_exits_before_anything_starts(monkeypatch, no_dotenv):
    built = []
    monkeypatch.setattr(entry, "build_application", built.append)
    monkeypatch.setenv("BOT_TOKEN", TEST_TOKEN)
    monkeypatch.setenv("DELETE_AFTER", "-1")
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert "DELETE_AFTER" in str(exc.value)
    assert built == []


def test_main_builds_and_polls(monkeypatch, no_dotenv):
    app = FakeApp()
    monkeypatch.setattr(entry, "build_application", lambda settings: app)
    monkeypatch.setenv("BOT_TOKEN", TEST_TOKEN)
    entry.main()
    assert app.polled == ["message", "callback_query"]


def test_dotenv_is_read_from_the_working_directory(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text(f"BOT_TOKEN={TEST_TOKEN}\nDELETE_AFTER=7\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    monkeypatch.delenv("DELETE_AFTER", raising=False)
    seen = {}

    def build(settings):
        seen["delete_after"] = settings.delete_after
        return FakeApp()

    monkeypatch.setattr(entry, "build_application", build)
    entry.main()
    assert seen["delete_after"] == 7


def test_debug_logging_never_reaches_the_telegram_library(monkeypatch, no_dotenv):
    monkeypatch.setattr(entry, "build_application", lambda settings: FakeApp())
    monkeypatch.setenv("BOT_TOKEN", TEST_TOKEN)
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    entry.main()
    assert logging.getLogger("telegram").level == logging.INFO
