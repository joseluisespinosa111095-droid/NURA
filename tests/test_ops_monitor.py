import logging
from unittest.mock import MagicMock

import pytest
from fastapi import BackgroundTasks

from core import operations
from routers import health


@pytest.mark.parametrize("used,level", [(699, "INFO"), (700, "WARNING"), (850, "ERROR")])
def test_storage_threshold_and_throttle(monkeypatch, caplog, used, level):
    factory = MagicMock()
    factory.return_value.__enter__.return_value.scalar.return_value = used
    monkeypatch.setattr(operations, "SessionLocal", factory)
    monkeypatch.setattr(operations, "_next_sample", 0)
    monkeypatch.setenv("NURA_STORAGE_BUDGET_BYTES", "1000")
    caplog.set_level(logging.INFO, logger=operations.logger.name)
    operations.sample_storage()
    operations.sample_storage()
    factory.assert_called_once()
    assert caplog.records[-1].levelname == level
    assert f"bytes={used}" in caplog.text


def test_storage_failure_is_private(monkeypatch, caplog):
    monkeypatch.setattr(operations, "_next_sample", 0)
    monkeypatch.setattr(operations, "SessionLocal", MagicMock(side_effect=RuntimeError("private")))
    operations.sample_storage()
    assert "unavailable" in caplog.text and "private" not in caplog.text


def test_storage_is_scheduled_only_in_production(monkeypatch):
    tasks = BackgroundTasks()
    for enabled in (False, True):
        monkeypatch.setattr(health, "IS_PRODUCTION", enabled)
        data = health.health_check(tasks, MagicMock())
        assert set(data) == {"status", "database", "version", "git_commit"}
        assert len(tasks.tasks) == int(enabled)
    assert tasks.tasks[0].func is operations.sample_storage


def test_only_log_server_errors(caplog):
    for status in (200, 404, 429, 503):
        operations.log_server_error(status)
    assert caplog.messages == ["nura_http_5xx status=503"]
