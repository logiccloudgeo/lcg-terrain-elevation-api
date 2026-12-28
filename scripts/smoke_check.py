"""Check a running service with /health and two real elevation points."""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

REQUEST_TIMEOUT_SECONDS = 70
MAX_WAIT_SECONDS = 30.0
FLORIDA_RANGE_METERS = (50.0, 75.0)
PAYLOAD = {
    "units": "meters",
    "points": [
        {"db_key": "FL-TALLAHASSEE", "latitude": 30.4383, "longitude": -84.2807},
        {"db_key": "FL-GULF-01", "latitude": 27.0, "longitude": -85.0},
    ],
}


def fetch(url: str, payload: dict[str, object] | None = None) -> dict[str, object]:
    body = json.dumps(payload).encode() if payload else None
    request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        return json.load(response)


def check(base_url: str) -> str:
    health = fetch(f"{base_url}/health")
    if health.get("status") != "ok":
        raise ValueError(f"unexpected health response: {health}")

    florida, gulf = fetch(f"{base_url}/v1/batch", PAYLOAD)["results"]
    low, high = FLORIDA_RANGE_METERS
    if florida["status"] != "success" or not low <= florida["elevation"] <= high:
        raise ValueError(f"unexpected Florida result: {florida}")
    if gulf["status"] != "no_data" or gulf["elevation"] is not None:
        raise ValueError(f"unexpected missing-data result: {gulf}")
    return f"Tallahassee {florida['elevation']:.2f} m, Gulf no_data"


def wait_seconds(error: Exception, default: float) -> float:
    headers = getattr(error, "headers", None)
    requested = headers.get("Retry-After", "") if headers else ""
    seconds = float(requested) if requested.isdigit() else 0.0
    return min(MAX_WAIT_SECONDS, max(default, seconds))


def passes(base_url: str, attempts: int, delay: float) -> bool:
    for attempt in range(1, attempts + 1):
        try:
            print(f"PASS {base_url}: {check(base_url)}", flush=True)
            return True
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"Attempt {attempt} of {attempts} failed for {base_url}: {error}", flush=True)
            if isinstance(error, urllib.error.HTTPError):
                error.close()
            if attempt < attempts:
                time.sleep(wait_seconds(error, delay))
    print(f"FAIL {base_url}", file=sys.stderr, flush=True)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_urls", nargs="+")
    parser.add_argument("--attempts", type=int, default=6)
    parser.add_argument("--delay", type=float, default=10.0)
    options = parser.parse_args()
    results = [
        passes(url.rstrip("/"), options.attempts, options.delay) for url in options.base_urls
    ]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
