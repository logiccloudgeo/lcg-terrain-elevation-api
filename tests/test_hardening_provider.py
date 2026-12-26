from __future__ import annotations

import asyncio
import importlib
import sys
import threading
import time
from collections.abc import Callable, Sequence
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.providers import Coordinate, Py3DEPProvider
from app.providers.base import ElevationProviderError, ProviderBusyError, ProviderTimeoutError

POINT = [Coordinate(longitude=-84.28, latitude=30.44)]
PAIR = [
    Coordinate(longitude=-84.28, latitude=30.44),
    Coordinate(longitude=-85.0, latitude=27.0),
]


# Upstream double


class UpstreamDouble:
    def __init__(
        self,
        delay: float = 0.0,
        failures: Sequence[Exception] = (),
        values: Sequence[float] | None = None,
    ) -> None:
        self.delay = delay
        self.failures = list(failures)
        self.values = values
        self.calls = 0
        self.active = 0
        self.peak = 0
        self.lock = threading.Lock()

    def elevation_bycoords(self, coordinates, *, crs, source):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.peak = max(self.peak, self.active)
            failure = self.failures.pop(0) if self.failures else None
        try:
            if self.delay:
                time.sleep(self.delay)
            if failure is not None:
                raise failure
            if self.values is not None:
                return list(self.values)
            return [1.0] * len(coordinates)
        finally:
            with self.lock:
                self.active -= 1


@pytest.fixture
def upstream(monkeypatch) -> Callable[..., UpstreamDouble]:
    importlib.import_module("rasterio")

    def install(**kwargs) -> UpstreamDouble:
        double = UpstreamDouble(**kwargs)
        module = SimpleNamespace(elevation_bycoords=double.elevation_bycoords)
        monkeypatch.setitem(sys.modules, "py3dep", module)
        return double

    return install


# Finding 2: timeouts


def test_timed_out_call_is_not_retried_while_still_running(upstream) -> None:
    double = upstream(delay=1.0)
    provider = Py3DEPProvider(timeout_seconds=0.05, max_attempts=3)

    with pytest.raises(ProviderTimeoutError):
        asyncio.run(provider.get_elevations(POINT))

    assert double.peak == 1
    assert double.calls == 1


# Finding 1: bounded wait for an upstream slot


def test_waiting_for_upstream_slot_is_bounded(upstream) -> None:
    upstream(delay=0.5)
    provider = Py3DEPProvider(
        timeout_seconds=5,
        max_concurrency=1,
        queue_timeout_seconds=0.1,
    )

    async def scenario() -> float:
        first = asyncio.create_task(provider.get_elevations(POINT))
        await asyncio.sleep(0.05)
        started = time.perf_counter()
        with pytest.raises(ElevationProviderError):
            await provider.get_elevations(POINT)
        waited = time.perf_counter() - started
        await first
        return waited

    assert asyncio.run(scenario()) < 0.3


# Finding 3: retry policy


def test_deterministic_error_is_not_retried(upstream) -> None:
    double = upstream(failures=[ValueError("bad coordinate")] * 3)
    provider = Py3DEPProvider(max_attempts=3)

    with pytest.raises(ElevationProviderError):
        asyncio.run(provider.get_elevations(POINT))

    assert double.calls == 1


def test_transient_error_is_retried(upstream) -> None:
    double = upstream(failures=[ConnectionError("reset")])
    provider = Py3DEPProvider(max_attempts=3)

    assert asyncio.run(provider.get_elevations(POINT)) == [1.0]
    assert double.calls == 2


def test_mismatched_upstream_count_is_not_retried(upstream) -> None:
    double = upstream(values=[1.0])
    provider = Py3DEPProvider(max_attempts=3)

    with pytest.raises(ElevationProviderError):
        asyncio.run(provider.get_elevations(PAIR))

    assert double.calls == 1


# Finding 2: abandoned calls keep their slot


def test_timed_out_call_holds_its_slot_until_it_ends(upstream) -> None:
    double = upstream(delay=0.4)
    provider = Py3DEPProvider(
        timeout_seconds=0.05,
        max_concurrency=1,
        queue_timeout_seconds=0.1,
    )

    async def scenario() -> None:
        with pytest.raises(ProviderTimeoutError):
            await provider.get_elevations(POINT)
        with pytest.raises(ProviderBusyError):
            await provider.get_elevations(POINT)
        await asyncio.sleep(0.5)
        with pytest.raises(ProviderTimeoutError):
            await provider.get_elevations(POINT)

    asyncio.run(scenario())
    assert double.calls == 2
    assert double.peak == 1


# Finding 28: missing-data marker


@pytest.mark.parametrize("marker", [-999999.0, -9999.0, 3.4e38, float("nan"), float("inf")])
def test_missing_data_marker_becomes_no_data(upstream, marker: float) -> None:
    upstream(values=[62.4, marker])

    assert asyncio.run(Py3DEPProvider().get_elevations(PAIR)) == [62.4, None]


@pytest.mark.parametrize("elevation", [-86.0, 0.0, 6190.0])
def test_real_extremes_are_kept(upstream, elevation: float) -> None:
    upstream(values=[elevation])

    assert asyncio.run(Py3DEPProvider().get_elevations(POINT)) == [elevation]


@pytest.mark.parametrize("max_attempts", [1, 3])
def test_cached_failures_are_bypassed_until_a_call_succeeds(monkeypatch, max_attempts) -> None:
    rasterio_env = importlib.import_module("rasterio.env")
    outcomes: list[object] = [OSError("outage")] * max_attempts + [10.0, 10.0]
    bypassed: list[bool] = []

    def elevation_bycoords(*_args, **_kwargs) -> float:
        bypassed.append("CPL_VSIL_CURL_NON_CACHED" in rasterio_env.getenv())
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setitem(
        sys.modules, "py3dep", SimpleNamespace(elevation_bycoords=elevation_bycoords)
    )
    provider = Py3DEPProvider(max_attempts=max_attempts)
    points = [Coordinate(longitude=-84.0, latitude=30.0)]

    async def scenario() -> None:
        with pytest.raises(ElevationProviderError):
            await provider.get_elevations(points)
        await provider.get_elevations(points)
        await provider.get_elevations(points)

    asyncio.run(scenario())

    assert bypassed == [False] + [True] * max_attempts + [False]


# Overall time limit


def test_time_limit_covers_the_wait_for_a_slot(upstream) -> None:
    double = upstream(delay=0.6)
    provider = Py3DEPProvider(timeout_seconds=0.2, max_concurrency=1, queue_timeout_seconds=5)

    async def scenario() -> float:
        first = asyncio.create_task(provider.get_elevations(POINT))
        await asyncio.sleep(0.05)
        started = time.perf_counter()
        with pytest.raises(ProviderBusyError):
            await provider.get_elevations(POINT)
        waited = time.perf_counter() - started
        with pytest.raises(ProviderTimeoutError):
            await first
        return waited

    assert asyncio.run(scenario()) < 0.4
    assert double.calls == 1


def test_time_limit_covers_every_attempt(upstream) -> None:
    double = upstream(delay=0.3, failures=[ConnectionError("reset")] * 5)
    provider = Py3DEPProvider(timeout_seconds=0.7, max_attempts=5)

    async def scenario() -> float:
        started = time.perf_counter()
        with pytest.raises(ProviderTimeoutError):
            await provider.get_elevations(POINT)
        return time.perf_counter() - started

    assert asyncio.run(scenario()) < 0.9
    assert double.calls == 2


def test_network_timeout_never_exceeds_the_time_left(monkeypatch) -> None:
    rasterio_env = importlib.import_module("rasterio.env")
    timeouts: list[int] = []

    def elevation_bycoords(*_args, **_kwargs) -> float:
        timeouts.append(int(rasterio_env.getenv()["GDAL_HTTP_TIMEOUT"]))
        if len(timeouts) == 1:
            time.sleep(1.1)
            raise ConnectionError("reset")
        return 1.0

    monkeypatch.setitem(
        sys.modules, "py3dep", SimpleNamespace(elevation_bycoords=elevation_bycoords)
    )

    asyncio.run(Py3DEPProvider(timeout_seconds=3).get_elevations(POINT))

    assert timeouts == [3, 2]


# SECP fallback traffic


def test_nine_simultaneous_points_all_succeed(upstream) -> None:
    double = upstream(delay=0.05)
    settings = Settings.from_environment()
    provider = Py3DEPProvider(
        max_concurrency=settings.upstream_max_concurrency,
        queue_timeout_seconds=settings.upstream_queue_timeout_seconds / 100,
    )

    async def scenario() -> list[list[float | None]]:
        return await asyncio.gather(*(provider.get_elevations(POINT) for _ in range(9)))

    assert asyncio.run(scenario()) == [[1.0]] * 9
    assert double.peak == settings.upstream_max_concurrency


# Interleaved outage recovery


class ScriptedUpstream:
    def __init__(self, monkeypatch, outcomes: dict[float, list[object]]) -> None:
        self.getenv = importlib.import_module("rasterio.env").getenv
        self.outcomes = outcomes
        self.bypassed: dict[float, list[bool]] = {key: [] for key in outcomes}
        module = SimpleNamespace(elevation_bycoords=self.elevation_bycoords)
        monkeypatch.setitem(sys.modules, "py3dep", module)

    def elevation_bycoords(self, coordinates, **_kwargs) -> float:
        latitude = coordinates[0][1]
        self.bypassed[latitude].append("CPL_VSIL_CURL_NON_CACHED" in self.getenv())
        delay, outcome = self.outcomes[latitude].pop(0)
        time.sleep(delay)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def at(latitude: float) -> list[Coordinate]:
    return [Coordinate(longitude=-84.0, latitude=latitude)]


def test_other_success_keeps_bypass_for_a_retrying_request(monkeypatch) -> None:
    double = ScriptedUpstream(
        monkeypatch,
        {30.0: [(0, OSError("outage")), (0, OSError("outage")), (0, 5.0)], 31.0: [(0, 6.0)] * 2},
    )
    provider = Py3DEPProvider()

    async def scenario() -> list[float | None]:
        failing = asyncio.create_task(provider.get_elevations(at(30.0)))
        await asyncio.sleep(0.1)
        assert await provider.get_elevations(at(31.0)) == [6.0]
        await asyncio.sleep(0.3)
        assert await provider.get_elevations(at(31.0)) == [6.0]
        return await failing

    assert asyncio.run(scenario()) == [5.0]
    assert double.bypassed[30.0] == [False, True, True]


def test_success_that_started_before_a_failure_keeps_bypass_on(monkeypatch) -> None:
    double = ScriptedUpstream(
        monkeypatch,
        {30.0: [(0, OSError("outage"))], 31.0: [(0.2, 6.0)], 32.0: [(0, 7.0), (0, 7.0)]},
    )
    provider = Py3DEPProvider(max_attempts=1)

    async def scenario() -> None:
        slow_success = asyncio.create_task(provider.get_elevations(at(31.0)))
        await asyncio.sleep(0.05)
        with pytest.raises(ElevationProviderError):
            await provider.get_elevations(at(30.0))
        await slow_success
        await provider.get_elevations(at(32.0))
        await provider.get_elevations(at(32.0))

    asyncio.run(scenario())
    assert double.bypassed[32.0] == [True, False]


def test_failure_after_the_time_limit_turns_bypass_back_on(monkeypatch) -> None:
    double = ScriptedUpstream(
        monkeypatch,
        {30.0: [(0.3, OSError("outage"))], 31.0: [(0, 6.0), (0, 6.0)]},
    )
    provider = Py3DEPProvider(timeout_seconds=0.1)

    async def scenario() -> None:
        with pytest.raises(ProviderTimeoutError):
            await provider.get_elevations(at(30.0))
        await provider.get_elevations(at(31.0))
        await asyncio.sleep(0.3)
        await provider.get_elevations(at(31.0))

    asyncio.run(scenario())
    assert double.bypassed[31.0] == [True, True]
