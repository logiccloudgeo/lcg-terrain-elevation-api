"""Environment-based application configuration."""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from functools import lru_cache


def _positive_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value < 1:
        raise ValueError(f"{name} must be at least 1")
    return value


def _non_negative_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value < 0:
        raise ValueError(f"{name} must be at least 0")
    return value


def _positive_float(name: str, default: float) -> float:
    value = float(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be greater than 0")
    return value


def _networks(name: str) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    entries = [entry.strip() for entry in os.getenv(name, "").split(",") if entry.strip()]
    try:
        return tuple(ipaddress.ip_network(entry) for entry in entries)
    except ValueError as exc:
        raise ValueError(f"{name} must list IP addresses or networks: {exc}") from exc


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings read from environment variables."""

    provider: str
    source: str
    max_batch_size: int
    max_request_body_bytes: int
    upstream_timeout_seconds: float
    upstream_max_concurrency: int
    upstream_max_attempts: int
    upstream_queue_timeout_seconds: float
    point_requests_per_minute: int
    batch_requests_per_minute: int
    service_requests_per_minute: int
    service_client_networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]
    trusted_proxy_count: int

    @classmethod
    def from_environment(cls) -> Settings:
        provider = os.getenv("ELEVATION_PROVIDER", "py3dep").strip().lower()
        source = os.getenv("ELEVATION_SOURCE", "tep").strip().lower()
        if provider != "py3dep":
            raise ValueError("ELEVATION_PROVIDER currently supports only 'py3dep'")
        if source not in {"tep", "tnm"}:
            raise ValueError("ELEVATION_SOURCE must be 'tep' or 'tnm'")
        return cls(
            provider=provider,
            source=source,
            max_batch_size=_positive_int("MAX_BATCH_SIZE", 500),
            max_request_body_bytes=_positive_int("MAX_REQUEST_BODY_BYTES", 1_000_000),
            upstream_timeout_seconds=_positive_float("UPSTREAM_TIMEOUT_SECONDS", 60.0),
            upstream_max_concurrency=_positive_int("UPSTREAM_MAX_CONCURRENCY", 2),
            upstream_max_attempts=_positive_int("UPSTREAM_MAX_ATTEMPTS", 3),
            upstream_queue_timeout_seconds=_positive_float("UPSTREAM_QUEUE_TIMEOUT_SECONDS", 30.0),
            point_requests_per_minute=_positive_int("POINT_REQUESTS_PER_MINUTE", 60),
            batch_requests_per_minute=_positive_int("BATCH_REQUESTS_PER_MINUTE", 30),
            service_requests_per_minute=_positive_int("SERVICE_REQUESTS_PER_MINUTE", 600),
            service_client_networks=_networks("SERVICE_CLIENT_ADDRESSES"),
            trusted_proxy_count=_non_negative_int("TRUSTED_PROXY_COUNT", 0),
        )


@lru_cache
def get_settings() -> Settings:
    """Return one validated Settings instance per process."""

    return Settings.from_environment()
