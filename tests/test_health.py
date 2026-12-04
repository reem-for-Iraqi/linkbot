import os
import time

import pytest

from linkbot import health
from tests.fakes import TEST_TOKEN


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", TEST_TOKEN)


def test_fresh_heartbeat_is_healthy(monkeypatch, tmp_path):
    beat = tmp_path / "heartbeat"
    beat.write_text("1")
    monkeypatch.setenv("HEALTH_FILE", str(beat))
    health.main()


def test_old_heartbeat_is_unhealthy(monkeypatch, tmp_path):
    beat = tmp_path / "heartbeat"
    beat.write_text("1")
    old = time.time() - health.STALE_AFTER - 10
    os.utime(beat, (old, old))
    monkeypatch.setenv("HEALTH_FILE", str(beat))
    with pytest.raises(SystemExit, match="ago"):
        health.main()


def test_missing_heartbeat_is_unhealthy(monkeypatch, tmp_path):
    monkeypatch.setenv("HEALTH_FILE", str(tmp_path / "nothing"))
    with pytest.raises(SystemExit, match="no heartbeat"):
        health.main()


def test_health_needs_a_file(monkeypatch):
    monkeypatch.delenv("HEALTH_FILE", raising=False)
    with pytest.raises(SystemExit, match="HEALTH_FILE"):
        health.main()


def test_health_reports_bad_configuration(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "nonsense")
    with pytest.raises(SystemExit, match="configuration error"):
        health.main()
