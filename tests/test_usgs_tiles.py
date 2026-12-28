from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from app.providers import Coordinate, Py3DEPProvider
from app.providers.base import ElevationProviderError
from app.providers.usgs_tiles import read_tiles
from tests.tile_files import MISSING, write_tile

ON_LAND = Coordinate(longitude=-84.25, latitude=30.45)
IN_WATER = Coordinate(longitude=-84.95, latitude=30.95)
IN_GULF = Coordinate(longitude=-85.5, latitude=27.0)
OFF_THE_MAP = Coordinate(longitude=10.0, latitude=50.0)


@pytest.fixture
def land_tile(tmp_path, seamless_map) -> np.ndarray:
    pixels = np.arange(100, dtype="float32").reshape(10, 10)
    pixels[0, 0] = MISSING
    write_tile(tmp_path / "land.tif", -85.0, 31.0, pixels)
    seamless_map({"land.tif": (-85.0, 31.0)})
    return pixels


@pytest.fixture
def silent_failure(monkeypatch) -> None:
    def elevation_bycoords(coordinates, **_kwargs) -> list[float]:
        return [5.0] + [MISSING] * (len(coordinates) - 1)

    module = SimpleNamespace(elevation_bycoords=elevation_bycoords)
    monkeypatch.setitem(sys.modules, "py3dep", module)


def test_reads_the_same_pixel_as_the_tile(land_tile) -> None:
    assert read_tiles([ON_LAND]) == [land_tile[5, 7]]


def test_places_without_data_stay_missing(land_tile) -> None:
    assert read_tiles([IN_WATER, IN_GULF, OFF_THE_MAP]) == [None, None, None]


def test_unreadable_tile_is_a_failure(seamless_map) -> None:
    seamless_map({"absent.tif": (-85.0, 31.0)})

    with pytest.raises(OSError):
        read_tiles([ON_LAND])


def test_later_tile_with_data_wins(tmp_path, land_tile, seamless_map) -> None:
    write_tile(tmp_path / "newer.tif", -85.0, 31.0, np.full((10, 10), 300.0))
    write_tile(tmp_path / "empty.tif", -85.0, 31.0, np.full((10, 10), MISSING))
    seamless_map({name: (-85.0, 31.0) for name in ("land.tif", "newer.tif", "empty.tif")})

    assert read_tiles([ON_LAND]) == [300.0]


def test_false_missing_value_is_replaced(land_tile, silent_failure) -> None:
    points = [ON_LAND, IN_GULF, ON_LAND, IN_WATER]

    values = asyncio.run(Py3DEPProvider().get_elevations(points))

    assert values == [5.0, None, land_tile[5, 7], None]


def test_missing_value_from_an_unreadable_tile_is_an_error(seamless_map, silent_failure) -> None:
    seamless_map({"absent.tif": (-85.0, 31.0)})

    with pytest.raises(ElevationProviderError):
        asyncio.run(Py3DEPProvider(max_attempts=2).get_elevations([IN_GULF, ON_LAND]))
