"""Unit tests for the polar sweep coverage engine over DEM terrain (AC-27, INC-07)."""

from collections.abc import Sequence
from uuid import uuid4

import pytest

from agrowave.modules.simulation.domain.coverage_models import (
    CoverageMetrics,
    CoverageResult,
)
from agrowave.modules.simulation.infrastructure.itm_propagation_engine import (
    ItmLongleyRiceEngine,
)
from agrowave.modules.simulation.infrastructure.polar_sweep_engine import (
    PolarSweepCoverageEngine,
)

GW_LAT, GW_LNG = 4.65, -74.05
ACCESS_NODE = {
    "id": str(uuid4()),
    "name": "Gateway-DLOS8N",
    "lat": GW_LAT,
    "lng": GW_LNG,
    "height_agl_m": 15.0,
    "antenna_gain_dbi": 3.0,
    "sensitivity_dbm": -137.0,
}
BOUNDS = {"south": 4.60, "west": -74.10, "north": 4.70, "east": -74.00}
RADIO = {"frequency_mhz": 915.0, "tx_power_dbm": 20.0, "tx_gain_dbi": 2.0, "tx_height_agl_m": 2.0}
ITM = {"ens0": 301.0, "klim": 5, "eps": 15.0, "sgm": 0.005, "mdvar": 11, "qc": 50.0}


class FlatSampler:
    """Flat terrain at 2600 m."""

    def sample(self, points: Sequence[tuple[float, float]]) -> tuple[float, ...]:
        return tuple(2600.0 for _ in points)


class EastRidgeSampler:
    """Flat terrain at 2600 m with a 300 m ridge between 1.1 km and 1.7 km east of the GW."""

    def sample(self, points: Sequence[tuple[float, float]]) -> tuple[float, ...]:
        return tuple(
            2900.0 if GW_LNG + 0.010 <= lng <= GW_LNG + 0.015 else 2600.0 for _, lng in points
        )


def _engine() -> PolarSweepCoverageEngine:
    return PolarSweepCoverageEngine(propagation_engine=ItmLongleyRiceEngine())


def test_ac27_polar_sweep_trajectories_and_itm_loss() -> None:
    """The sweep evaluates every azimuth and radial step with ITM over the DEM terrain."""
    result = _engine().compute_coverage(
        access_node=ACCESS_NODE,
        bounds=BOUNDS,
        radio_params=RADIO,
        itm_params=ITM,
        sampler=FlatSampler(),
        azimuth_count=8,
        radial_step_m=500.0,
        max_radius_m=2000.0,
    )

    assert isinstance(result, CoverageResult)
    assert len(result.samples) == 32
    assert isinstance(result.metrics, CoverageMetrics)
    assert result.metrics.total_samples_count == 32
    assert result.metrics.effective_coverage_area_km2 > 0.0
    assert result.metrics.max_coverage_radius_km == pytest.approx(2.0, rel=1e-2)
    near = next(s for s in result.samples if s.azimuth_deg == 0.0 and s.distance_m == 500.0)
    far = next(s for s in result.samples if s.azimuth_deg == 0.0 and s.distance_m == 2000.0)
    assert near.received_power_dbm > far.received_power_dbm


def test_ac07_06_ridge_casts_shadow() -> None:
    """Received power behind a ridge is lower than at the same distance on open ground."""
    result = _engine().compute_coverage(
        access_node=ACCESS_NODE,
        bounds=BOUNDS,
        radio_params=RADIO,
        itm_params=ITM,
        sampler=EastRidgeSampler(),
        azimuth_count=4,
        radial_step_m=500.0,
        max_radius_m=3000.0,
    )

    east = next(s for s in result.samples if s.azimuth_deg == 90.0 and s.distance_m == 2500.0)
    west = next(s for s in result.samples if s.azimuth_deg == 270.0 and s.distance_m == 2500.0)
    assert east.received_power_dbm < west.received_power_dbm - 6.0


def test_short_range_samples_are_reported_once() -> None:
    """Samples closer than 1 km are computed and reported with a single aggregated warning."""
    result = _engine().compute_coverage(
        access_node=ACCESS_NODE,
        bounds=BOUNDS,
        radio_params=RADIO,
        itm_params=ITM,
        sampler=FlatSampler(),
        azimuth_count=4,
        radial_step_m=500.0,
        max_radius_m=2000.0,
    )

    short_range = [w for w in result.warnings if w[0] == "COVERAGE_SHORT_RANGE"]
    assert len(short_range) == 1
    assert "4 of 16" in short_range[0][1]
