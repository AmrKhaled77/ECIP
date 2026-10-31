import logging
from pathlib import Path


from django.db import connection, transaction
from django.http import JsonResponse
from rest_framework.decorators import api_view, permission_classes

from apps.climate_api.api.auth.permissions import IsAdminOrSuperAdmin
from apps.climate_api.utils.risk.raster_helper import classification, read_raster_metadata
from apps.climate_api.utils.helpers import json_error
from apps.climate_api.utils.risk.risk_validation import (
    UploadValidationError,
    validate_upload_request,
)
from apps.climate_api.utils.fs_helper import (
    get_project_root,
    relative_path,
    remove_quietly,
    save_upload,
)
from apps.climate_api.services.queries import upsert_layer
from apps.climate_api.services.upload_history import record_file_upload, risk_layer_history_row

logger = logging.getLogger(__name__)

RASTER_MODEL_FIELDS = (
    "crs", "dtype", "width", "height",
    "pixel_size_x", "pixel_size_y", "nodata_value",
    "raw_min", "raw_max", "raw_mean", "raw_std",
    "scaled_min", "scaled_max", "scaled_mean", "scaled_std",
    "bounds_json", "transform_json",
)

RESPONSE_META_FIELDS = (
    "crs", "dtype", "width", "height",
    "raw_min", "raw_max", "raw_mean", "raw_std",
    "scaled_min", "scaled_max", "scaled_mean", "scaled_std",
)


@api_view(["POST"])
@permission_classes([IsAdminOrSuperAdmin])
def upload_risk_raster(request):
# validate the request and parse the form
    try:
        form = validate_upload_request(request)
    except UploadValidationError as exc:
        return json_error(str(exc), status=exc.status_code)

    project_root = get_project_root()
    scale_factor = form["scale_factor"]

    #  Store the file ------------------------------------------------------
    tif_path, stored_name = save_upload(form, project_root)

    #  Read + validate raster metadata -------------------------------------
    try:
        meta = read_raster_metadata(tif_path, scale_factor)
    except RuntimeError as exc:
        remove_quietly(tif_path)
        return json_error(str(exc), status=400, message_en=str(exc))
    except Exception:
        remove_quietly(tif_path)
        logger.exception("Could not read uploaded risk GeoTIFF metadata.")
        msg = "Could not read GeoTIFF metadata. Check that the file is a valid raster."
        return json_error(msg, status=400, message_en=msg)

    raster_rel_path = relative_path(tif_path, project_root)
    classes = classification(meta["scaled_min"], meta["scaled_max"])

    # 3. Save to the database ------------------------------------------------
    lookup = {
        "sector_code": form["sector"],
        "subsector_code": form["subsector"],
        "hazard_code": form["hazard"],
        "year": form["year"],
        "scenario": form["scenario"],
    }

    values = {
        "sector_name_ar": form["sector_name_ar"],
        "sector_name_en": form["sector_name_en"],
        "subsector_name_ar": form["subsector_name_ar"],
        "subsector_name_en": form["subsector_name_en"],
        "hazard_name_ar": form["hazard_name_ar"],
        "hazard_name_en": form["hazard_name_en"],
        "temporal_resolution": form["temporal_resolution"],
        "source_file_name": form["original_name"],
        "is_active":True,
        "scenario": form["scenario"],
        "raster_file_path": raster_rel_path,
        "preview_url":"",  
        "value_scale": scale_factor,
        "classification_json": classes,
        "metadata_json": {
            "phase": 2,
            "status": "published",
            "source": "user_upload",
            "uploaded_by": request.user.get_username(),
            "uploaded_by_name": " ".join(
                part for part in (request.user.first_name, request.user.last_name) if part
            ),
            "original_file_name": form["original_name"],
            "stored_file_name": stored_name,
            "raster_rel_path": raster_rel_path,
            "valid_pixel_count": meta["valid_pixel_count"],
            "crs": meta["crs"],
            "width": meta["width"],
            "height": meta["height"],
            "pixel_size_x": meta["pixel_size_x"],
            "pixel_size_y": meta["pixel_size_y"],
            "nodata_value": meta["nodata_value"],
            "scale_factor": scale_factor,
        },
        **{key: meta[key] for key in RASTER_MODEL_FIELDS},
    }

    try:
        with transaction.atomic():
            layer, created, old_path = upsert_layer(lookup, values)
            record_file_upload(
                user=request.user,
                upload_type="risk_geotiff",
                original_filename=form["original_name"],
                stored_filename=stored_name,
                reference_id=layer.pk,
                is_imported=True,
                rows=[risk_layer_history_row(layer)],
            )
    except Exception:
        remove_quietly(tif_path)
        logger.exception("Could not save uploaded risk GeoTIFF record.")
        msg = "Could not save the risk raster record to PostgreSQL ecip_db."
        return json_error(msg, status=500, message_en=msg)

    # 4. Clean up the raster this upload replaced ----------------------------
    if old_path and old_path != raster_rel_path:
        old = Path(old_path)
        if not old.is_absolute():
            old = project_root / old
        if old.is_file():
            remove_quietly(old)

    # 5. Respond -------------------------------------------------------------
    return JsonResponse(
        {
            "ok": True,
            "message": "Risk raster uploaded and published to the map.",
            "phase": 2,
            "status": "published" if layer.is_active else "stored_not_published",
            "created": created,
            "layer_id": layer.pk,
            "db_engine": connection.vendor,
            "db_name": connection.settings_dict.get("NAME"),
            "sector": form["sector"],
            "sector_name_ar": form["sector_name_ar"],
            "subsector": form["subsector"],
            "subsector_name_ar": form["subsector_name_ar"],
            "year": form["year"],
            "scenario": form["scenario"],
            "source_file_name": form["original_name"],
            **{key: meta[key] for key in RESPONSE_META_FIELDS},
            "classification": classes,
            "is_active": layer.is_active,
            "preview_url": (
                request.build_absolute_uri(
                    f"/api/v1/risk-rasters/layer/{layer.id}/preview.png"
                )
                if layer.is_active
                else ""
            ),
        },
        json_dumps_params={"ensure_ascii": False},
    )
