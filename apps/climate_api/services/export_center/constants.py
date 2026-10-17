"""Shared constants for the export center."""
from typing import NamedTuple

GEOGRAPHY_ALL = frozenset({"all", "all_egypt"})

# Query params that control paging / dataset choice, not data filtering.
NON_FILTER_PARAMS = frozenset({"dataset", "limit", "offset"})

# Unified column order used by every export format (CSV / Excel / NetCDF).
EXPORT_COLUMNS = (
    "geography_type", "geography_code", "geography_name_ar", "geography_name_en",
    "variable", "variable_name_ar", "variable_name_en",
    "year", "month", "day", "hour",
    "scenario_family", "scenario", "model_name", "temporal_resolution",
    "value", "unit", "source", "data_quality",
)

ITER_CHUNK_SIZE = 5000

# Default throttle rates (overridable via REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]).
DEFAULT_THROTTLE_RATES = {
    "export": "120/min",
    "export_download": "20/min",
}

REFERENCE_CACHE_SECONDS = 600


class Limit(NamedTuple):
    default: int
    maximum: int


LIMITS = {
    "preview": Limit(24, 100),
    "json": Limit(500, 5_000),
    "csv": Limit(250_000, 1_000_000),
    "xlsx": Limit(50_000, 200_000),
    "netcdf": Limit(100_000, 200_000),
    "risk_layers": Limit(500, 2_000),
}


def resolve_limit(kind: str, requested=None) -> int:
    """Return the requested limit clamped to the allowed maximum for `kind`."""
    limit = LIMITS[kind]
    if requested is None:
        return limit.default
    return max(1, min(int(requested), limit.maximum))
