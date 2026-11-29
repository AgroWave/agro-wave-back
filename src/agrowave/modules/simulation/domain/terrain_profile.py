"""Builds terrain elevation profiles between two points from an elevation sampler."""

from agrowave.modules.simulation.domain.ports import ElevationSampler, SampledTerrainProfile

MAX_ITM_PROFILE_POINTS = 600
MIN_PROFILE_INTERVALS = 9


def build_terrain_profile(
    sampler: ElevationSampler,
    start_lat: float,
    start_lng: float,
    end_lat: float,
    end_lng: float,
    distance_m: float,
    resolution_m: float = 30.0,
) -> SampledTerrainProfile:
    """Samples a uniformly spaced elevation profile from the start point to the end point.

    The step follows the DEM resolution, with at least 10 points and at most the
    600 points that ITM accepts.

    Args:
        sampler: Elevation sampler over the scenario DEM.
        start_lat: Start (end node) latitude, in decimal degrees.
        start_lng: Start (end node) longitude, in decimal degrees.
        end_lat: End (access node) latitude, in decimal degrees.
        end_lng: End (access node) longitude, in decimal degrees.
        distance_m: Horizontal distance between both points, in meters (m).
        resolution_m: DEM resolution used as the nominal step, in meters (m).

    Returns:
        SampledTerrainProfile ordered from the start point to the end point.

    Raises:
        TerrainProfileExtractionError: If any sampled point is outside the DEM or nodata.
    """
    step_m = max(float(resolution_m), 1.0)
    intervals = max(MIN_PROFILE_INTERVALS, int(distance_m / step_m))
    intervals = min(intervals, MAX_ITM_PROFILE_POINTS - 1)
    actual_step_m = distance_m / intervals

    points = [
        (
            start_lat + (i / intervals) * (end_lat - start_lat),
            start_lng + (i / intervals) * (end_lng - start_lng),
        )
        for i in range(intervals + 1)
    ]
    return SampledTerrainProfile(
        distances_m=tuple(i * actual_step_m for i in range(intervals + 1)),
        elevations_m=sampler.sample(points),
        step_m=actual_step_m,
    )
