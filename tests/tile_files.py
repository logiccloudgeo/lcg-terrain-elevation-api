from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

MISSING = -999999.0
PIXELS_PER_DEGREE = 10
WEST, NORTH = -90.0, 35.0


def write_tile(path: Path, west: float, north: float, pixels: np.ndarray) -> None:
    size = 1 / PIXELS_PER_DEGREE
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=pixels.shape[1],
        height=pixels.shape[0],
        count=1,
        dtype="float32",
        crs="EPSG:4269",
        transform=from_origin(west, north, size, size),
        nodata=MISSING,
    ) as target:
        target.write(pixels.astype("float32"), 1)
