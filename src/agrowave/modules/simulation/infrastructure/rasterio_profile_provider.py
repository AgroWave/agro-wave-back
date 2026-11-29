"""Rasterio adapter that loads a DEM COG from object storage and samples elevations (ADR-07)."""

import math
from collections.abc import Sequence
from uuid import UUID

import boto3
import numpy as np
from affine import Affine
from rasterio.io import MemoryFile
from rasterio.transform import rowcol

from agrowave.modules.simulation.domain.errors import TerrainProfileExtractionError
from agrowave.settings import Settings

MIN_VALID_ELEVATION_M = -100.0


class RasterElevationSampler:
    """Samples elevations from a DEM band held in memory (nearest pixel, like rasterio.sample).

    Attributes:
        elevations: DEM band as a 2D array of elevations, in meters (m).
        transform: Affine transform from pixel to WGS84 coordinates.
        nodata: Nodata marker of the band, if any.
    """

    def __init__(self, elevations: np.ndarray, transform: Affine, nodata: float | None) -> None:
        """Keeps the DEM band and its georeferencing."""
        self.elevations = elevations
        self.transform = transform
        self.nodata = nodata

    def sample(self, points: Sequence[tuple[float, float]]) -> tuple[float, ...]:
        """Returns the elevation of the pixel containing each (latitude, longitude) point.

        Args:
            points: Points as (latitude, longitude) in decimal degrees.

        Returns:
            Terrain elevations, in meters (m).

        Raises:
            TerrainProfileExtractionError: If a point is outside the DEM or on a nodata cell.
        """
        lats = [p[0] for p in points]
        lngs = [p[1] for p in points]
        rows, cols = rowcol(self.transform, lngs, lats)
        rows_arr = np.asarray(rows)
        cols_arr = np.asarray(cols)
        height, width = self.elevations.shape
        if (
            rows_arr.min() < 0
            or cols_arr.min() < 0
            or rows_arr.max() >= height
            or cols_arr.max() >= width
        ):
            raise TerrainProfileExtractionError("Profile point lies outside the DEM extent")

        values = self.elevations[rows_arr, cols_arr].astype(float)
        invalid = ~np.isfinite(values) | (values < MIN_VALID_ELEVATION_M)
        if self.nodata is not None and not math.isnan(self.nodata):
            invalid |= values == self.nodata
        if invalid.any():
            raise TerrainProfileExtractionError(
                f"DEM has {int(invalid.sum())} nodata cells along the profile"
            )
        return tuple(round(float(v), 4) for v in values)


class RasterioTerrainProfileProvider:
    """Loads DEM COGs stored in S3/MinIO into memory, once per simulation (ADR-07)."""

    def __init__(self, settings: Settings) -> None:
        """Initializes the provider with application S3/MinIO settings."""
        self._settings = settings

    def open_sampler(self, dem_id: UUID, dem_object_key: str | None) -> RasterElevationSampler:
        """Downloads the DEM COG and returns a sampler over its first band.

        Args:
            dem_id: Identifier of the DEM.
            dem_object_key: S3 object key of the COG file.

        Returns:
            RasterElevationSampler over the whole DEM.

        Raises:
            TerrainProfileExtractionError: If the COG is missing or cannot be read.
        """
        if not dem_object_key:
            raise TerrainProfileExtractionError(f"DEM '{dem_id}' has no storage object key")

        try:
            s3_client = boto3.client(
                "s3",
                endpoint_url=self._settings.s3_endpoint_url,
                aws_access_key_id=self._settings.s3_access_key.get_secret_value(),
                aws_secret_access_key=self._settings.s3_secret_key.get_secret_value(),
                region_name=self._settings.s3_region,
            )
            obj = s3_client.get_object(
                Bucket=self._settings.s3_bucket_dems, Key=dem_object_key.lstrip("/")
            )
            with MemoryFile(obj["Body"].read()) as memfile, memfile.open() as dataset:
                return RasterElevationSampler(
                    elevations=dataset.read(1),
                    transform=dataset.transform,
                    nodata=dataset.nodata,
                )
        except Exception as exc:
            raise TerrainProfileExtractionError(
                f"Failed to read COG '{dem_object_key}' from object storage: {exc}"
            ) from exc
