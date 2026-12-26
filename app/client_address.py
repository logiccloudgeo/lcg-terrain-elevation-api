"""Client address lookup that ignores spoofed forwarding headers."""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence

from starlette.types import Scope

UNKNOWN_CLIENT = "unknown"
IPV6_CLIENT_PREFIX = 64


def client_address(scope: Scope, trusted_proxy_count: int) -> str:
    forwarded = _forwarded_entries(scope) if trusted_proxy_count else []
    if len(forwarded) >= trusted_proxy_count > 0:
        return _parse_address(forwarded[-trusted_proxy_count])
    client = scope.get("client")
    return str(client[0]) if client else UNKNOWN_CLIENT


def rate_limit_key(address: str) -> str:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address
    if parsed.version == 4:
        return address
    if parsed.ipv4_mapped is not None:
        return str(parsed.ipv4_mapped)
    return str(ipaddress.ip_network((parsed, IPV6_CLIENT_PREFIX), strict=False))


def is_in_networks(
    address: str,
    networks: Sequence[ipaddress.IPv4Network | ipaddress.IPv6Network],
) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    parsed = getattr(parsed, "ipv4_mapped", None) or parsed
    return any(parsed in network for network in networks)


def _forwarded_entries(scope: Scope) -> list[str]:
    values = [
        value.decode("latin-1")
        for name, value in scope.get("headers", [])
        if name == b"x-forwarded-for"
    ]
    return [entry.strip() for entry in ",".join(values).split(",") if entry.strip()]


def _parse_address(entry: str) -> str:
    if entry.startswith("["):
        host = entry[1:].partition("]")[0]
    elif entry.count(":") == 1:
        host = entry.partition(":")[0]
    else:
        host = entry
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return UNKNOWN_CLIENT
