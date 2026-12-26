"""Direct reads of the USGS tiles behind the seamless elevation map."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from xml.etree import ElementTree

import rasterio
from rasterio.enums import Resampling
from rasterio.warp import transform
from rasterio.windows import Window

from app.providers.base import Coordinate

SEAMLESS_MAP_URL = (
    "https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/13/TIFF/USGS_Seamless_DEM_13.vrt"
)


def read_tiles(coordinates: Sequence[Coordinate]) -> list[float | None]:
    """Return each elevation from its own tile, or None where no tile has data."""
    with rasterio.open(SEAMLESS_MAP_URL) as seamless:
        xs, ys = transform(
            "EPSG:4326",
            seamless.crs,
            [coordinate.longitude for coordinate in coordinates],
            [coordinate.latitude for coordinate in coordinates],
        )
        tiles = _tile_extents(seamless.tags(ns="xml:VRT")["xml:VRT"])
        to_pixel = ~seamless.transform

    pixels_by_tile: dict[int, list[tuple[int, float, float]]] = defaultdict(list)
    for point, (x, y) in enumerate(zip(xs, ys, strict=True)):
        column, row = (math.floor(value) for value in to_pixel @ (x, y))
        for tile, (_, left, top, right, bottom) in enumerate(tiles):
            if left <= column + 0.5 < right and top <= row + 0.5 < bottom:
                pixels_by_tile[tile].append((point, column - left, row - top))

    elevations: list[float | None] = [None] * len(coordinates)
    for tile in sorted(pixels_by_tile):
        with rasterio.open(tiles[tile][0]) as source:
            for point, column, row in pixels_by_tile[tile]:
                value = _read_pixel(source, column, row)
                if value is not None:
                    elevations[point] = value
    return elevations


def _tile_extents(document: str) -> list[tuple[str, float, float, float, float]]:
    extents = []
    for source in ElementTree.fromstring(document).iterfind("VRTRasterBand/*[SourceFilename]"):
        target = source.find("DstRect").attrib
        left, top = float(target["xOff"]), float(target["yOff"])
        right, bottom = left + float(target["xSize"]), top + float(target["ySize"])
        extents.append((source.findtext("SourceFilename"), left, top, right, bottom))
    return extents


def _read_pixel(source: rasterio.DatasetReader, column: float, row: float) -> float | None:
    window = Window(
        min(max(column, 0), source.width - 1), min(max(row, 0), source.height - 1), 1, 1
    )
    # The seamless map blends pixels the same way.
    value = float(
        source.read(1, window=window, out_shape=(1, 1), resampling=Resampling.bilinear)[0, 0]
    )
    return None if value == source.nodata or math.isnan(value) else value
