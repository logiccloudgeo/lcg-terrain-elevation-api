from __future__ import annotations

import ipaddress
import json
import logging
import re
from collections.abc import Iterator
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from app import rate_limit
from app.client_address import client_address, rate_limit_key
from app.config import Settings
from app.dependencies import get_elevation_service
from app.main import app, rate_limiters
from app.providers.base import ProviderTimeoutError
from app.rate_limit import RateLimiter, RateLimitMiddleware
from app.request_log import JsonFormatter
from app.service import ElevationService
from tests.fakes import FakeProvider
from tests.test_hardening_api import RaisingProvider, points

POINT_URL = "/v1/point?latitude=30.4383&longitude=-84.2807"


def use_provider(provider: FakeProvider) -> None:
    app.dependency_overrides[get_elevation_service] = lambda: ElevationService(provider)


@pytest.fixture
def client() -> Iterator[TestClient]:
    use_provider(FakeProvider([1.0] * 500))
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


# Client address


def scope_with(*forwarded: str) -> dict[str, object]:
    return {
        "client": ("10.0.0.9", 1234),
        "headers": [(b"x-forwarded-for", value.encode()) for value in forwarded],
    }


@pytest.mark.parametrize(
    ("forwarded", "proxies", "expected"),
    [
        (["203.0.113.7:5123"], 1, "203.0.113.7"),
        (["6.6.6.6, 203.0.113.7:5123"], 1, "203.0.113.7"),
        (["6.6.6.6", "203.0.113.7"], 1, "203.0.113.7"),
        (["6.6.6.6, 203.0.113.7, 10.1.1.1"], 2, "203.0.113.7"),
        (["[2001:db8::1]:443"], 1, "2001:db8::1"),
        (["2001:db8::1"], 1, "2001:db8::1"),
        (["not-an-address"], 1, "unknown"),
        (["6.6.6.6"], 0, "10.0.0.9"),
        ([], 1, "10.0.0.9"),
    ],
)
def test_client_address_ignores_forged_entries(
    forwarded: list[str], proxies: int, expected: str
) -> None:
    assert client_address(scope_with(*forwarded), proxies) == expected


def test_ipv6_clients_share_a_limit_per_network() -> None:
    assert rate_limit_key("2001:db8::1") == rate_limit_key("2001:db8::ffff")
    assert rate_limit_key("2001:db8::1") != rate_limit_key("2001:db8:0:1::1")
    assert rate_limit_key("::ffff:203.0.113.7") == "203.0.113.7"


# Rate limits


def test_limiter_refills_over_time() -> None:
    now = [0.0]
    limiter = RateLimiter(2, clock=lambda: now[0])

    assert [limiter.retry_after("a") for _ in range(3)] == [0, 0, 30]
    assert limiter.retry_after("b") == 0
    now[0] = 30.0
    assert [limiter.retry_after("a") for _ in range(2)] == [0, 30]


def test_limiter_memory_is_bounded(monkeypatch) -> None:
    monkeypatch.setattr(rate_limit, "MAX_TRACKED_CLIENTS", 3)
    limiter = RateLimiter(1)
    for index in range(10):
        limiter.retry_after(str(index))

    assert len(limiter._buckets) == 3


def test_requests_over_the_limit_return_429(client: TestClient) -> None:
    limit = rate_limiters["/v1/batch"].per_minute
    body = {"points": points(1)}
    statuses = [client.post("/v1/batch", json=body).status_code for _ in range(limit)]
    blocked = client.post("/v1/batch", json=body)

    assert statuses == [200] * limit
    assert blocked.status_code == 429
    assert blocked.json()["detail"]["code"] == "rate_limited"
    assert int(blocked.headers["retry-after"]) >= 1
    assert "content-security-policy" in blocked.headers
    assert client.get(POINT_URL).status_code == 200
    assert client.get("/health").status_code == 200


async def ok(scope, receive, send) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b""})


def limited_client(*service_networks: str) -> TestClient:
    return TestClient(
        RateLimitMiddleware(
            ok,
            {"/v1/point": RateLimiter(1)},
            trusted_proxy_count=1,
            service_limiter=RateLimiter(3),
            service_networks=[ipaddress.ip_network(entry) for entry in service_networks],
        )
    )


def test_forged_header_does_not_reset_the_limit() -> None:
    client = limited_client()
    statuses = [
        client.get(
            "/v1/point", headers={"X-Forwarded-For": f"6.6.6.{index}, 203.0.113.7:99"}
        ).status_code
        for index in range(3)
    ]

    assert statuses == [200, 429, 429]


@pytest.mark.parametrize(
    ("forwarded", "expected"),
    [
        ("198.51.100.4:5123", [200, 200, 200, 429]),
        ("::ffff:198.51.100.4", [200, 200, 200, 429]),
        ("203.0.113.7:99", [200, 429, 429, 429]),
        ("198.51.100.4, 203.0.113.7:99", [200, 429, 429, 429]),
    ],
)
def test_service_clients_have_their_own_limit(forwarded: str, expected: list[int]) -> None:
    client = limited_client("198.51.100.4/32")
    headers = {"X-Forwarded-For": forwarded}

    assert [client.get("/v1/point", headers=headers).status_code for _ in expected] == expected


# Security headers


@pytest.mark.parametrize("path", ["/", "/elevation/demo", "/docs", "/v1/point", "/missing"])
def test_every_response_has_security_headers(client: TestClient, path: str) -> None:
    headers = client.get(path).headers

    assert "frame-ancestors 'self'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["strict-transport-security"].startswith("max-age=")
    assert headers["referrer-policy"] == "strict-origin-when-cross-origin"


@pytest.mark.parametrize("path", ["/", "/elevation/demo", "/docs", "/redoc"])
def test_no_page_allows_inline_scripts(client: TestClient, path: str) -> None:
    policy = client.get(path).headers["content-security-policy"]
    script_rule = next(rule for rule in policy.split("; ") if rule.startswith("script-src"))

    assert "unsafe-inline" not in script_rule


@pytest.mark.parametrize(("path", "count"), [("/elevation/demo", 2), ("/docs", 2), ("/redoc", 1)])
def test_cdn_assets_have_integrity_hashes(client: TestClient, path: str, count: int) -> None:
    page = client.get(path).text
    tags = [
        tag
        for tag, url in re.findall(r'(<(?:script|link)[^>]*?(?:src|href)="([^"]+)"[^>]*>)', page)
        if urlsplit(url).hostname in {"unpkg.com", "cdn.jsdelivr.net"}
    ]

    assert len(tags) == count
    assert all('integrity="sha384-' in tag and 'crossorigin="anonymous"' in tag for tag in tags)


# Logging


def log_entries(caplog) -> list[dict[str, object]]:
    return [json.loads(JsonFormatter().format(record)) for record in caplog.records]


def test_request_log_omits_coordinates(client: TestClient, caplog) -> None:
    caplog.set_level(logging.INFO, logger="app")
    response = client.get(POINT_URL)
    entry = log_entries(caplog)[-1]

    assert entry["event"] == "request"
    assert entry["path"] == "/v1/point"
    assert entry["status"] == 200
    assert entry["point_count"] == 1
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["x-request-id"])
    assert "30.4383" not in json.dumps(entry)


def test_provider_failure_is_logged(client: TestClient, caplog) -> None:
    use_provider(RaisingProvider(ProviderTimeoutError("slow")))
    client.get(POINT_URL)
    failure, request = log_entries(caplog)[-2:]

    assert failure["event"] == "elevation_failure"
    assert failure["error"] == "ProviderTimeoutError"
    assert request["status"] == 504


def test_unexpected_error_is_logged_as_500(caplog) -> None:
    use_provider(RaisingProvider(KeyError("bug")))
    TestClient(app, raise_server_exceptions=False).get(POINT_URL)
    app.dependency_overrides.clear()

    assert log_entries(caplog)[-1]["status"] == 500


def test_healthy_checks_are_not_logged(client: TestClient, caplog) -> None:
    caplog.set_level(logging.INFO, logger="app")
    client.get("/health")

    assert [entry for entry in log_entries(caplog) if entry["event"] == "request"] == []


# Settings


def test_negative_proxy_count_is_rejected(monkeypatch) -> None:
    monkeypatch.setenv("TRUSTED_PROXY_COUNT", "-1")
    with pytest.raises(ValueError, match="TRUSTED_PROXY_COUNT"):
        Settings.from_environment()


def test_service_addresses_are_read_from_a_list(monkeypatch) -> None:
    monkeypatch.setenv("SERVICE_CLIENT_ADDRESSES", "198.51.100.4, 203.0.113.0/28,")
    networks = Settings.from_environment().service_client_networks

    assert [str(network) for network in networks] == ["198.51.100.4/32", "203.0.113.0/28"]


def test_invalid_service_address_is_rejected(monkeypatch) -> None:
    monkeypatch.setenv("SERVICE_CLIENT_ADDRESSES", "subsurface.example")
    with pytest.raises(ValueError, match="SERVICE_CLIENT_ADDRESSES"):
        Settings.from_environment()
