"""Py3DEP implementation of the elevation provider contract."""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.providers.base import (
    Coordinate,
    ElevationProviderError,
    ProviderBusyError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

MIN_PLAUSIBLE_ELEVATION_M = -500.0
MAX_PLAUSIBLE_ELEVATION_M = 9_000.0
MAX_HTTP_READ_SECONDS = 20
USGS_ELEVATION_FILES = "/vsicurl/https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation"

logger = logging.getLogger(__name__)


class Py3DEPProvider:
    """Retrieve paired point elevations from the USGS 3DEP 10 m DEM."""

    name = "py3dep"
    dataset = "USGS 3DEP 1/3 arc-second bare-earth DEM"
    approximate_resolution_m = 10.0
    vertical_reference = "NAVD88 over CONUS; source metadata governs other areas"

    def __init__(
        self,
        *,
        source: str = "tep",
        timeout_seconds: float = 60.0,
        max_concurrency: int = 2,
        max_attempts: int = 3,
        queue_timeout_seconds: float = 30.0,
    ) -> None:
        if source not in {"tep", "tnm"}:
            raise ValueError("source must be 'tep' or 'tnm'")
        self.source = source
        self.timeout_seconds = timeout_seconds
        self.max_attempts = max_attempts
        self.queue_timeout_seconds = queue_timeout_seconds
        self._bypass_cache = False
        self._failure_count = 0
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._executor = ThreadPoolExecutor(
            max_workers=max_concurrency,
            thread_name_prefix="usgs-3dep",
        )

    async def get_elevations(self, coordinates: Sequence[Coordinate]) -> list[float | None]:
        if not coordinates:
            return []

        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.timeout_seconds
        has_failed = False
        for attempt in range(1, self.max_attempts + 1):
            try:
                return await self._run_query(coordinates, deadline, has_failed)
            except OSError as exc:
                has_failed = True
                delay = 0.25 * (2 ** (attempt - 1))
                if attempt == self.max_attempts or loop.time() + delay >= deadline:
                    raise ElevationProviderError(
                        f"USGS 3DEP query failed after {attempt} attempts"
                    ) from exc
                logger.warning(
                    "upstream_retry",
                    extra={"fields": {"attempt": attempt, "cause": type(exc).__name__}},
                )
                await asyncio.sleep(delay)
            except ElevationProviderError:
                raise
            except Exception as exc:
                raise ElevationProviderError("USGS 3DEP query failed") from exc

        raise ElevationProviderError("USGS 3DEP query failed")

    async def _run_query(
        self,
        coordinates: Sequence[Coordinate],
        deadline: float,
        has_failed: bool,
    ) -> list[float | None]:
        loop = asyncio.get_running_loop()
        queue_timeout = min(self.queue_timeout_seconds, deadline - loop.time())
        try:
            await asyncio.wait_for(self._semaphore.acquire(), timeout=queue_timeout)
        except TimeoutError as exc:
            raise ProviderBusyError("elevation service is busy; retry shortly") from exc

        time_left = deadline - loop.time()
        if time_left <= 0:
            self._semaphore.release()
            raise self._timeout_error()

        failures_at_start = self._failure_count
        bypass_cache = has_failed or self._bypass_cache
        future = loop.run_in_executor(
            self._executor, self._query, coordinates, bypass_cache, time_left
        )
        future.add_done_callback(self._release_slot)

        done, _ = await asyncio.wait({future}, timeout=time_left)
        if not done:
            self._record_failure()
            raise self._timeout_error()
        elevations = future.result()
        if self._failure_count == failures_at_start:
            self._bypass_cache = False
        return elevations

    def _record_failure(self) -> None:
        self._failure_count += 1
        self._bypass_cache = True

    def _timeout_error(self) -> ProviderTimeoutError:
        return ProviderTimeoutError(
            f"USGS 3DEP query did not finish within {self.timeout_seconds:g} seconds"
        )

    def _release_slot(self, future: asyncio.Future[list[float | None]]) -> None:
        self._semaphore.release()
        if not future.cancelled() and isinstance(future.exception(), OSError):
            self._record_failure()

    def _query(
        self,
        coordinates: Sequence[Coordinate],
        bypass_cache: bool,
        time_left: float,
    ) -> list[float | None]:
        try:
            import py3dep
            import rasterio

            from app.providers import usgs_tiles
        except ImportError as exc:
            raise ProviderUnavailableError("elevation provider is unavailable") from exc

        coordinate_pairs = [
            (coordinate.longitude, coordinate.latitude) for coordinate in coordinates
        ]
        http_timeout = min(MAX_HTTP_READ_SECONDS, math.ceil(time_left))
        options = {
            "GDAL_HTTP_TIMEOUT": http_timeout,
            "GDAL_HTTP_CONNECTTIMEOUT": http_timeout,
        }
        if bypass_cache:
            # GDAL remembers failed downloads until the process restarts.
            options = {**options, "CPL_VSIL_CURL_NON_CACHED": USGS_ELEVATION_FILES}
        with rasterio.Env(**options):
            values: Any = py3dep.elevation_bycoords(
                coordinate_pairs,
                crs=4326,
                source=self.source,
            )
            if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
                values = [values]
            if len(values) != len(coordinates):
                raise ElevationProviderError(
                    "USGS 3DEP returned a different number of elevations than requested"
                )

            elevations = [self._normalize(value) for value in values]
            missing = [index for index, value in enumerate(elevations) if value is None]
            if not missing or self.source != "tep":
                return elevations

            # GDAL can report a failed tile as missing data when reads overlap.
            confirmed = dict(
                zip(
                    missing,
                    usgs_tiles.read_tiles([coordinates[index] for index in missing]),
                    strict=True,
                )
            )
        return [
            self._normalize(confirmed[index]) if index in confirmed else value
            for index, value in enumerate(elevations)
        ]

    @staticmethod
    def _normalize(value: Any) -> float | None:
        if value is None:
            return None
        elevation = float(value)
        if MIN_PLAUSIBLE_ELEVATION_M <= elevation <= MAX_PLAUSIBLE_ELEVATION_M:
            return elevation
        return None
