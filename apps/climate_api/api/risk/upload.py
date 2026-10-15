"""Risk layer upload endpoint.

Phase 2 behavior: the GeoTIFF is validated, stored in a private backend folder,
and its metadata is saved to PostgreSQL. The layer is NOT published on the map
(`is_active=False`, no preview URL).
"""
import logging
from pathlib import Path


from django.db import connection
from django.http import JsonResponse
from rest_framework.decorators import api_view

from apps.climate_api.utils.risk.raster_helper import classification, read_raster_metadata
from apps.climate_api.utils.risk.risk_helpers import  _json_error, auth_user
from apps.climate_api.utils.risk.risk_validation import  validate_request, UploadValidationError
from apps.climate_api.utils.fs_helper import remove_quietly,relative_path,save_upload,get_project_root
from apps.climate_api.services.queries import upsert_layer




logger = logging.getLogger(__name__)

# Metadata keys that map 1:1 onto RiskGeoTIFFLayer model fields.
RASTER_MODEL_FIELDS = (
    "crs", "dtype", "width", "height",
    "pixel_size_x", "pixel_size_y", "nodata_value",
    "raw_min", "raw_max", "raw_mean", "raw_std",
    "scaled_min", "scaled_max", "scaled_mean", "scaled_std",
    "bounds_json", "transform_json",
)

# Metadata keys echoed back in the API response.
RESPONSE_META_FIELDS = (
    "crs", "dtype", "width", "height",
    "raw_min", "raw_max", "raw_mean", "raw_std",
    "scaled_min", "scaled_max", "scaled_mean", "scaled_std",
)


@api_view(["POST"])
def upload_risk_raster(request):
    # check user authentication and permissions
    ok, error = auth_user(request)
    if not ok:
        return error
# validate the request and parse the form
    try:
        form = validate_request(request)
    except UploadValidationError as exc:
        return _json_error(str(exc))

    project_root = get_project_root()
    scale_factor = form["scale_factor"]

    #  Store the file ------------------------------------------------------
    tif_path, stored_name = save_upload(form, project_root)

    #  Read + validate raster metadata -------------------------------------
    try:
        meta = read_raster_metadata(tif_path, scale_factor)
    except RuntimeError as exc:
        remove_quietly(tif_path)
        return _json_error(str(exc), status=400, message_en=str(exc))
    except Exception:
        remove_quietly(tif_path)
        logger.exception("Could not read uploaded risk GeoTIFF metadata.")
        msg = "Could not read GeoTIFF metadata. Check that the file is a valid raster."
        return _json_error(msg, status=400, message_en=msg)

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
        "raster_file_path": raster_rel_path,
        "preview_url": "",  # Phase 2 generates no public preview.
        "value_scale": scale_factor,
        "classification_json": classes,
        "metadata_json": {
            "phase": 2,
            "status": "stored_not_published",
            "source": "user_upload",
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
        # Critical Phase 2 behaviour: stored in DB but hidden from map endpoints.
        "is_active": False,
        **{key: meta[key] for key in RASTER_MODEL_FIELDS},
    }

    try:
        layer, created, old_path = upsert_layer(lookup, values)
    except Exception:
        remove_quietly(tif_path)
        logger.exception("Could not save uploaded risk GeoTIFF record.")
        msg = "Could not save the risk raster record to PostgreSQL ecip_db."
        return _json_error(msg, status=500, message_en=msg)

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
            "message": (
                "Risk raster uploaded and stored in PostgreSQL / ecip_db "
                "without publishing it on the map."
            ),
            "phase": 2,
            "status": "stored_not_published",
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
            "is_active": False,
            "preview_url": "",
        },
        json_dumps_params={"ensure_ascii": False},
    )