import re
import math
from pathlib import Path

from django.conf import settings

from apps.climate_api.models.risk import SectorRiskCategory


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
    raw_sector_id = post.get("sector_id") or post.get("sector")
    raw_subsector_id = post.get("subsector_id") or post.get("subsector")
    year = parse_year(post.get("year"))

    if not raw_sector_id:
        raise UploadValidationError("Sector ID is required.")
    if not raw_subsector_id:
        raise UploadValidationError("Subsector ID is required.")
    if year is None:
        raise UploadValidationError(
            "Year is required and must be a whole year between 1901 and 2100."
        )

    try:
        sector_id = int(raw_sector_id)
        subsector_id = int(raw_subsector_id)
    except (TypeError, ValueError):
        raise UploadValidationError("Sector and subsector IDs must be integers.") from None

    try:
        sector_category = SectorRiskCategory.objects.get(pk=sector_id)
    except SectorRiskCategory.DoesNotExist:
        raise UploadValidationError("The selected sector ID does not exist.") from None

    try:
        subsector_category = SectorRiskCategory.objects.get(pk=subsector_id)
    except SectorRiskCategory.DoesNotExist:
        raise UploadValidationError("The selected subsector ID does not exist.") from None

    parent_id = subsector_category.parent_id
    visited_ids = {subsector_category.pk}
    belongs_to_sector = False
    while parent_id is not None:
        if parent_id == sector_category.pk:
            belongs_to_sector = True
            break
        if parent_id in visited_ids:
            break
        visited_ids.add(parent_id)
        try:
            parent_id = SectorRiskCategory.objects.get(pk=parent_id).parent_id
        except SectorRiskCategory.DoesNotExist:
            break

    if not belongs_to_sector:
        raise UploadValidationError(
            "The selected subsector does not belong to the selected sector."
        )
    if(year>2024):
        scenario = post_str(post, "scenario", "future")
    else:
        scenario = post_str(post, "scenario", "historical")

    return {
        "tif_file": tif_file,
        "original_name": original_name,
        "ext": ext,
        "sector": str(sector_category.pk),
        "subsector": str(subsector_category.pk),
        "year": year,
        "scenario": scenario,
        "hazard": clean_code(post.get("hazard"), DEFAULT_HAZARD_CODE),
        "temporal_resolution": post_str(
            post, "temporal_resolution", DEFAULT_TEMPORAL_RESOLUTION
        ),
        "scale_factor": parse_scale_factor(post.get("scale_factor")),
        "sector_name_ar": sector_category.name_ar,
        "sector_name_en": sector_category.name_en,
        "subsector_name_ar": subsector_category.name_ar,
        "subsector_name_en": subsector_category.name_en,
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
        elif field == "scenario":
            filters["scenario__iexact"] = normalized
            continue

        filters[field] = normalized

    for param, field in (
        ("sector_id", "sector_code"),
        ("subsector_id", "subsector_code"),
    ):
        raw_id = request.query_params.get(param)
        if raw_id is None or not raw_id.strip():
            continue
        try:
            category_id = int(raw_id)
        except ValueError:
            raise ValueError(f"{param} must be an integer") from None
        if category_id < 1:
            raise ValueError(f"{param} must be a positive integer")

        try:
            category = SectorRiskCategory.objects.get(pk=category_id)
        except SectorRiskCategory.DoesNotExist:
            raise ValueError(f"{param} does not match an existing sector") from None

        # Older layers store category codes, while uploads may store category IDs.
        filters[f"{field}__in"] = sorted({str(category.pk), category.code})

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
