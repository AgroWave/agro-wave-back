"""Unit tests for DEM elevation sampling and terrain profile building (INC-07)."""

import numpy as np
import pytest
from rasterio.transform import from_origin

from agrowave.modules.simulation.domain.errors import TerrainProfileExtractionError
from agrowave.modules.simulation.domain.terrain_profile import build_terrain_profile
from agrowave.modules.simulation.infrastructure.rasterio_profile_provider import (
    RasterElevationSampler,
)

PIXEL_DEG = 0.001
NODATA = -9999.0


def _sampler(grid: np.ndarray) -> RasterElevationSampler:
    """Builds a sampler whose top-left pixel corner is at (lat 5.0, lng -74.0)."""
    return RasterElevationSampler(
        elevations=grid,
        transform=from_origin(-74.0, 5.0, PIXEL_DEG, PIXEL_DEG),
        nodata=NODATA,
    )


def test_sampler_returns_the_pixel_under_each_point() -> None:
    """Each (lat, lng) point reads the elevation of the pixel that contains it."""
    grid = np.arange(16, dtype=float).reshape(4, 4) + 2600.0
    sampler = _sampler(grid)

    values = sampler.sample([(4.9995, -73.9995), (4.9975, -73.9985)])

    assert values == (2600.0, 2609.0)


def test_ac07_08_nodata_is_rejected() -> None:
    """A profile crossing a DEM hole raises TerrainProfileExtractionError instead of 0 m."""
    grid = np.full((4, 4), 2600.0)
    grid[1, 1] = NODATA
    sampler = _sampler(grid)

    with pytest.raises(TerrainProfileExtractionError):
        sampler.sample([(4.9995, -73.9995), (4.9985, -73.9985)])


def test_points_outside_the_dem_are_rejected() -> None:
    """Sampling outside the DEM extent raises TerrainProfileExtractionError."""
    sampler = _sampler(np.full((4, 4), 2600.0))

    with pytest.raises(TerrainProfileExtractionError):
        sampler.sample([(5.5, -74.5)])


def test_profile_runs_from_start_to_end_with_uniform_step() -> None:
    """The profile starts at the end node, ends at the access node and has a uniform step."""
    grid = np.tile(np.arange(4, dtype=float) * 10.0 + 2600.0, (4, 1))
    sampler = _sampler(grid)

    profile = build_terrain_profile(
        sampler=sampler,
        start_lat=4.998,
        start_lng=-73.9995,
        end_lat=4.998,
        end_lng=-73.9965,
        distance_m=330.0,
        resolution_m=30.0,
    )

    assert len(profile.elevations_m) == 12
    assert profile.distances_m[0] == 0.0
    assert profile.distances_m[-1] == pytest.approx(330.0)
    assert profile.step_m == pytest.approx(30.0)
    assert profile.elevations_m[0] == 2600.0
    assert profile.elevations_m[-1] == 2630.0


def test_points_less_than_one_pixel_outside_read_the_edge_pixel() -> None:
    """A DEM snapped to its pixel grid may stop a few meters short of the study area edge."""
    grid = np.arange(16, dtype=float).reshape(4, 4) + 2600.0
    sampler = _sampler(grid)

    values = sampler.sample([(4.9955, -73.9995), (4.9995, -73.9955)])

    assert values == (2612.0, 2603.0)
