from __future__ import annotations

import json
from collections.abc import Iterator, Sequence

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_elevation_service
from app.main import app
from app.providers import Coordinate
from app.providers.base import (
    ElevationProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.service import ElevationService
from tests.fakes import FakeProvider

# Fakes and helpers


class RaisingProvider(FakeProvider):
    def __init__(self, error: Exception) -> None:
        super().__init__([])
        self.error = error

    async def get_elevations(self, coordinates: Sequence[Coordinate]) -> list[float | None]:
        self.calls.append(list(coordinates))
        raise self.error


class ShortProvider(FakeProvider):
    async def get_elevations(self, coordinates: Sequence[Coordinate]) -> list[float | None]:
        self.calls.append(list(coordinates))
        return [1.0] * (len(coordinates) - 1)


def client_for(provider: FakeProvider, max_batch_size: int = 500) -> TestClient:
    app.dependency_overrides[get_elevation_service] = lambda: ElevationService(
        provider,
        max_batch_size=max_batch_size,
    )
    return TestClient(app, raise_server_exceptions=False)


def points(count: int) -> list[dict[str, object]]:
    return [
        {"db_key": f"P-{index}", "latitude": 30.0, "longitude": -84.0} for index in range(count)
    ]


@pytest.fixture(autouse=True)
def clear_overrides() -> Iterator[None]:
    yield
    app.dependency_overrides.clear()


# Finding 13: provider count mismatch


def test_provider_count_mismatch_returns_502() -> None:
    with client_for(ShortProvider([])) as client:
        response = client.post("/v1/batch", json={"points": points(2)})

    assert response.status_code == 502


# Finding 8: chunked oversized body


def test_chunked_oversized_body_returns_413() -> None:
    body = json.dumps({"points": points(20_000)}).encode()
    assert len(body) > 1_000_000

    def chunks() -> Iterator[bytes]:
        for start in range(0, len(body), 65_536):
            yield body[start : start + 65_536]

    with client_for(FakeProvider([])) as client:
        response = client.post(
            "/v1/batch",
            content=chunks(),
            headers={"Content-Type": "application/json"},
        )

    assert "content-length" not in {name.lower() for name in response.request.headers}
    assert response.status_code == 413


# Finding 15: batch cap in the request model


def test_batch_limit_is_published_in_openapi() -> None:
    with client_for(FakeProvider([])) as client:
        schema = client.get("/openapi.json").json()

    request_schema = schema["components"]["schemas"]["BulkElevationRequest"]
    assert request_schema["properties"]["points"]["maxItems"] == 500


def test_oversized_batch_never_reaches_provider() -> None:
    provider = FakeProvider([1.0] * 501)
    with client_for(provider) as client:
        response = client.post("/v1/batch", json={"points": points(501)})

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "batch_too_large"
    assert response.json()["detail"]["maximum"] == 500
    assert provider.calls == []


# Finding 1: busy upstream tells clients when to retry


def test_busy_upstream_returns_503_with_retry_after() -> None:
    with client_for(RaisingProvider(ProviderUnavailableError("busy"))) as client:
        response = client.get("/v1/point", params={"latitude": 30.0, "longitude": -84.0})

    assert response.status_code == 503
    assert "retry-after" in response.headers


# Finding 3: error mapping


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (ProviderTimeoutError("slow"), 504),
        (ProviderUnavailableError("down"), 503),
        (ElevationProviderError("broken"), 502),
    ],
)
def test_upstream_errors_map_to_gateway_statuses(error: Exception, status: int) -> None:
    with client_for(RaisingProvider(error)) as client:
        response = client.post("/v1/batch", json={"points": points(1)})

    assert response.status_code == status
    assert int(response.headers["retry-after"]) >= 1


# Edge coordinates


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [
        (90.0, 180.0),
        (-90.0, -180.0),
        (0.0, 0.0),
        (-0.0, -0.0),
        (30.123456789012345, -84.98765432109876),
    ],
)
def test_boundary_coordinates_are_accepted(latitude: float, longitude: float) -> None:
    with client_for(FakeProvider([1.0])) as client:
        response = client.get("/v1/point", params={"latitude": latitude, "longitude": longitude})

    assert response.status_code == 200


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_non_finite_json_numbers_are_rejected(literal: str) -> None:
    body = '{"points": [{"db_key": "A", "latitude": LAT, "longitude": -84.0}]}'.replace(
        "LAT", literal
    )
    provider = FakeProvider([1.0])
    with client_for(provider) as client:
        response = client.post(
            "/v1/batch",
            content=body,
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 422
    assert provider.calls == []
