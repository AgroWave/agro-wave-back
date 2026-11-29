"""Tests for the FABDEM elevation source adapter that builds the DEM COG (AC-03-05)."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest
import rasterio
import rasterio.merge
from rasterio.transform import from_origin

from agrowave.modules.terrain.domain.models import Bounds
from agrowave.modules.terrain.infrastructure import fabdem_elevation_source
from agrowave.modules.terrain.infrastructure.fabdem_elevation_source import (
    FABDEM_NODATA,
    FabdemElevationSource,
)

PIXEL_DEG = 1.0 / 3600.0
TILE_DEG = 0.2
TILE_PX = round(TILE_DEG / PIXEL_DEG)

# Sabana Centro study area, the one whose stored COG had a -9999 east column.
SABANA_BOUNDS = Bounds(south=4.85, west=-74.05, north=4.95, east=-73.95)


def _write_tiles(tile_dir: Path) -> list[Path]:
    """Write synthetic tiles on the real FABDEM grid: pixel centres on whole arc-seconds.

    Real FABDEM tiles start half a pixel west and north of the whole degree
    (e.g. left = -74.000139), so arbitrary request bounds are never on their grid.
    """
    tiles = []
    for west in (-74.2, -74.0):
        path = tile_dir / f"tile_{west}.tif"
        transform = from_origin(west - PIXEL_DEG / 2, 5.0 + PIXEL_DEG / 2, PIXEL_DEG, PIXEL_DEG)
        data = np.full((1, TILE_PX, TILE_PX), 2600.0, dtype="float32")
        with rasterio.open(
            path,
            "w",
            driver="GTiff",
            width=TILE_PX,
            height=TILE_PX,
            count=1,
            dtype="float32",
            crs="EPSG:4326",
            transform=transform,
            nodata=FABDEM_NODATA,
        ) as dst:
            dst.write(data)
        tiles.append(path)
    return tiles


@pytest.fixture
def fake_fabdem(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[tuple[float, ...]]:
    """Replace ``fabdem.download`` with the package's merge logic over local tiles.

    Mirrors fabdem 0.2.2: ``rasterio.merge.merge`` with the requested bounds and an
    output written without a nodata tag. Returns the bounds of every call.
    """
    tiles = _write_tiles(tmp_path)
    calls: list[tuple[float, ...]] = []

    def download(bounds: tuple[float, ...], output_path: Path, **_: Any) -> None:
        calls.append(tuple(bounds))
        sources = [rasterio.open(p) for p in tiles]
        merged, transform = rasterio.merge.merge(sources, bounds=bounds)
        crs = sources[0].crs
        for src in sources:
            src.close()
        with rasterio.open(
            output_path,
            "w",
            count=merged.shape[0],
            height=merged.shape[1],
            width=merged.shape[2],
            dtype=merged.dtype,
            crs=crs,
            transform=transform,
        ) as dst:
            dst.write(merged)

    monkeypatch.setattr(fabdem_elevation_source.fabdem, "download", download)
    return calls


def test_ac03_05_raw_fabdem_merge_leaves_fill_column_at_east_edge(
    fake_fabdem: list[tuple[float, ...]], tmp_path: Path
) -> None:
    """Guard: the fake reproduces the defect seen on the stored Sabana DEM."""
    raw = tmp_path / "raw.tif"
    fabdem_elevation_source.fabdem.download(
        bounds=(SABANA_BOUNDS.west, SABANA_BOUNDS.south, SABANA_BOUNDS.east, SABANA_BOUNDS.north),
        output_path=raw,
    )
    with rasterio.open(raw) as src:
        data = src.read(1)
        assert src.nodata is None
    assert (data[:, -1] == FABDEM_NODATA).all(), "fake must reproduce the east fill column"


def test_ac03_05_cog_has_no_fill_cells_outside_source_data(
    fake_fabdem: list[tuple[float, ...]], tmp_path: Path
) -> None:
    """Given bounds off the FABDEM grid, the COG holds only source elevations."""
    output = tmp_path / "dem.tif"

    FabdemElevationSource().download_and_mosaic(SABANA_BOUNDS, output)

    with rasterio.open(output) as cog:
        data = cog.read(1)
        assert (cog.width, cog.height) == (360, 360)
        assert cog.bounds.left == pytest.approx(SABANA_BOUNDS.west, abs=1e-9)
        assert cog.bounds.right == pytest.approx(SABANA_BOUNDS.east, abs=1e-9)
        assert cog.bounds.top == pytest.approx(SABANA_BOUNDS.north, abs=1e-9)
        assert cog.bounds.bottom == pytest.approx(SABANA_BOUNDS.south, abs=1e-9)
    assert not (data == FABDEM_NODATA).any(), "COG must not contain cells outside source data"


def test_ac03_05_cog_declares_fabdem_nodata(
    fake_fabdem: list[tuple[float, ...]], tmp_path: Path
) -> None:
    """The written COG always declares the FABDEM nodata value."""
    output = tmp_path / "dem.tif"

    FabdemElevationSource().download_and_mosaic(SABANA_BOUNDS, output)

    with rasterio.open(output) as cog:
        assert cog.nodata == FABDEM_NODATA
        assert cog.driver == "GTiff"
        assert cog.profile.get("compress", "").lower() == "deflate"
