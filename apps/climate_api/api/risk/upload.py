import logging
import math
from pathlib import Path


from django.db import connection, transaction
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes

from apps.climate_api.api.auth.permissions import IsAdminOrSuperAdmin, is_super_admin
from apps.climate_api.utils.risk.raster_helper import classification, read_raster_metadata
from apps.climate_api.utils.risk.risk_helpers import resolve_managed_raster_path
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
from apps.climate_api.models import UploadHistoryRow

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


def approve_pending_risk_upload(upload, approved_by):
    pending = upload.import_metadata_json.get("pending_risk_layer")
    if not isinstance(pending, dict):
        raise ValueError("Pending risk upload metadata is missing.")

    lookup = pending.get("lookup")
    values = pending.get("values")
    if not isinstance(lookup, dict) or not isinstance(values, dict):
        raise ValueError("Pending risk upload metadata is invalid.")
    raster_rel_path = values.get("raster_file_path")
    if not isinstance(raster_rel_path, str) or not raster_rel_path:
        raise ValueError("The staged risk raster path is missing.")
    raster_path = Path(raster_rel_path)
    if not raster_path.is_absolute():
        raster_path = get_project_root() / raster_path
    if not raster_path.is_file():
        raise ValueError("The staged risk raster file is no longer available.")

    metadata = values.get("metadata_json")
    if not isinstance(metadata, dict):
        raise ValueError("Pending risk layer metadata is invalid.")
    values["is_active"] = True
    values["metadata_json"] = {
        **metadata,
        "status": "published",
        "approved_by": approved_by.get_username(),
    }

    old_path = None
    try:
        with transaction.atomic():
            layer, created, old_path = upsert_layer(lookup, values)
            upload.reference_id = layer.pk
            upload.is_replacement = not created
            upload.is_imported = True
            upload.is_active = True
            upload.rows_imported = 1
            upload.imported_at = timezone.now()
            upload.import_metadata_json = {
                "approval_status": "approved",
                "approved_by": approved_by.get_username(),
            }
            upload.save(update_fields=[
                "reference_id", "is_replacement", "is_imported", "is_active",
                "rows_imported", "imported_at", "import_metadata_json",
            ])
            upload.rows.all().delete()
            UploadHistoryRow.objects.create(
                upload=upload,
                row_number=1,
                row_data=risk_layer_history_row(layer),
            )
    except Exception:
        logger.exception("Could not approve pending risk GeoTIFF upload %s.", upload.pk)
        raise

    if old_path and old_path != layer.raster_file_path:
        def cleanup_replaced_raster():
            old = Path(old_path)
            if not old.is_absolute():
                old = get_project_root() / old
            if old.is_file():
                remove_quietly(old)

        transaction.on_commit(cleanup_replaced_raster)
    return layer


def pending_risk_upload_history_row(upload):
    """Return the staged raster summary in the same shape as its history row."""
    pending = upload.import_metadata_json.get("pending_risk_layer")
    if not isinstance(pending, dict):
        raise ValueError("Pending risk upload metadata is missing.")
    lookup = pending.get("lookup")
    values = pending.get("values")
    if not isinstance(lookup, dict) or not isinstance(values, dict):
        raise ValueError("Pending risk upload metadata is invalid.")

    def finite(value):
        if value is None:
            return None
        number = float(value)
        return number if math.isfinite(number) else None

    return {
        "layer_id": None,
        "sector_code": lookup.get("sector_code"),
        "sector_name": values.get("sector_name_en"),
        "subsector_code": lookup.get("subsector_code"),
        "subsector_name": values.get("subsector_name_en"),
        "hazard_code": lookup.get("hazard_code"),
        "hazard_name": values.get("hazard_name_en"),
        "year": lookup.get("year"),
        "scenario": lookup.get("scenario"),
        "temporal_resolution": values.get("temporal_resolution"),
        "source_file_name": values.get("source_file_name"),
        "crs": values.get("crs"),
        "width": values.get("width"),
        "height": values.get("height"),
        "raw_min": finite(values.get("raw_min")),
        "raw_max": finite(values.get("raw_max")),
        "raw_mean": finite(values.get("raw_mean")),
        "scaled_min": finite(values.get("scaled_min")),
        "scaled_max": finite(values.get("scaled_max")),
        "scaled_mean": finite(values.get("scaled_mean")),
    }


def pending_risk_upload_preview_image(upload):
    """Render a small, authenticated preview of a staged GeoTIFF raster."""
    pending = upload.import_metadata_json.get("pending_risk_layer")
    values = pending.get("values") if isinstance(pending, dict) else None
    if not isinstance(values, dict):
        return json_error("Pending risk upload metadata is invalid.", status=409)

    raster_path, path_error = resolve_managed_raster_path(values.get("raster_file_path"))
    if path_error:
        return json_error("The staged risk raster file is no longer available.", status=404)

    try:
        import io

        import numpy as np
        import rasterio
        from PIL import Image
        from rasterio.enums import Resampling
    except Exception:
        return json_error("Raster preview dependencies are missing.", status=500)

    try:
        with rasterio.open(raster_path) as source:
            max_side = 1600
            scale = min(1.0, max_side / max(source.width, source.height))
            width = max(1, int(round(source.width * scale)))
            height = max(1, int(round(source.height * scale)))
            raster = source.read(
                1,
                out_shape=(height, width),
                masked=True,
                resampling=Resampling.nearest,
            ).astype("float64")

        raster *= float(values.get("value_scale") or 1.0)
        mask = np.ma.getmaskarray(raster) | ~np.isfinite(raster.filled(np.nan))
        valid = raster.compressed()
        if valid.size == 0:
            return json_error("Raster contains no valid values.", status=400)

        minimum = values.get("scaled_min")
        maximum = values.get("scaled_max")
        minimum = float(valid.min()) if minimum is None else float(minimum)
        maximum = float(valid.max()) if maximum is None else float(maximum)
        if maximum <= minimum:
            maximum = minimum + 1.0

        default_colors = ["#22c55e", "#84cc16", "#facc15", "#f97316", "#dc2626"]
        classes = values.get("classification_json")
        classes = classes if isinstance(classes, list) else []
        palette = []
        for index in range(5):
            color = classes[index].get("color") if index < len(classes) and isinstance(classes[index], dict) else None
            color = str(color or default_colors[index]).strip().lstrip("#")
            if len(color) != 6:
                color = default_colors[index].lstrip("#")
            palette.append([int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16), 210])

        values_array = raster.filled(minimum)
        indices = np.floor(((values_array - minimum) / (maximum - minimum)) * 5.0).astype(np.int16)
        indices = np.clip(indices, 0, 4)
        rgba = np.asarray(palette, dtype=np.uint8)[indices]
        rgba[mask] = [0, 0, 0, 0]
        image = Image.fromarray(rgba, mode="RGBA")
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=True)

        response = HttpResponse(buffer.getvalue(), content_type="image/png")
        response["Cache-Control"] = "private, no-store"
        response["X-ECIP-Upload"] = str(upload.pk)
        return response
    except Exception:
        logger.exception("Could not build preview for pending risk upload %s.", upload.pk)
        return json_error("Could not build the raster preview.", status=500)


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

    publish_immediately = is_super_admin(request.user)
    values = {
        "sector_name_ar": form["sector_name_ar"],
        "sector_name_en": form["sector_name_en"],
        "subsector_name_ar": form["subsector_name_ar"],
        "subsector_name_en": form["subsector_name_en"],
        "hazard_name_ar": form["hazard_name_ar"],
        "hazard_name_en": form["hazard_name_en"],
        "temporal_resolution": form["temporal_resolution"],
        "source_file_name": form["original_name"],
        "is_active": publish_immediately,
        "scenario": form["scenario"],
        "raster_file_path": raster_rel_path,
        "preview_url":"",  
        "value_scale": scale_factor,
        "classification_json": classes,
        "metadata_json": {
            "phase": 2,
            "status": "published" if publish_immediately else "pending_approval",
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

    if not publish_immediately:
        try:
            history = record_file_upload(
                user=request.user,
                upload_type="risk_geotiff",
                original_filename=form["original_name"],
                stored_filename=stored_name,
                import_metadata={
                    "approval_status": "pending",
                    "pending_risk_layer": {"lookup": lookup, "values": values},
                },
            )
        except Exception:
            remove_quietly(tif_path)
            logger.exception("Could not save pending risk GeoTIFF upload.")
            msg = "Could not save the pending risk raster upload."
            return json_error(msg, status=500, message_en=msg)

        return JsonResponse(
            {
                "ok": True,
                "message": "Risk raster submitted for super admin approval.",
                "status": "pending_approval",
                "upload_id": history.pk,
                "is_active": False,
                "sector": form["sector"],
                "sector_name_ar": form["sector_name_ar"],
                "subsector": form["subsector"],
                "subsector_name_ar": form["subsector_name_ar"],
                "year": form["year"],
                "scenario": form["scenario"],
                "source_file_name": form["original_name"],
                **{key: meta[key] for key in RESPONSE_META_FIELDS},
                "classification": classes,
            },
            status=202,
            json_dumps_params={"ensure_ascii": False},
        )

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
                is_active=True,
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
