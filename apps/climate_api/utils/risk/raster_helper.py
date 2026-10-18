import importlib.util
import logging
import math
import os
from pathlib import Path

import numpy as np


def _use_rasterio_proj_data():
    """Point PROJ at the proj.db bundled with rasterio.

    On Windows, installing PostgreSQL/PostGIS can leave PROJ_LIB / PROJ_DATA
    pointing at PostGIS's older proj.db, which breaks rasterio. This must run
    BEFORE rasterio is imported for the first time.
    """
    spec = importlib.util.find_spec("rasterio")
    if not spec or not spec.submodule_search_locations:
        return
    proj_dir = Path(next(iter(spec.submodule_search_locations))) / "proj_data"
    if proj_dir.is_dir():
        os.environ["PROJ_DATA"] = str(proj_dir)
        os.environ["PROJ_LIB"] = str(proj_dir)


_use_rasterio_proj_data()

import rasterio  # noqa: E402
from rasterio.crs import CRS  # noqa: E402

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CLASS_COLORS = ["#22c55e", "#84cc16", "#facc15", "#f97316", "#dc2626"]
CLASS_LABELS_EN = ["Very Low", "Low", "Moderate", "High", "Very High"]
REQUIRED_EPSG = 4326  # must be an int


# ---------------------------------------------------------------------------
# Raster helpers
# ---------------------------------------------------------------------------

def classification(min_value, max_value):
    """Split [min, max] into 5 equal-width risk classes."""
    if min_value is None or max_value is None:
        return []

    min_value = float(min_value)
    max_value = float(max_value)
    if max_value == min_value:
        max_value = min_value + 1.0

    step = (max_value - min_value) / len(CLASS_LABELS_EN)
    return [
        {
            "class": i + 1,
            "min": round(min_value + step * i, 6),
            "max": round(min_value + step * (i + 1), 6),
            "label_en": CLASS_LABELS_EN[i],
            "color": CLASS_COLORS[i],
        }
        for i in range(len(CLASS_LABELS_EN))
    ]


def _is_wgs84(crs) -> bool:
    """True if the CRS is geographic WGS84, even when GDAL/PROJ cannot
    resolve it to an EPSG code (e.g. ESRI-style 'GCS_WGS_1984' WKT)."""
    if crs is None:
        return False
    try:
        if crs.to_epsg() == REQUIRED_EPSG:
            return True
        if crs == CRS.from_epsg(REQUIRED_EPSG):
            return True
        wkt = crs.to_wkt().upper()
        return (
            crs.is_geographic
            and ("WGS_1984" in wkt or "WGS 84" in wkt)
            and "6378137" in wkt
            and "298.2572235" in wkt
        )
    except Exception:
        logger.exception("CRS check failed")
        return False


def _compute_band_stats(src):
    """Stream band 1 block-by-block and return (count, min, max, mean, std).

    Partial block results are merged with Chan's algorithm, which avoids the
    precision loss of the sum / sum-of-squares approach on large values.
    """
    count = 0
    mean = 0.0
    m2 = 0.0
    raw_min = None
    raw_max = None

    for _, window in src.block_windows(1):
        block = src.read(1, window=window, masked=True)
        if block.size == 0:
            continue

        values = block.compressed()
        if values.size == 0:
            continue

        finite = values.astype("float64", copy=False)
        finite = finite[np.isfinite(finite)]
        if finite.size == 0:
            continue

        bmin, bmax = float(finite.min()), float(finite.max())
        raw_min = bmin if raw_min is None else min(raw_min, bmin)
        raw_max = bmax if raw_max is None else max(raw_max, bmax)

        n_b = int(finite.size)
        mean_b = float(finite.mean())
        m2_b = float(((finite - mean_b) ** 2).sum())

        delta = mean_b - mean
        total = count + n_b
        mean += delta * n_b / total
        m2 += m2_b + delta * delta * count * n_b / total
        count = total

    if count == 0:
        raise RuntimeError("GeoTIFF contains no valid raster values.")

    return count, raw_min, raw_max, mean, math.sqrt(m2 / count)


def read_raster_metadata(tif_path: Path, scale_factor: float = 1.0):
    """Validate the GeoTIFF and return its raw/scaled stats and geometry."""
    tif_path = Path(tif_path)
    logger.debug("read_raster_metadata tif_path=%s", tif_path)

    if not tif_path.is_file():
        raise RuntimeError(f"File not found: {tif_path}")

    try:
        factor = 1.0 if scale_factor is None else float(scale_factor)
    except (TypeError, ValueError):
        raise RuntimeError(f"Invalid scale_factor: {scale_factor!r}")
    if not math.isfinite(factor):
        raise RuntimeError(f"Invalid scale_factor: {scale_factor!r}")

    try:
        src_ctx = rasterio.open(tif_path)
    except rasterio.errors.RasterioIOError as exc:
        raise RuntimeError(f"Could not open raster: {exc}") from exc

    with src_ctx as src:
        if src.count < 1:
            raise RuntimeError("GeoTIFF has no raster bands.")

        if not _is_wgs84(src.crs):
            logger.warning("Rejected CRS: %s", src.crs)
            raise RuntimeError(
                "Only GeoTIFF files with CRS EPSG:4326 are accepted. "
                "Re-project the raster before uploading."
            )

        count, raw_min, raw_max, raw_mean, raw_std = _compute_band_stats(src)

        scaled_min, scaled_max = sorted((raw_min * factor, raw_max * factor))

        b, t = src.bounds, src.transform

        return {
            "crs": f"EPSG:{REQUIRED_EPSG}",
            "dtype": str(src.dtypes[0]),
            "width": int(src.width),
            "height": int(src.height),
            "pixel_size_x": abs(float(t.a)),
            "pixel_size_y": abs(float(t.e)),
            "nodata_value": None if src.nodata is None else float(src.nodata),
            "raw_min": float(raw_min),
            "raw_max": float(raw_max),
            "raw_mean": float(raw_mean),
            "raw_std": float(raw_std),
            "scaled_min": float(scaled_min),
            "scaled_max": float(scaled_max),
            "scaled_mean": float(raw_mean * factor),
            "scaled_std": float(raw_std * abs(factor)),
            "bounds_json": [float(b.left), float(b.bottom), float(b.right), float(b.top)],
            "transform_json": [float(getattr(t, k)) for k in "abcdef"],
            "valid_pixel_count": int(count),
        }