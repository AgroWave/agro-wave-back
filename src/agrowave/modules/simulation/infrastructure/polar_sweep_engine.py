"""Polar sweep coverage engine: Longley-Rice over DEM radials around an access node (RN-48)."""

import math
from collections import Counter
from typing import Any
from uuid import UUID

from agrowave.modules.simulation.domain.coverage_calculator import compute_coverage_metrics
from agrowave.modules.simulation.domain.coverage_models import CoverageResult, CoverageSample
from agrowave.modules.simulation.domain.ports import ElevationSampler, PropagationEngine
from agrowave.modules.simulation.domain.terrain_profile import build_terrain_profile

METERS_PER_DEGREE_LAT = 111320.0
EARTH_RADIUS_M = 6371000.0
ITM_MIN_DISTANCE_M = 1000.0


def _haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS84 points, in meters (m)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_M * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


class PolarSweepCoverageEngine:
    """Computes area coverage and DSR metrics with radial sweeps over the scenario DEM (RN-48).

    For every azimuth and radial step, the terrain profile from the sample point
    (end node, transmitter) to the access node (receiver) is read from the DEM and
    evaluated with the propagation engine. There is no flat-terrain or free-space
    substitute: sampling and engine errors propagate to the caller.
    """

    def __init__(self, propagation_engine: PropagationEngine) -> None:
        """Keeps the point-to-point propagation engine used for every sample."""
        self._propagation_engine = propagation_engine

    def compute_coverage(
        self,
        access_node: dict[str, Any],
        bounds: dict[str, float],
        radio_params: dict[str, Any],
        itm_params: dict[str, Any],
        sampler: ElevationSampler,
        resolution_m: float = 30.0,
        azimuth_count: int = 360,
        radial_step_m: float = 100.0,
        max_radius_m: float | None = None,
    ) -> CoverageResult:
        """Sweeps the study area and computes coverage samples and DSR metrics (RN-44..48).

        Args:
            access_node: Access node dictionary with position, height, gain, sensitivity.
            bounds: Study area bounding box (south, west, north, east), in decimal degrees.
            radio_params: End node radio configuration (frequency, power, gain, height).
            itm_params: Longley-Rice parameters of the scenario.
            sampler: Elevation sampler over the scenario DEM.
            resolution_m: DEM resolution used as the profile step, in meters (m).
            azimuth_count: Number of azimuthal radials.
            radial_step_m: Sampling step along each radial, in meters (m).
            max_radius_m: Maximum radial distance, in meters (m); None reaches the farthest
                study area corner.

        Returns:
            CoverageResult with evaluated samples, DSR metrics and aggregated warnings.

        Raises:
            TerrainProfileExtractionError: If the DEM cannot be sampled along a radial.
            PropagationEngineError: If the propagation engine fails.
        """
        gw_lat = float(access_node["lat"])
        gw_lng = float(access_node["lng"])
        rx_height_m = float(access_node["height_agl_m"])
        rx_gain_dbi = float(access_node["antenna_gain_dbi"])
        sensitivity_dbm = float(access_node["sensitivity_dbm"])

        frequency_mhz = float(radio_params["frequency_mhz"])
        tx_power_dbm = float(radio_params["tx_power_dbm"])
        tx_gain_dbi = float(radio_params["tx_gain_dbi"])
        tx_height_m = float(radio_params["tx_height_agl_m"])
        median_params = {**itm_params, "qr": [50.0]}

        south, north = float(bounds["south"]), float(bounds["north"])
        west, east = float(bounds["west"]), float(bounds["east"])
        corner_reach_m = max(
            _haversine_distance_m(gw_lat, gw_lng, lat, lng)
            for lat in (south, north)
            for lng in (west, east)
        )
        reach_m = corner_reach_m if max_radius_m is None else min(max_radius_m, corner_reach_m)

        cos_lat = max(0.01, math.cos(math.radians(gw_lat)))
        delta_theta_rad = 2.0 * math.pi / azimuth_count
        distances = [radial_step_m * k for k in range(1, int(reach_m // radial_step_m) + 1)]

        samples: list[CoverageSample] = []
        warning_counts: Counter[str] = Counter()
        warning_examples: dict[str, str] = {}
        short_range = 0

        for az_idx in range(azimuth_count):
            azimuth_deg = az_idx * 360.0 / azimuth_count
            sin_az = math.sin(math.radians(azimuth_deg))
            cos_az = math.cos(math.radians(azimuth_deg))
            for dist_m in distances:
                lat = gw_lat + dist_m * cos_az / METERS_PER_DEGREE_LAT
                lng = gw_lng + dist_m * sin_az / (METERS_PER_DEGREE_LAT * cos_lat)
                if not (south <= lat <= north and west <= lng <= east):
                    break

                profile = build_terrain_profile(
                    sampler=sampler,
                    start_lat=lat,
                    start_lng=lng,
                    end_lat=gw_lat,
                    end_lng=gw_lng,
                    distance_m=dist_m,
                    resolution_m=resolution_m,
                )
                evaluation = self._propagation_engine.evaluate_link(
                    profile=profile,
                    frequency_mhz=frequency_mhz,
                    tx_height_agl_m=tx_height_m,
                    rx_height_agl_m=rx_height_m,
                    polarization="VERTICAL",
                    propagation_params=median_params,
                )
                for code, message in evaluation.warnings:
                    warning_counts[code] += 1
                    warning_examples.setdefault(code, message)
                if dist_m < ITM_MIN_DISTANCE_M:
                    short_range += 1

                loss_db = evaluation.quantiles[0].loss_db
                prx_dbm = tx_power_dbm + tx_gain_dbi + rx_gain_dbi - loss_db
                samples.append(
                    CoverageSample(
                        latitude=round(lat, 6),
                        longitude=round(lng, 6),
                        distance_m=round(dist_m, 2),
                        azimuth_deg=round(azimuth_deg, 2),
                        received_power_dbm=round(prx_dbm, 2),
                        viable=prx_dbm >= sensitivity_dbm,
                        cell_area_km2=round(dist_m * radial_step_m * delta_theta_rad * 1e-6, 6),
                    )
                )

        total = len(samples)
        warnings: list[tuple[str, str]] = [
            (code, f"{count} of {total} coverage samples: {warning_examples[code]}")
            for code, count in sorted(warning_counts.items())
        ]
        if short_range:
            warnings.append(
                (
                    "COVERAGE_SHORT_RANGE",
                    f"{short_range} of {total} coverage samples are closer than 1 km to the "
                    "access node, below the Longley-Rice validity distance.",
                )
            )

        height_km = (north - south) * METERS_PER_DEGREE_LAT / 1000.0
        width_km = (
            (east - west)
            * METERS_PER_DEGREE_LAT
            * math.cos(math.radians((south + north) / 2.0))
            / 1000.0
        )
        metrics = compute_coverage_metrics(samples=samples, total_area_km2=height_km * width_km)
        return CoverageResult(
            metrics=metrics,
            samples=tuple(samples),
            access_node_id=UUID(str(access_node["id"])),
            warnings=tuple(warnings),
        )
