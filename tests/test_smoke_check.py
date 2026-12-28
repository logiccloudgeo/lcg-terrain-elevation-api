from __future__ import annotations

import io
import urllib.error
from email.message import Message

import pytest

from scripts import smoke_check

HEALTH = {"status": "ok"}
FLORIDA = {"status": "success", "elevation": 62.42}
GULF = {"status": "no_data", "elevation": None}


def http_error(status: int, retry_after: str) -> urllib.error.HTTPError:
    headers = Message()
    headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://api.test", status, "failed", headers, io.BytesIO())


def run(monkeypatch, responses: list[object], attempts: int = 2) -> tuple[bool, list[float]]:
    waits: list[float] = []

    def fetch(*_args) -> object:
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(smoke_check, "fetch", fetch)
    monkeypatch.setattr(smoke_check.time, "sleep", waits.append)
    return smoke_check.passes("https://api.test", attempts, 1.0), waits


def test_correct_results_pass(monkeypatch) -> None:
    assert run(monkeypatch, [HEALTH, {"results": [FLORIDA, GULF]}]) == (True, [])


def test_healthy_service_with_failing_elevations_fails(monkeypatch) -> None:
    responses = [HEALTH, http_error(502, "5"), HEALTH, http_error(502, "5")]

    assert run(monkeypatch, responses) == (False, [5.0])


def test_temporary_error_is_retried(monkeypatch) -> None:
    responses = [HEALTH, http_error(503, "9999"), HEALTH, {"results": [FLORIDA, GULF]}]

    assert run(monkeypatch, responses) == (True, [smoke_check.MAX_WAIT_SECONDS])


@pytest.mark.parametrize(
    "results",
    [
        [{"status": "success", "elevation": 205.0}, GULF],
        [FLORIDA, {"status": "success", "elevation": -999999.0}],
        [FLORIDA],
    ],
)
def test_wrong_results_fail(monkeypatch, results: list[dict[str, object]]) -> None:
    assert run(monkeypatch, [HEALTH, {"results": results}], attempts=1) == (False, [])
