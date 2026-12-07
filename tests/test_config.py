import dataclasses
import math

import pytest

from linkbot.config import ConfigError, Settings
from tests.fakes import TEST_TOKEN


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for item in dataclasses.fields(Settings):
        monkeypatch.delenv(item.name.upper(), raising=False)
    monkeypatch.setenv("BOT_TOKEN", TEST_TOKEN)


def test_token_is_required(monkeypatch):
    monkeypatch.delenv("BOT_TOKEN")
    with pytest.raises(ConfigError, match="BOT_TOKEN"):
        Settings.from_env()


def test_defaults():
    settings = Settings.from_env()
    assert settings.delete_after == 5
    assert settings.protect_content is False
    assert settings.timezone is None
    assert settings.log_level == "INFO"


def test_values_are_read(monkeypatch):
    monkeypatch.setenv("DELETE_AFTER", "8")
    monkeypatch.setenv("PROTECT_CONTENT", "Yes")
    monkeypatch.setenv("TIMEZONE", "Asia/Baghdad")
    monkeypatch.setenv("DB_PATH", "/tmp/other.db")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    settings = Settings.from_env()
    assert settings.delete_after == 8
    assert settings.protect_content is True
    assert str(settings.timezone) == "Asia/Baghdad"
    assert str(settings.db_path) == "/tmp/other.db"
    assert settings.log_level == "DEBUG"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DELETE_AFTER", "soon"),
        ("DELETE_AFTER", "0"),
        ("DELETE_AFTER", "-5"),
        ("DELETE_AFTER", "nan"),
        ("DELETE_AFTER", "inf"),
        ("DELETE_AFTER", "200000"),
        ("SWEEP_BATCH", "1.5"),
        ("MAX_LINKS_PER_USER", "-1"),
        ("DELIVERY_WINDOW", "0"),
        ("TOKEN_BYTES", "4"),
        ("LINKS_PAGE_SIZE", "500"),
        ("SEND_TIMEOUT", "1"),
        ("PROTECT_CONTENT", "ture"),
        ("LOG_LEVEL", "verbose"),
        ("TIMEZONE", "Mars/Olympus"),
        ("TIMEZONE", "../etc"),
        ("DELETE_BACKOFF_BASE", "600"),
        ("DEVELOPER_URL", "javascript:alert(1)"),
        ("DEVELOPER_URL", "https://"),
        ("BOT_TOKEN", "not-a-token"),
        ("DB_PATH", ":memory:"),
        ("SWEEP_INTERVAL", "1"),
        ("SWEEP_BATCH", "10000"),
        ("NOTICE_LIMIT", "-1"),
        ("NOTICE_WINDOW", "0"),
    ],
)
def test_bad_values_stop_startup_with_the_variable_name(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError, match=name):
        Settings.from_env()


def test_zero_disables_limits(monkeypatch):
    monkeypatch.setenv("MAX_LINKS_PER_USER", "0")
    monkeypatch.setenv("DELIVERY_LIMIT", "0")
    monkeypatch.setenv("NOTICE_LIMIT", "0")
    settings = Settings.from_env()
    assert settings.max_links_per_user == 0
    assert settings.delivery_limit == 0
    assert settings.notice_limit == 0


def test_settings_built_in_code_are_validated_too():
    with pytest.raises(ConfigError):
        Settings(bot_token=TEST_TOKEN, delete_after=math.inf)


def test_token_never_appears_in_repr():
    assert TEST_TOKEN not in repr(Settings.from_env())


@pytest.mark.parametrize(
    "values",
    [
        {"DELETE_AFTER": "7200", "PENDING_MAX_AGE": "60"},
        {"DELETE_MAX_RETRIES": "20", "PENDING_MAX_ATTEMPTS": "12"},
    ],
)
def test_settings_that_contradict_each_other_are_rejected(monkeypatch, values):
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError):
        Settings.from_env()


def test_every_setting_can_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("SWEEP_PAUSE", "0.5")
    monkeypatch.setenv("AWAITING_TIMEOUT", "120")
    monkeypatch.setenv("DEVELOPER_URL", "tg://resolve?domain=someone")
    settings = Settings.from_env()
    assert settings.sweep_pause == 0.5
    assert settings.awaiting_timeout == 120
    assert settings.developer_url.startswith("tg://")


def test_an_empty_developer_url_removes_the_contact_link(monkeypatch):
    monkeypatch.setenv("DEVELOPER_URL", "")
    assert Settings.from_env().developer_url is None


def test_an_unset_developer_url_keeps_the_default(monkeypatch):
    monkeypatch.delenv("DEVELOPER_URL", raising=False)
    assert Settings.from_env().developer_url == Settings.developer_url


def test_health_file_is_optional(monkeypatch, tmp_path):
    assert Settings.from_env().health_file is None
    monkeypatch.setenv("HEALTH_FILE", str(tmp_path / "beat"))
    assert Settings.from_env().health_file == tmp_path / "beat"


def test_open_notices_are_on_by_default_and_can_be_turned_off(monkeypatch):
    assert Settings.from_env().notify_opens is True
    monkeypatch.setenv("NOTIFY_OPENS", "false")
    assert Settings.from_env().notify_opens is False
