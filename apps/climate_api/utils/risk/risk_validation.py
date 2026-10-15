import re

from click import Path

from apps.climate_api.api.risk.upload import UploadValidationError
from config import settings

class UploadValidationError(Exception):
    def __init__(self, message, statusCode):
        super().__init__(message ,statusCode=400)
        self.message_en = message
        self.statusCode =statusCode


MAX_RISK_RASTER_UPLOAD_SIZE = int(settings.ECIP_MAX_RISK_RASTER_UPLOAD_SIZE or 100 * 1024 * 1024)  # 100 MB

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
        if raw >2100 or raw < 1901:
            return None
        return int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return None


def parse_scale_factor(raw):
    if raw is None or not str(raw).strip():
        return 1.0
    try:
        return float(str(raw).strip())
    except ValueError:
        raise UploadValidationError("scale_factor must be a number.",404)


def get_uploaded_file(request):
    for name in FILE_FIELD_NAMES:
        f = request.FILES.get(name)
        if f:
            return f
    return None


def validate_request(request):
    """Validate the request and return every value the view needs."""
    tif_file = get_uploaded_file(request)
    if not tif_file:
        raise UploadValidationError("Please choose a GeoTIFF file (.tif or .tiff).",404)

    if tif_file.size > MAX_RISK_RASTER_UPLOAD_SIZE:
        max_mb = MAX_RISK_RASTER_UPLOAD_SIZE // (1024 * 1024)
        raise UploadValidationError(
            f"GeoTIFF file is too large. Maximum allowed size is {max_mb} MB.",405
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
        raise UploadValidationError("Sector is required.",404)
    if not subsector:
        raise UploadValidationError("Subsector is required.",404)
    if year is None:
        raise UploadValidationError(
            "Year is required and must be numeric, for example 2050.",404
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

