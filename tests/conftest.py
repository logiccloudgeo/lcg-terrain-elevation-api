from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

from app.main import rate_limiters
from app.providers import usgs_tiles
from tests.tile_files import MISSING, NORTH, PIXELS_PER_DEGREE, WEST


@pytest.fixture(autouse=True)
def reset_rate_limits() -> Iterator[None]:
    for limiter in rate_limiters.values():
        limiter.reset()
    yield


# Local USGS tiles


@pytest.fixture
def seamless_map(tmp_path, monkeypatch) -> Callable[..., None]:
    def build(tiles: dict[str, tuple[float, float]]) -> None:
        sources = "".join(
            f"""<ComplexSource>
            <SourceFilename relativeToVRT="0">{(tmp_path / name).as_posix()}</SourceFilename>
            <SourceBand>1</SourceBand>
            <SrcRect xOff="0" yOff="0" xSize="10" ySize="10" />
            <DstRect xOff="{(west - WEST) * PIXELS_PER_DEGREE}"
              yOff="{(NORTH - north) * PIXELS_PER_DEGREE}" xSize="10" ySize="10" />
            <NODATA>{MISSING}</NODATA></ComplexSource>"""
            for name, (west, north) in tiles.items()
        )
        size = 1 / PIXELS_PER_DEGREE
        path = tmp_path / "seamless.vrt"
        path.write_text(
            f"""<VRTDataset rasterXSize="100" rasterYSize="100"><SRS>EPSG:4269</SRS>
            <GeoTransform>{WEST}, {size}, 0, {NORTH}, 0, -{size}</GeoTransform>
            <VRTRasterBand dataType="Float32" band="1"><NoDataValue>{MISSING}</NoDataValue>
            {sources}</VRTRasterBand></VRTDataset>""",
            encoding="utf-8",
        )
        monkeypatch.setattr(usgs_tiles, "SEAMLESS_MAP_URL", str(path))

    return build


@pytest.fixture(autouse=True)
def map_without_tiles(request) -> None:
    if not request.node.get_closest_marker("integration"):
        request.getfixturevalue("seamless_map")({})
