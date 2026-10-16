import math
from pathlib import Path
import numpy as np
import rasterio

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


CLASS_COLORS = ["#22c55e", "#84cc16", "#facc15", "#f97316", "#dc2626"]
CLASS_LABELS_EN = ["Very Low", "Low", "Moderate", "High", "Very High"]
REQUIRED_EPSG = 4326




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


def _compute_band_stats(src):
    """Stream band 1 block-by-block and return (count, min, max, mean, std)."""
    count = 0
    total = 0.0
    total_sq = 0.0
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

        count += int(finite.size)
        total += float(finite.sum(dtype="float64"))
        total_sq += float(np.square(finite, dtype="float64").sum(dtype="float64"))

    if count == 0:
        raise RuntimeError("GeoTIFF contains no valid raster values.")

    mean = total / count
    variance = max((total_sq / count) - (mean * mean), 0.0)
    return count, raw_min, raw_max, mean, math.sqrt(variance)


def read_raster_metadata(tif_path: Path, scale_factor: float):
    """Validate the GeoTIFF and return its raw/scaled stats and geometry."""
    with rasterio.open(tif_path) as src:
        if src.count < 1:
            raise RuntimeError("GeoTIFF has no raster bands.")

        epsg = src.crs.to_epsg() if src.crs else None
        if epsg != REQUIRED_EPSG:
            raise RuntimeError(
                "Only GeoTIFF files with CRS EPSG:4326 are accepted. "
                "Re-project the raster before uploading."
            )

        count, raw_min, raw_max, raw_mean, raw_std = _compute_band_stats(src)

        factor = float(scale_factor)
        scaled_min, scaled_max = sorted((raw_min * factor, raw_max * factor))

        b, t = src.bounds, src.transform

        return {
            "crs": str(src.crs),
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

