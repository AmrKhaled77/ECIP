from datetime import datetime
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from apps.climate_api.utils.fs_helper import safe_file_reference


@lru_cache(maxsize=4)
def _managed_raster_paths(base_dir):
    project_root = Path(base_dir).resolve()
    allowed_roots = (
        (project_root / "uploads").resolve(),
    )
    return project_root, allowed_roots


def resolve_managed_raster_path(raw_path):
    project_root, allowed_roots = _managed_raster_paths(str(settings.BASE_DIR))
    normalized = str(raw_path or "").strip().replace("\\", "/")
    if not normalized:
        return None, "missing"

    # Raster paths have been stored both relative to BASE_DIR and as absolute
    # Windows paths. Normalize either format by taking the path from the
    # managed uploads directory onward; this also works when the stored path
    # uses POSIX separators on Windows.
    parts = [part for part in normalized.split("/") if part]
    uploads_index = next(
        (index for index, part in enumerate(parts) if part.casefold() == "uploads"),
        None,
    )
    if uploads_index is None:
        return None, "outside_allowed_roots"

    relative_parts = parts[uploads_index:]
    candidate = project_root.joinpath(*relative_parts)
    # Older seed runs used uploads as the storage root and kept the original
    # uploads/risk_rasters/pre_loaded reference in the database.
    if relative_parts[:3] == ["uploads", "risk_rasters", "pre_loaded"] and not candidate.exists():
        candidate = project_root.joinpath("uploads", *relative_parts)

    try:
        resolved = candidate.resolve(strict=True)
    except (FileNotFoundError, NotADirectoryError):
        return None, "missing"
    except (OSError, RuntimeError, ValueError):
        return None, "invalid_path"

    if not any(resolved == root or root in resolved.parents for root in allowed_roots):
        return None, "outside_allowed_roots"

    return resolved, ""


def preview_url_for_layer(request, layer, raster_path_is_managed):
    raw = str(layer.preview_url or "").strip()
    if raw:
        if raw.startswith(("http://", "https://")):
            return raw
        if request is not None:
            return request.build_absolute_uri(raw)

    if request is not None and raster_path_is_managed:
        version = (
            int(layer.updated_at.timestamp())
            if layer.updated_at
            else int(datetime.now().timestamp())
        )
        return request.build_absolute_uri(
            f"/api/v1/risk-rasters/layer/{layer.id}/preview.png?v={version}"
        )

    return raw


def _common_layer_fields(layer):
    return {
        "id": layer.id,
        "sector_code": layer.sector_code,
        "sector_name_ar": layer.sector_name_ar,
        "sector_name_en": layer.sector_name_en,
        "subsector_code": layer.subsector_code,
        "subsector_name_ar": layer.subsector_name_ar,
        "subsector_name_en": layer.subsector_name_en,
        "hazard_code": layer.hazard_code,
        "hazard_name_ar": layer.hazard_name_ar,
        "hazard_name_en": layer.hazard_name_en,
        "year": layer.year,
        "scenario": layer.scenario,
        "temporal_resolution": layer.temporal_resolution,
        "source_file_name": layer.source_file_name,
        "raster_path":layer.raster_file_path,
    }


def layer_to_dict(layer, request=None):
    _, path_error = resolve_managed_raster_path(layer.raster_file_path)
    return {
        **_common_layer_fields(layer),
        "preview_url": preview_url_for_layer(request, layer, not path_error),
        "raster_file_exists": not path_error,
        "crs": layer.crs,
        "dtype": layer.dtype,
        "width": layer.width,
        "height": layer.height,
        "pixel_size_x": layer.pixel_size_x,
        "pixel_size_y": layer.pixel_size_y,
        "nodata_value": layer.nodata_value,
        "raw_min": layer.raw_min,
        "raw_max": layer.raw_max,
        "raw_mean": layer.raw_mean,
        "raw_std": layer.raw_std,
        "value_scale": layer.value_scale,
        "scaled_min": layer.scaled_min,
        "scaled_max": layer.scaled_max,
        "scaled_mean": layer.scaled_mean,
        "scaled_std": layer.scaled_std,
        "bounds": layer.bounds_json,
        "leaflet_bounds": (
            [
                [layer.bounds_json[1], layer.bounds_json[0]],
                [layer.bounds_json[3], layer.bounds_json[2]],
            ]
            if isinstance(layer.bounds_json, list) and len(layer.bounds_json) == 4
            else None
        ),
        "classification": layer.classification_json,
        "metadata": layer.metadata_json,
        "is_active": layer.is_active,
        "updated_at": layer.updated_at.isoformat() if layer.updated_at else None,
    }


def catalog_layer_to_dict(layer):
    raster_path, path_error = resolve_managed_raster_path(layer.raster_file_path)
    metadata = layer.metadata_json if isinstance(layer.metadata_json, dict) else {}
    uploaded_by = metadata.get("uploaded_by") or metadata.get("uploaded_by_username") or ""

    summary_count = getattr(layer, "governorate_summary_count", None)
    if summary_count is None:
        summary_count = layer.governorate_summaries.count()

    return {
        **_common_layer_fields(layer),
        "safe_file_reference": safe_file_reference(layer),
        "raster_file_exists": not path_error and bool(raster_path),
        "raster_file_status": path_error or "ok",
        "crs": layer.crs,
        "dtype": layer.dtype,
        "width": layer.width,
        "height": layer.height,
        "scaled_min": layer.scaled_min,
        "scaled_max": layer.scaled_max,
        "is_active": layer.is_active,
        "status": metadata.get("status")
        or ("published" if layer.is_active else "stored_not_published"),
        "uploaded_by": uploaded_by,
        "governorate_summary_count": summary_count,
        "created_at": layer.created_at.isoformat() if layer.created_at else None,
        "updated_at": layer.updated_at.isoformat() if layer.updated_at else None,
    }


def list_layers_payload(queryset, limit, serializer, **metadata):
    return {
        "ok": True,
        "count": queryset.count(),
        "layers": [serializer(layer) for layer in queryset[:limit]],
        **metadata,
    }
