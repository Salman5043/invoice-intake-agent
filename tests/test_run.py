
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from urllib.error import URLError


# Add the project root so the root-level run.py can be imported.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import run


def test_api_is_healthy_returns_true_for_http_200(monkeypatch):
    response = MagicMock()
    response.__enter__.return_value.status = 200

    monkeypatch.setattr(run, "urlopen", lambda *args, **kwargs: response)

    assert run.api_is_healthy() is True


def test_api_is_healthy_returns_false_when_unavailable(monkeypatch):
    def raise_connection_error(*args, **kwargs):
        raise URLError("Connection refused")

    monkeypatch.setattr(run, "urlopen", raise_connection_error)

    assert run.api_is_healthy() is False


def test_stop_process_terminates_running_process():
    process = MagicMock()
    process.poll.return_value = None

    run.stop_process(process)

    process.terminate.assert_called_once()
    process.wait.assert_called_once_with(timeout=5)
    process.kill.assert_not_called()


def test_stop_process_kills_process_after_timeout():
    process = MagicMock()
    process.poll.return_value = None
    process.wait.side_effect = [
        subprocess.TimeoutExpired(cmd="accounting_api.py", timeout=5),
        None,
    ]

    run.stop_process(process)

    process.terminate.assert_called_once()
    process.kill.assert_called_once()
    assert process.wait.call_count == 2


def test_stop_process_does_nothing_if_already_stopped():
    process = MagicMock()
    process.poll.return_value = 0

    run.stop_process(process)

    process.terminate.assert_not_called()
    process.wait.assert_not_called()


def test_start_api_reuses_existing_healthy_api(monkeypatch):
    monkeypatch.setattr(run, "api_is_healthy", lambda: True)

    def unexpected_popen(*args, **kwargs):
        pytest.fail("A new API process should not be started")

    monkeypatch.setattr(run.subprocess, "Popen", unexpected_popen)

    assert run.start_api() is None


def test_start_api_starts_process_and_waits_for_health(monkeypatch):
    process = MagicMock()
    process.poll.return_value = None

    health_checks = iter([False, True])

    monkeypatch.setattr(
        run,
        "api_is_healthy",
        lambda: next(health_checks),
    )
    monkeypatch.setattr(
        run.subprocess,
        "Popen",
        lambda *args, **kwargs: process,
    )
    monkeypatch.setattr(run.time, "sleep", lambda _: None)

    result = run.start_api()

    assert result is process
    process.terminate.assert_not_called()
