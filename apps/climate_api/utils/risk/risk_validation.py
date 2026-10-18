import re
import math
from pathlib import Path

from django.conf import settings



class UploadValidationError(Exception):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code

ACTIVE_FILTER_VALUES = {
    "true": True,
    "1": True,
    "yes": True,
    "false": False,
    "0": False,
    "no": False,
}

LAYER_FILTERS = (
    ("sector", "sector_code"),
    ("subsector", "subsector_code"),
    ("hazard", "hazard_code"),
    ("scenario", "scenario"),
    ("year", "year"),
)

MAX_RISK_RASTER_UPLOAD_SIZE = int(
    getattr(settings, "ECIP_MAX_RISK_RASTER_UPLOAD_SIZE", None) or 1000 * 1024 * 1024
)

ALLOWED_EXTENSIONS = {".tif", ".tiff"}
FILE_FIELD_NAMES = ("tif_file", "file", "raster", "raster_file")


DEFAULT_HAZARD_CODE = "risk"
DEFAULT_HAZARD_NAME_AR = "مؤشر المخاطر"
DEFAULT_HAZARD_NAME_EN = "Risk Index"
DEFAULT_TEMPORAL_RESOLUTION = "yearly"

def clean_code(value, default=""):
    """Normalize a user-supplied code so it is safe to use in paths and lookups."""
    if value is None:
        return default
    value = str(value).strip()
    value = value.replace("\\", "_").replace("/", "_")
    value = re.sub(r"[^A-Za-z0-9_\-\u0600-\u06FF]+", "_", value)
    value = re.sub(r"_+", "_", value).strip("_")
    return value or default


def post_str(post, key, default=""):
    """Return a stripped POST value, or `default` when missing/blank."""
    value = post.get(key)
    if value is None:
        return default
    return str(value).strip() or default


def parse_year(raw):
    try:
        year = float(str(raw).strip())
        if not math.isfinite(year) or not year.is_integer():
            return None
        year = int(year)
        if year > 2100 or year < 1901:
            return None
        return year
    except (TypeError, ValueError):
        return None


def parse_scale_factor(raw):
    if raw is None or not str(raw).strip():
        return 1.0
    try:
        scale_factor = float(str(raw).strip())
    except ValueError:
        raise UploadValidationError("scale_factor must be a number.") from None
    if not math.isfinite(scale_factor):
        raise UploadValidationError("scale_factor must be a finite number.")
    return scale_factor


def get_uploaded_file(request):
    for name in FILE_FIELD_NAMES:
        f = request.FILES.get(name)
        if f:
            return f
    return None


def validate_upload_request(request):
    """Validate the request and return every value the view needs."""
    tif_file = get_uploaded_file(request)
    if not tif_file:
        raise UploadValidationError("Please choose a GeoTIFF file (.tif or .tiff).")

    if tif_file.size > MAX_RISK_RASTER_UPLOAD_SIZE:
        max_mb = MAX_RISK_RASTER_UPLOAD_SIZE // (1024 * 1024)
        raise UploadValidationError(
            f"GeoTIFF file is too large. Maximum allowed size is {max_mb} MB.",
            status_code=413,
        )

    original_name = Path(tif_file.name).name
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadValidationError("Only .tif or .tiff GeoTIFF files are accepted.")

    post = request.POST
    sector = clean_code(post.get("sector"))
    subsector = clean_code(post.get("subsector"))
    year = parse_year(post.get("year"))

    if not sector:
        raise UploadValidationError("Sector is required.")
    if not subsector:
        raise UploadValidationError("Subsector is required.")
    if year is None:
        raise UploadValidationError(
            "Year is required and must be a whole year between 1901 and 2100."
        )

    return {
        "tif_file": tif_file,
        "original_name": original_name,
        "ext": ext,
        "sector": sector,
        "subsector": subsector,
        "year": year,
        "scenario": post_str(post, "scenario"),
        "hazard": clean_code(post.get("hazard"), DEFAULT_HAZARD_CODE),
        "temporal_resolution": post_str(
            post, "temporal_resolution", DEFAULT_TEMPORAL_RESOLUTION
        ),
        "scale_factor": parse_scale_factor(post.get("scale_factor")),
        "sector_name_ar": post_str(post, "sector_name_ar", sector),
        "sector_name_en": post_str(post, "sector_name_en", sector),
        "subsector_name_ar": post_str(post, "subsector_name_ar", subsector),
        "subsector_name_en": post_str(post, "subsector_name_en", subsector),
        "hazard_name_ar": post_str(post, "hazard_name_ar", DEFAULT_HAZARD_NAME_AR),
        "hazard_name_en": post_str(post, "hazard_name_en", DEFAULT_HAZARD_NAME_EN),
    }


def parse_layer_filters(request, include_active=False):
    filter_params = LAYER_FILTERS
    if include_active:
        filter_params += (("is_active", "is_active"),)

    filters = {}
    for param, field in filter_params:
        value = request.query_params.get(param)
        if value is None:
            continue

        normalized = value.replace("+", " ").strip()
        if not normalized:
            continue

        if field == "year":
            try:
                normalized = int(normalized)
            except ValueError:
                raise ValueError("year must be an integer") from None
        elif field == "is_active":
            try:
                normalized = ACTIVE_FILTER_VALUES[normalized.lower()]
            except KeyError:
                raise ValueError("is_active must be a boolean") from None

        filters[field] = normalized

    return filters


def parse_limit(request, default, maximum):
    try:
        limit = int(request.query_params.get("limit", default))
    except ValueError:
        raise ValueError(
            f"limit must be an integer between 1 and {maximum}"
        ) from None

    if not 1 <= limit <= maximum:
        raise ValueError(f"limit must be between 1 and {maximum}")
    return limit
