"""Safe lookup of GeoTIFF files for download.

Reuses ECIP's own managed-path resolver (same allowed roots as the risk-raster
preview endpoint) and hardens it for stored Windows-style paths.
"""
from pathlib import Path

from apps.climate_api.utils.risk.risk_helpers import resolve_managed_raster_path


def resolve_managed_path(raw_path) -> Path | None:
    """Return the real file path only if it exists inside an allowed root."""
    normalized = str(raw_path or "").replace("\\", "/")
    if "uploads" not in normalized:
        return None
    try:
        path, error = resolve_managed_raster_path(normalized)
    except (IndexError, OSError, ValueError):
        return None
    return None if error else path
