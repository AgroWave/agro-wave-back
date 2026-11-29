"""FABDEM elevation source adapter downloading tiles and producing COG rasters."""

import os
import tempfile
from pathlib import Path

import fabdem
import rasterio
from rasterio.windows import Window

from agrowave.modules.terrain.domain.models import Bounds
from agrowave.modules.terrain.domain.ports import ElevationSource

FABDEM_NODATA = -9999.0
"""Fill value of FABDEM tiles, in metres; cells without source elevation carry it."""

FABDEM_PIXEL_DEG = 1.0 / 3600.0
"""FABDEM pixel size: 1 arc-second, in degrees."""

REQUEST_PADDING_PX = 3
"""Pixels added on every side of the fabdem request and cropped away afterwards.

fabdem merges the tiles with ``rasterio.merge.merge`` on a grid anchored at the
requested bounds. FABDEM tiles are offset half a pixel from whole degrees, so for
bounds off that grid the merge leaves its last column (or row) filled with
``FABDEM_NODATA`` even where the tiles have data. Padding the request keeps those
fill cells outside the window that is written.
"""


class FabdemElevationSource(ElevationSource):
    """Downloads FABDEM elevation data and outputs Cloud Optimized GeoTIFFs (RN-25, RN-27)."""

    def __init__(self, cache_dir: Path | str | None = None) -> None:
        """Initializes the elevation source with an optional local cache directory.

        Args:
            cache_dir: Directory path for caching downloaded FABDEM zip/tif tiles.
        """
        self._cache_dir = Path(cache_dir) if cache_dir else None
        if self._cache_dir:
            self._cache_dir.mkdir(parents=True, exist_ok=True)

    def download_and_mosaic(self, bounds: Bounds, output_cog_path: Path) -> tuple[int, float]:
        """Downloads FABDEM tiles, converts them to COG format, and writes to output_cog_path.

        Args:
            bounds: Geographic bounding box (WGS84) to extract.
            output_cog_path: Destination path for the Cloud Optimized GeoTIFF.

        Returns:
            Tuple containing raster size in bytes and resolution in meters (nominal 30.0 m).
            The COG covers ``bounds`` exactly and declares ``FABDEM_NODATA``.
        """
        output_cog_path.parent.mkdir(parents=True, exist_ok=True)
        pad_deg = REQUEST_PADDING_PX * FABDEM_PIXEL_DEG

        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_raw_tif = Path(tmp_dir) / "raw_download.tif"

            # fabdem.download expects (west, south, east, north)
            fabdem.download(
                bounds=(
                    bounds.west - pad_deg,
                    bounds.south - pad_deg,
                    bounds.east + pad_deg,
                    bounds.north + pad_deg,
                ),
                output_path=temp_raw_tif,
                show_progress=False,
                cache=self._cache_dir,
            )

            with rasterio.open(temp_raw_tif) as src:
                window = _requested_window(src.transform, bounds)
                profile = src.profile.copy()
                profile.update(
                    driver="COG",
                    compress="deflate",
                    nodata=FABDEM_NODATA,
                    width=int(window.width),
                    height=int(window.height),
                    transform=src.window_transform(window),
                )
                with rasterio.open(output_cog_path, "w", **profile) as dst:
                    for band_idx in range(1, src.count + 1):
                        dst.write(src.read(band_idx, window=window), band_idx)

        size_bytes = os.path.getsize(output_cog_path)
        resolution_m = 30.0  # FABDEM nominal resolution is 1 arc-second (~30 m at equator, RN-25)
        return size_bytes, resolution_m


def _requested_window(transform: rasterio.Affine, bounds: Bounds) -> Window:
    """Locate the requested bounds inside the padded raster, in whole pixels.

    The padded raster is anchored at the padded bounds, so the offsets are whole
    pixels and the crop needs no resampling.

    Args:
        transform: Affine transform of the padded raster (degrees per pixel).
        bounds: Requested bounding box (WGS84 degrees).

    Returns:
        Window of the padded raster that covers ``bounds``.
    """
    pixel_w = transform.a
    pixel_h = -transform.e
    col_off = round((bounds.west - transform.c) / pixel_w)
    row_off = round((transform.f - bounds.north) / pixel_h)
    width = round((bounds.east - bounds.west) / pixel_w)
    height = round((bounds.north - bounds.south) / pixel_h)
    return Window(col_off, row_off, width, height)
