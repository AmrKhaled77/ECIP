"""NetCDF upload + import: upload-netcdf/ , import-netcdf/"""
import logging
import os
import uuid
from pathlib import Path as _Path

import numpy as np
import xarray as xr
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import transaction
from django.utils import timezone
from django.utils.text import get_valid_filename
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.climate_api.models import (  # عدّل اسم الـ app لو مختلف
    ClimateObservation,
    ClimateVariable,
    FutureClimateObservation,
    Governorate,
    UploadHistory,
    UploadHistoryRow,
)
from apps.climate_api.services.availability_catalog import (
    refresh_future_series,
    refresh_historical_scope,
)
from apps.climate_api.api.auth.permissions import IsAdminOrSuperAdmin, user_role
from apps.climate_api.services.upload_history import record_file_upload
from .netcdf_core import (  # لو مش جوه package خليها: from netcdf_core import
    build_converter,
    candidate_variables,
    choose_agg,
    describe_variable,
    detect_axes,
    detect_target,
    extract_metadata,
    extract_points,
    infer_variable_name,
    nearest_points,
    time_info,
)

logger = logging.getLogger(__name__)

UPLOAD_DIR = os.path.join(settings.BASE_DIR, "uploads")
BATCH_SIZE = 5000
NETCDF_EXTENSIONS = {".nc", ".nc4", ".cdf"}

if not os.path.exists(UPLOAD_DIR):
    os.makedirs(UPLOAD_DIR)

upload_storage = FileSystemStorage(location=UPLOAD_DIR)


# ----------------------------------------------------------------------
# Upload
# ----------------------------------------------------------------------
def _validate_uploaded_file(uploaded_file, allowed_extensions, allowed_magic=None):
    suffix = _Path(uploaded_file.name).suffix.lower()
    if suffix not in allowed_extensions:
        return f"Only {', '.join(sorted(allowed_extensions))} files are allowed."

    if allowed_magic:
        header = uploaded_file.read(8)
        uploaded_file.seek(0)
        if not any(header.startswith(signature) for signature in allowed_magic):
            return "File content does not match the expected format."

    return None


def _safe_upload_name(original_name):
    suffix = _Path(original_name).suffix.lower()
    stem = get_valid_filename(_Path(original_name).stem)[:80] or "upload"
    return f"{stem}-{uuid.uuid4().hex}{suffix}"


@api_view(["POST"])
@permission_classes([IsAdminOrSuperAdmin])
def upload_netcdf(request):
    uploaded_file = request.FILES.get("file")

    if not uploaded_file:
        return Response({"error": "No file uploaded"}, status=400)

    validation_error = _validate_uploaded_file(
        uploaded_file,
        {".nc", ".nc4", ".cdf"},
        allowed_magic=(b"CDF", b"\x89HDF"),
    )
    if validation_error:
        return Response({"error": validation_error}, status=400)

    safe_name = _safe_upload_name(uploaded_file.name)
    saved_name = upload_storage.save(safe_name, uploaded_file)
    file_path = upload_storage.path(saved_name)

    try:
        with xr.open_dataset(file_path) as ds:
            variables = list(ds.data_vars.keys())
            dimensions = dict(ds.sizes)
            coordinates = list(ds.coords.keys())

        try:
            record_file_upload(
                user=request.user,
                upload_type="climate_netcdf",
                original_filename=_Path(uploaded_file.name).name,
                stored_filename=saved_name,
            )
        except Exception:
            upload_storage.delete(saved_name)
            logger.exception("Could not record the NetCDF upload history.")
            return Response({"error": "Could not save the upload history."}, status=500)

        return Response({
            "status": "success",
            "filename": saved_name,
            "original_filename": uploaded_file.name,
            "variables": variables,
            "dimensions": dimensions,
            "coordinates": coordinates,
        })

    except Exception as e:
        upload_storage.delete(saved_name)
        return Response({
            "status": "error",
            "message": str(e)
        }, status=500)


# ----------------------------------------------------------------------
# Import to DB
# ----------------------------------------------------------------------
def _flush(target, batch):
    model = ClimateObservation if target == "historical" else FutureClimateObservation
    model.objects.bulk_create(batch, batch_size=BATCH_SIZE, ignore_conflicts=True)


def _as_list(v):
    if v is None:
        return None
    return list(v) if isinstance(v, (list, tuple)) else [v]


def _draft_row(target, resolution, governorate, variable, year, month, day, hour, value,
               source, data_mode, family, scenario, model_name, member, unit,
               method, data_quality):
    """Return a database-shaped row for the import review table."""
    if target == "historical":
        return {
            "governorate": governorate.code,
            "variable": variable.code,
            "year": year,
            "month": month,
            "value": value,
            "source": source,
            "data_mode": data_mode,
        }
    return {
        "geography_type": "governorate",
        "geography_code": governorate.code,
        "geography_name_ar": governorate.name_ar,
        "geography_name_en": governorate.name_en,
        "geography_name_fr": governorate.name_fr,
        "scenario_family": family,
        "scenario": scenario,
        "model_name": model_name,
        "ensemble_member": member,
        "temporal_resolution": resolution,
        "year": year,
        "month": month,
        "day": day if resolution in ("daily", "hourly") else None,
        "hour": hour if resolution == "hourly" else None,
        "value": value,
        "unit": unit,
        "source": source,
        "method": method,
        "data_quality": data_quality,
        "variable": variable.code,
    }


def _prepare_approved_rows(rows, target, resolution, planned_codes, governorates):
    """Validate user-edited periods and values while retaining planned metadata."""
    if not isinstance(rows, list):
        raise ValueError("rows must be a list of reviewed rows")

    expected = (
        {"governorate", "variable", "year", "month", "value", "source", "data_mode"}
        if target == "historical"
        else {
            "geography_type", "geography_code", "geography_name_ar", "geography_name_en",
            "geography_name_fr", "scenario_family", "scenario", "model_name",
            "ensemble_member", "temporal_resolution", "year", "month", "day", "hour",
            "value", "unit", "source", "method", "data_quality", "variable",
        }
    )
    prepared = []
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or set(row) != expected:
            raise ValueError(f"Reviewed row {index} has an invalid column set")

        variable_code = row.get("variable")
        governorate_code = row.get("governorate") if target == "historical" else row.get("geography_code")
        if variable_code not in planned_codes:
            raise ValueError(f"Reviewed row {index} has an unknown variable")
        if governorate_code not in governorates:
            raise ValueError(f"Reviewed row {index} has an unknown governorate")
        if target == "future" and row.get("geography_type") != "governorate":
            raise ValueError(f"Reviewed row {index} has an unsupported geography type")
        if target == "future" and row.get("temporal_resolution") != resolution:
            raise ValueError(f"Reviewed row {index} has an invalid temporal resolution")

        try:
            year = int(row["year"])
            month = int(row["month"])
            value = float(row["value"])
            if isinstance(row["value"], bool):
                raise ValueError
            if isinstance(row["year"], bool) or year != row["year"]:
                raise ValueError
            if isinstance(row["month"], bool) or month != row["month"]:
                raise ValueError
            if not np.isfinite(value):
                raise ValueError
            if year < 1 or year > 2_147_483_647 or month < 1 or month > 12:
                raise ValueError
            day = row.get("day") if target == "future" else None
            hour = row.get("hour") if target == "future" else None
            if resolution in ("daily", "hourly"):
                day = int(day)
                if isinstance(row["day"], bool) or day != row["day"]:
                    raise ValueError
                date(year, month, day)
            elif target == "future" and (day is not None or hour is not None):
                raise ValueError
            if resolution == "hourly":
                hour = int(hour)
                if isinstance(row["hour"], bool) or hour != row["hour"] or not 0 <= hour <= 23:
                    raise ValueError
            elif target == "future" and hour is not None:
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"Reviewed row {index} has an invalid date or value")

        prepared.append({
            "variable": variable_code,
            "governorate": governorate_code,
            "year": year,
            "month": month,
            "day": day,
            "hour": hour,
            "value": value,
        })
    return prepared


def _prepare_review_changes(row_edits, deleted_row_ids, target, resolution, planned_codes):
    """Validate compact edits/removals keyed by their stable preview row IDs."""
    if not isinstance(row_edits, list) or not isinstance(deleted_row_ids, list):
        raise ValueError("row_edits and deleted_row_ids must be lists")

    edits = {}
    for edit in row_edits:
        if not isinstance(edit, dict) or set(edit) != {"id", "variable", "changes"}:
            raise ValueError("Each row edit must contain id, variable, and changes")
        row_id = edit["id"]
        variable = edit["variable"]
        changes = edit["changes"]
        if isinstance(row_id, bool) or not isinstance(row_id, int) or row_id < 1:
            raise ValueError("Reviewed row IDs must be positive integers")
        if row_id in edits:
            raise ValueError(f"Reviewed row {row_id} has duplicate edits")
        if not isinstance(variable, str) or variable not in planned_codes:
            raise ValueError(f"Reviewed row {row_id} has an unknown variable")
        if not isinstance(changes, dict) or not changes or not set(changes) <= {"year", "month", "day", "hour", "value"}:
            raise ValueError(f"Reviewed row {row_id} has unsupported changes")
        if "day" in changes and (target != "future" or resolution not in ("daily", "hourly")):
            raise ValueError(f"Reviewed row {row_id} cannot change day at this resolution")
        if "hour" in changes and (target != "future" or resolution != "hourly"):
            raise ValueError(f"Reviewed row {row_id} cannot change hour at this resolution")
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in changes.values()):
            raise ValueError(f"Reviewed row {row_id} has a non-numeric change")
        edits[row_id] = {"variable": variable, "changes": changes}

    deleted = set()
    for row_id in deleted_row_ids:
        if isinstance(row_id, bool) or not isinstance(row_id, int) or row_id < 1:
            raise ValueError("Deleted row IDs must be positive integers")
        if row_id in deleted:
            raise ValueError(f"Reviewed row {row_id} is listed for deletion more than once")
        deleted.add(row_id)
    if deleted.intersection(edits):
        raise ValueError("A reviewed row cannot be both edited and deleted")
    return edits, deleted


def _validate_reviewed_period(row_id, year, month, day, hour, value, target, resolution):
    try:
        checked_year = int(year)
        checked_month = int(month)
        checked_value = float(value)
        if isinstance(year, bool) or checked_year != year:
            raise ValueError
        if isinstance(month, bool) or checked_month != month:
            raise ValueError
        if isinstance(value, bool) or not np.isfinite(checked_value):
            raise ValueError
        if checked_year < 1 or checked_year > 2_147_483_647 or checked_month < 1 or checked_month > 12:
            raise ValueError
        if resolution in ("daily", "hourly"):
            checked_day = int(day)
            if isinstance(day, bool) or checked_day != day:
                raise ValueError
            date(checked_year, checked_month, checked_day)
        else:
            checked_day = None
        if resolution == "hourly":
            checked_hour = int(hour)
            if isinstance(hour, bool) or checked_hour != hour or not 0 <= checked_hour <= 23:
                raise ValueError
        else:
            checked_hour = None
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"Reviewed row {row_id} has an invalid date or value")
    return checked_year, checked_month, checked_day, checked_hour, checked_value


def _get_or_create_variable(spec, vars_by_code, vars_by_param, file_name, dry_run):
    """Existing variable with the same code is reused; otherwise create it (not in dry_run)."""
    existing = vars_by_code.get(spec["code"])
    if existing:
        return existing, False
    if dry_run:
        return ClimateVariable(**spec), True
    cv = ClimateVariable.objects.create(**spec)
    vars_by_code[cv.code] = cv
    vars_by_param[file_name.lower()] = cv
    return cv, True


def _resolve_files(data):
    """filename | filenames | all=true  ->  list of safe names inside uploads/."""
    if data.get("all"):
        _, files = upload_storage.listdir("")
        return sorted(f for f in files if _Path(f).suffix.lower() in NETCDF_EXTENSIONS)
    names = _as_list(data.get("filenames")) or _as_list(data.get("filename")) or []
    return names


def _save_import_history_rows(
    *, filename, now, target, resolution, source, data_mode, family,
    scenario, model_name, member, years, variable_codes,
):
    history = UploadHistory.objects.select_for_update().filter(
        upload_type=UploadHistory.UploadType.CLIMATE_NETCDF,
        stored_filename=filename,
    ).first()
    if history is None:
        return None

    history.rows.all().delete()
    if target == "historical":
        imported_rows = ClimateObservation.objects.filter(
            created_at=now,
            source=source,
            data_mode=data_mode,
            variable__code__in=variable_codes,
        ).select_related("governorate", "variable").order_by("pk")
    else:
        imported_rows = FutureClimateObservation.objects.filter(
            created_at=now,
            geography_type="governorate",
            scenario=scenario,
            model_name=model_name,
            ensemble_member=member,
            temporal_resolution=resolution,
            source=source,
            variable__code__in=variable_codes,
        ).select_related("variable").order_by("pk")

    snapshots = []
    row_number = 0
    for row in imported_rows.iterator(chunk_size=BATCH_SIZE):
        row_number += 1
        if target == "historical":
            row_data = {
                "record_id": row.pk,
                "geography_code": row.governorate.code,
                "geography_name": row.governorate.name_en,
                "variable_code": row.variable.code,
                "year": row.year,
                "month": row.month,
                "day": None,
                "hour": None,
                "value": float(row.value),
                "unit": row.variable.unit,
                "source": row.source,
                "data_mode": row.data_mode,
            }
        else:
            row_data = {
                "record_id": row.pk,
                "geography_code": row.geography_code,
                "geography_name": row.geography_name_en,
                "variable_code": row.variable.code,
                "year": row.year,
                "month": row.month,
                "day": row.day,
                "hour": row.hour,
                "value": float(row.value),
                "unit": row.unit,
                "scenario": row.scenario,
                "model_name": row.model_name,
                "ensemble_member": row.ensemble_member,
                "temporal_resolution": row.temporal_resolution,
                "source": row.source,
                "method": row.method,
                "data_quality": row.data_quality,
            }
        snapshots.append(UploadHistoryRow(
            upload=history,
            row_number=row_number,
            row_data=row_data,
        ))
        if len(snapshots) >= BATCH_SIZE:
            UploadHistoryRow.objects.bulk_create(snapshots, batch_size=BATCH_SIZE)
            snapshots = []
    if snapshots:
        UploadHistoryRow.objects.bulk_create(snapshots, batch_size=BATCH_SIZE)

    history.rows_imported = row_number
    history.is_imported = row_number > 0
    history.is_active = row_number > 0
    history.imported_at = now
    history.import_metadata_json = {
        "target": target,
        "resolution": resolution,
        "source": source,
        "data_mode": data_mode if target == "historical" else None,
        "scenario_family": family if target == "future" else None,
        "scenario": scenario if target == "future" else None,
        "model_name": model_name if target == "future" else None,
        "ensemble_member": member if target == "future" else None,
        "years": years,
        "variable_codes": variable_codes,
    }
    history.save(update_fields=[
        "is_imported", "is_active", "rows_imported", "imported_at", "import_metadata_json",
    ])
    return history.rows_imported


def _queue_netcdf_import_for_approval(filename, data, user):
    with transaction.atomic():
        upload = UploadHistory.objects.select_for_update().filter(
            upload_type=UploadHistory.UploadType.CLIMATE_NETCDF,
            stored_filename=filename,
            user=user,
        ).first()
        if upload is None:
            raise ValueError("You can only import a NetCDF file that you uploaded.")
        if upload.is_imported or upload.is_active:
            raise ValueError("This NetCDF upload has already been imported.")
        if upload.import_metadata_json.get("approval_status") == "pending":
            raise ValueError("This NetCDF upload is already waiting for approval.")

        pending_request = dict(data)
        pending_request.pop("all", None)
        pending_request.pop("filenames", None)
        pending_request.pop("dry_run", None)
        pending_request.pop("include_rows", None)
        pending_request["filename"] = filename
        upload.is_active = False
        upload.import_metadata_json = {
            "approval_status": "pending",
            "pending_import": pending_request,
        }
        upload.save(update_fields=["is_active", "import_metadata_json"])

    return {"filename": filename, "status": "pending_approval", "rows_processed": 0}


def approve_pending_netcdf_upload(upload, approved_by):
    if not upload_storage.exists(upload.stored_filename):
        raise ValueError("The uploaded NetCDF file is no longer available on the server.")
    pending_request = upload.import_metadata_json.get("pending_import")
    if not isinstance(pending_request, dict):
        raise ValueError("The pending NetCDF import request is missing.")

    data = dict(pending_request)
    data["filename"] = upload.stored_filename
    data.pop("dry_run", None)
    delete_after = bool(data.pop("delete_after", False))

    governorates = list(Governorate.objects.exclude(lat__isnull=True).exclude(lon__isnull=True))
    if not governorates:
        raise ValueError("No governorates with latitude and longitude are available.")
    all_vars = list(ClimateVariable.objects.all())
    vars_by_param = {v.source_parameter.lower(): v for v in all_vars if v.source_parameter}
    vars_by_code = {v.code: v for v in all_vars}
    result = _import_one(
        upload.stored_filename,
        data,
        governorates,
        vars_by_param,
        vars_by_code,
        timezone.now(),
    )
    if result.get("status") != "success":
        raise ValueError(result.get("error") or "The NetCDF import could not be approved.")
    if result.get("rows_processed", 0) < 1:
        raise ValueError("The reviewed NetCDF upload has no rows to import.")

    upload.refresh_from_db()
    upload.import_metadata_json = {
        **upload.import_metadata_json,
        "approval_status": "approved",
        "approved_by": approved_by.get_username(),
    }
    upload.save(update_fields=["import_metadata_json"])
    if delete_after:
        transaction.on_commit(
            lambda: upload_storage.delete(upload.stored_filename)
            if upload_storage.exists(upload.stored_filename)
            else None
        )
    return result


def preview_pending_netcdf_upload(upload):
    """Rebuild the exact staged NetCDF rows without writing climate records."""
    if not upload_storage.exists(upload.stored_filename):
        raise ValueError("The uploaded NetCDF file is no longer available on the server.")
    pending_request = upload.import_metadata_json.get("pending_import")
    if not isinstance(pending_request, dict):
        raise ValueError("The pending NetCDF import request is missing.")

    data = dict(pending_request)
    data.update({
        "filename": upload.stored_filename,
        "dry_run": True,
        "include_rows": True,
        "delete_after": False,
    })
    governorates = list(Governorate.objects.exclude(lat__isnull=True).exclude(lon__isnull=True))
    if not governorates:
        raise ValueError("No governorates with latitude and longitude are available.")
    all_vars = list(ClimateVariable.objects.all())
    vars_by_param = {v.source_parameter.lower(): v for v in all_vars if v.source_parameter}
    vars_by_code = {v.code: v for v in all_vars}
    result = _import_one(
        upload.stored_filename,
        data,
        governorates,
        vars_by_param,
        vars_by_code,
        timezone.now(),
    )
    if result.get("status") != "dry_run":
        raise ValueError(result.get("error") or "The NetCDF preview could not be prepared.")

    planned_codes = {variable["code"] for variable in result.get("variables", [])}
    edits, deleted = _prepare_review_changes(
        data.get("row_edits", []),
        data.get("deleted_row_ids", []),
        result["target"],
        result["resolution"],
        planned_codes,
    )
    governorates_by_code = {governorate.code: governorate for governorate in governorates}
    rows = []
    for row_id, original in enumerate(result.get("preview_rows", []), start=1):
        if row_id in deleted:
            continue
        row = dict(original)
        edit = edits.get(row_id)
        if edit:
            if edit["variable"] != row.get("variable"):
                raise ValueError(f"Reviewed row {row_id} no longer matches its variable")
            year, month, day, hour, value = _validate_reviewed_period(
                row_id,
                edit["changes"].get("year", row.get("year")),
                edit["changes"].get("month", row.get("month")),
                edit["changes"].get("day", row.get("day")),
                edit["changes"].get("hour", row.get("hour")),
                edit["changes"].get("value", row.get("value")),
                result["target"],
                result["resolution"],
            )
            row.update(year=year, month=month, day=day, hour=hour, value=value)
        rows.append((row_id, row))

    if max([0, *edits.keys(), *deleted]) > len(result.get("preview_rows", [])):
        raise ValueError("A reviewed row no longer exists in the uploaded file.")

    if result["target"] == "historical":
        columns = [
            ("record_id", "Record ID"),
            ("geography_code", "Governorate code"),
            ("geography_name", "Governorate"),
            ("variable_code", "Variable"),
            ("year", "Year"),
            ("month", "Month"),
            ("value", "Value"),
            ("unit", "Unit"),
            ("source", "Source"),
            ("data_mode", "Data mode"),
        ]
    else:
        columns = [
            ("record_id", "Record ID"),
            ("geography_code", "Governorate code"),
            ("geography_name", "Governorate"),
            ("variable_code", "Variable"),
            ("year", "Year"),
            ("month", "Month"),
            ("day", "Day"),
            ("hour", "Hour"),
            ("value", "Value"),
            ("unit", "Unit"),
            ("scenario", "Scenario"),
            ("model_name", "Model"),
            ("ensemble_member", "Ensemble member"),
            ("temporal_resolution", "Resolution"),
            ("source", "Source"),
        ]

    display_rows = []
    for row_id, row in rows:
        if result["target"] == "historical":
            governorate = governorates_by_code.get(row.get("governorate"))
            display_row = {
                "record_id": None,
                "geography_code": row.get("governorate"),
                "geography_name": governorate.name_en if governorate else None,
                "variable_code": row.get("variable"),
                "year": row.get("year"),
                "month": row.get("month"),
                "value": row.get("value"),
                "unit": next((v["db_unit"] for v in result.get("variables", []) if v["code"] == row.get("variable")), None),
                "source": row.get("source"),
                "data_mode": row.get("data_mode"),
            }
        else:
            display_row = {
                "record_id": None,
                "geography_code": row.get("geography_code"),
                "geography_name": row.get("geography_name_en"),
                "variable_code": row.get("variable"),
                "year": row.get("year"),
                "month": row.get("month"),
                "day": row.get("day"),
                "hour": row.get("hour"),
                "value": row.get("value"),
                "unit": row.get("unit"),
                "scenario": row.get("scenario"),
                "model_name": row.get("model_name"),
                "ensemble_member": row.get("ensemble_member"),
                "temporal_resolution": row.get("temporal_resolution"),
                "source": row.get("source"),
            }
        display_rows.append({"row_number": row_id, **display_row})

    metadata = {
        key: result.get(key)
        for key in ("target", "resolution", "years", "metadata_used", "variables", "warnings")
    }
    return columns, display_rows, metadata


def _import_one(filename, data, governorates, vars_by_param, vars_by_code, now):
    report = {"filename": filename}

    if filename != os.path.basename(filename) or not upload_storage.exists(filename):
        report.update(status="error", error="File not found")
        return report

    path = upload_storage.path(filename)
    dry_run = bool(data.get("dry_run"))
    replace = data.get("replace", True)
    approved_rows = data.get("rows") if "rows" in data else None
    review_mode = "row_edits" in data or "deleted_row_ids" in data

    with xr.open_dataset(path) as ds:
        axes = detect_axes(ds)
        ti = time_info(ds, axes)
        meta = extract_metadata(ds, filename)

        # ---------- target / resolution ----------
        target = data.get("target") or detect_target(meta, ti.years, timezone.now().year)
        if target not in ("historical", "future"):
            raise ValueError("target must be 'historical' or 'future'")

        resolution = data.get("resolution")
        if not resolution or resolution == "auto":
            if target == "future" and ti.kind == "subdaily":
                resolution = "hourly"
            elif target == "future" and ti.kind == "daily":
                resolution = "daily"
            else:
                resolution = "monthly"
        if resolution not in ("monthly", "daily", "hourly"):
            raise ValueError("resolution must be 'monthly', 'daily' or 'hourly'")
        if resolution == "daily" and ti.kind == "monthly":
            raise ValueError("File is monthly; cannot produce daily rows")
        if resolution == "daily" and target == "historical":
            raise ValueError("ClimateObservation has no day column; use monthly for historical")
        if resolution == "hourly" and target == "historical":
            raise ValueError("ClimateObservation has no hour column; use monthly for historical")
        if resolution == "hourly" and ti.kind != "subdaily":
            raise ValueError("Hourly resolution requires subdaily time data")

        # ---------- metadata (body > file attrs > filename) ----------
        scenario = data.get("scenario") or meta["scenario"]
        model_name = data.get("model_name") or meta["model_name"]
        member = data.get("ensemble_member") or meta["ensemble_member"] or "n/a"
        family = data.get("scenario_family") or meta["scenario_family"] or "N/A"
        source = (data.get("source") or meta["source"] or model_name or _Path(filename).stem)[:120]
        data_mode = data.get("data_mode") or "imported"

        if target == "future" and not (scenario and model_name):
            raise ValueError(
                "Could not read scenario/model from the file. Send scenario and model_name in the body."
            )

        # ---------- match file variables -> ClimateVariable ----------
        allowed_codes = set(_as_list(data.get("variables")) or [])
        var_map = data.get("variable_map") or {}          # {"t2m": "T2M_AVG"}
        auto_create = data.get("auto_create_variables", True)
        matches, unmatched = [], []
        for name in candidate_variables(ds, axes):
            cv, created = None, False
            parameter_name = infer_variable_name(name, ds[name].attrs)
            if name in var_map:
                cv = vars_by_code.get(var_map[name])
            if cv is None:
                cv = vars_by_param.get(parameter_name.lower())
            if cv is None and auto_create:
                spec = describe_variable(parameter_name, ds[name].attrs)
                if allowed_codes and spec["code"] not in allowed_codes:
                    unmatched.append(name)
                    continue
                cv, created = _get_or_create_variable(spec, vars_by_code, vars_by_param, name, dry_run)
            if cv is None or (allowed_codes and cv.code not in allowed_codes):
                unmatched.append(name)
                continue
            matches.append((name, cv, created))
        if not matches:
            raise ValueError(
                f"No file variable could be matched. File variables: {candidate_variables(ds, axes)}"
            )

        # ---------- governorates -> nearest points ----------
        pts = nearest_points(
            ds, axes, [g.lat for g in governorates], [g.lon for g in governorates]
        )
        max_dist = float(data.get("max_distance_deg") or max(pts["step"], 0.5))
        ok = pts["dist"] <= max_dist
        skipped_far = [g.code for g, o in zip(governorates, ok) if not o]
        govs = [g for g, o in zip(governorates, ok) if o]
        if not govs:
            raise ValueError("No governorate falls inside the file's spatial coverage")
        idx_arrays = {d: a[ok] for d, a in pts["idx"].items()}

        # ---------- plan per variable ----------
        agg_param = data.get("agg")
        plans, warnings = [], []
        for name, cv, created in matches:
            src_unit = ds[name].attrs.get("units")
            fn, dst_canon, warn = build_converter(src_unit, cv.unit, ti.step_seconds)
            if warn:
                warnings.append(f"{name}: {warn}")
            override = agg_param.get(cv.code) if isinstance(agg_param, dict) else agg_param
            plans.append((name, cv, fn, choose_agg(dst_canon, override), src_unit, created))

        years = sorted({int(y) for y in ti.years})
        base = {
            "target": target,
            "resolution": resolution,
            "time_kind": ti.kind,
            "years": years,
            "governorates_used": len(govs),
            "governorates_skipped_outside_grid": skipped_far,
            "variables": [
                {"file_var": n, "code": cv.code, "file_unit": su, "db_unit": cv.unit,
                 "agg": ag, "created": cr}
                for n, cv, _, ag, su, cr in plans
            ],
            "unmatched_file_variables": unmatched,
            "metadata_used": {
                "scenario": scenario, "model_name": model_name, "ensemble_member": member,
                "source": source, "data_mode": data_mode if target == "historical" else None,
            },
            "warnings": warnings,
        }
        if dry_run:
            if data.get("include_rows"):
                preview_rows = []
                for name, cv, fn, agg, _src_unit, _created in plans:
                    for periods, arr, _dropped in extract_points(
                        ds, name, axes, ti, idx_arrays, resolution, agg, fn
                    ):
                        for pi, gi in np.argwhere(~np.isnan(arr)):
                            y, m, d, h = periods[pi]
                            preview_rows.append(_draft_row(
                                target, resolution, govs[gi], cv, y, m, d, h,
                                float(arr[pi, gi]), source, data_mode, family,
                                scenario, model_name, member, cv.unit,
                                data.get("method", "nearest-grid"),
                                data.get("data_quality", "raw"),
                            ))
                report.update(
                    status="dry_run", preview_rows=preview_rows,
                    preview_row_count=len(preview_rows), **base,
                )
            else:
                report.update(status="dry_run", **base)
            return report

        prepared_rows = None
        review_edits = None
        deleted_row_ids = None
        governorates_by_code = {g.code: g for g in govs}
        if approved_rows is not None:
            if review_mode:
                raise ValueError("Send reviewed rows or compact review changes, not both")
            prepared_rows = _prepare_approved_rows(
                approved_rows, target, resolution,
                {cv.code for _name, cv, *_rest in plans},
                governorates_by_code,
            )
        elif review_mode:
            review_edits, deleted_row_ids = _prepare_review_changes(
                data.get("row_edits", []), data.get("deleted_row_ids", []),
                target, resolution, {cv.code for _name, cv, *_rest in plans},
            )

        # ---------- write ----------
        total, dropped_total = 0, 0
        no_data = {}
        review_row_id = 0
        with transaction.atomic():
            for name, cv, fn, agg, _, _created in plans:
                replace_years = set(years)
                if prepared_rows is not None:
                    replace_years.update(
                        row["year"] for row in prepared_rows if row["variable"] == cv.code
                    )
                if review_edits is not None:
                    replace_years.update(
                        edit["changes"]["year"] for edit in review_edits.values()
                        if edit["variable"] == cv.code and "year" in edit["changes"]
                    )
                if replace:
                    if target == "historical":
                        ClimateObservation.objects.filter(
                            variable=cv, source=source, data_mode=data_mode,
                            year__in=sorted(replace_years), governorate__in=govs,
                        ).delete()
                    else:
                        FutureClimateObservation.objects.filter(
                            variable=cv, geography_type="governorate", scenario=scenario,
                            model_name=model_name, ensemble_member=member,
                            temporal_resolution=resolution, year__in=sorted(replace_years),
                        ).delete()

                seen = set()
                batch = []
                refresh_years = set(years)
                if prepared_rows is not None:
                    for row in prepared_rows:
                        if row["variable"] != cv.code:
                            continue
                        gov = governorates_by_code[row["governorate"]]
                        y, m, d, h, val = (
                            row["year"], row["month"], row["day"], row["hour"], row["value"]
                        )
                        seen.add(gov.code)
                        refresh_years.add(y)
                        if target == "historical":
                            batch.append(ClimateObservation(
                                governorate=gov, variable=cv, year=y, month=m, value=val,
                                source=source, data_mode=data_mode, created_at=now,
                            ))
                        else:
                            batch.append(FutureClimateObservation(
                                geography_type="governorate", geography_code=gov.code,
                                geography_name_ar=gov.name_ar, geography_name_en=gov.name_en,
                                geography_name_fr=gov.name_fr,
                                scenario_family=family, scenario=scenario,
                                model_name=model_name, ensemble_member=member,
                                temporal_resolution=resolution, year=y, month=m,
                                day=d if resolution in ("daily", "hourly") else None,
                                hour=h if resolution == "hourly" else None,
                                value=val, unit=cv.unit, source=source,
                                method=data.get("method", "nearest-grid"),
                                data_quality=data.get("data_quality", "raw"),
                                variable=cv, created_at=now,
                            ))
                        if len(batch) >= BATCH_SIZE:
                            _flush(target, batch)
                            total += len(batch)
                            batch = []
                else:
                    for periods, arr, dropped in extract_points(
                        ds, name, axes, ti, idx_arrays, resolution, agg, fn
                    ):
                        dropped_total += dropped
                        for pi, gi in np.argwhere(~np.isnan(arr)):
                            review_row_id += 1
                            if deleted_row_ids is not None and review_row_id in deleted_row_ids:
                                continue
                            y, m, d, h = periods[pi]
                            gov, val = govs[gi], float(arr[pi, gi])
                            if review_edits is not None and review_row_id in review_edits:
                                edit = review_edits[review_row_id]
                                if edit["variable"] != cv.code:
                                    raise ValueError(f"Reviewed row {review_row_id} does not match its variable")
                                changes = edit["changes"]
                                y, m, d, h, val = _validate_reviewed_period(
                                    review_row_id,
                                    changes.get("year", y), changes.get("month", m),
                                    changes.get("day", d), changes.get("hour", h),
                                    changes.get("value", val),
                                    target, resolution,
                                )
                            seen.add(gov.code)
                            if target == "historical":
                                batch.append(ClimateObservation(
                                    governorate=gov, variable=cv, year=y, month=m, value=val,
                                    source=source, data_mode=data_mode, created_at=now,
                                ))
                            else:
                                batch.append(FutureClimateObservation(
                                    geography_type="governorate", geography_code=gov.code,
                                    geography_name_ar=gov.name_ar, geography_name_en=gov.name_en,
                                    geography_name_fr=gov.name_fr,
                                    scenario_family=family, scenario=scenario,
                                    model_name=model_name, ensemble_member=member,
                                    temporal_resolution=resolution, year=y, month=m,
                                    day=d if resolution in ("daily", "hourly") else None,
                                    hour=h if resolution == "hourly" else None,
                                    value=val, unit=cv.unit, source=source,
                                    method=data.get("method", "nearest-grid"),
                                    data_quality=data.get("data_quality", "raw"),
                                    variable=cv, created_at=now,
                                ))
                            refresh_years.add(y)
                            if len(batch) >= BATCH_SIZE:
                                _flush(target, batch)
                                total += len(batch)
                                batch = []
                if batch:
                    _flush(target, batch)
                    total += len(batch)
                missing = [g.code for g in govs if g.code not in seen]
                if missing:
                    no_data[cv.code] = missing

                # Catalog changes commit or roll back with this file's source rows.
                # Refresh all months for the touched year(s), so replacement deletes
                # and sparse/empty file periods remove stale availability safely.
                if target == "future":
                    refresh_future_series(
                        variable_id=cv.id, geography_type="governorate",
                        scenario_family=family, scenario=scenario, model_name=model_name,
                        ensemble_member=member, temporal_resolution=resolution,
                        years=sorted(refresh_years),
                    )
                else:
                    refresh_historical_scope(
                        dataset="governorate", variable_id=cv.id, source=source,
                        data_mode=data_mode, years=sorted(refresh_years),
                    )
            if review_edits is not None:
                max_requested_id = max([0, *review_edits.keys(), *deleted_row_ids])
                if max_requested_id > review_row_id:
                    raise ValueError(f"Reviewed row {max_requested_id} no longer exists in the file")

            _save_import_history_rows(
                filename=filename,
                now=now,
                target=target,
                resolution=resolution,
                source=source,
                data_mode=data_mode,
                family=family,
                scenario=scenario,
                model_name=model_name,
                member=member,
                years=years,
                variable_codes=[cv.code for _name, cv, *_rest in plans],
            )

    if data.get("delete_after"):
        upload_storage.delete(filename)

    if prepared_rows is not None:
        base["years"] = sorted({row["year"] for row in prepared_rows})
    elif review_edits is not None:
        base["years"] = sorted({*years, *(
            edit["changes"]["year"] for edit in review_edits.values()
            if "year" in edit["changes"]
        )})
    report.update(
        status="success", rows_processed=total,
        incomplete_periods_dropped=dropped_total,
        governorates_without_data=no_data, **base,
    )
    return report


@api_view(["POST"])
@permission_classes([IsAdminOrSuperAdmin])
def import_netcdf_to_db(request):
    """
    كل الحقول اختيارية ماعدا الملفات. الباقي بيتكشف من الملف نفسه.

    {
      "filename": "x.nc"  |  "filenames": ["a.nc","b.nc"]  |  "all": true,
      "dry_run": true,                  # يرجّع اللي هيحصل من غير ما يكتب
      "target": "historical|future",    # الافتراضي: auto من scenario/السنة
      "resolution": "monthly|daily|hourly", # الافتراضي: auto من محور الوقت
      "variables": ["TEMP_AVG"],        # فلتر بـ ClimateVariable.code
      "variable_map": {"t2m": "TEMP_AVG"},
      "agg": "mean" | {"PRECIP": "sum"},
      "replace": true,                  # يمسح القديم لنفس النطاق قبل الإدخال
      "auto_create_variables": true,    # ينشئ ClimateVariable تلقائياً لو مش موجود
      "max_distance_deg": 0.5,
      "delete_after": false,
      # overrides: source, data_mode, scenario, scenario_family,
      #            model_name, ensemble_member, method, data_quality
    }
    """
    data = request.data
    filenames = _resolve_files(data)
    if not filenames:
        return Response({"error": "Send filename, filenames or all=true"}, status=400)
    if ({"rows", "row_edits", "deleted_row_ids"} & set(data.keys())) and len(filenames) != 1:
        return Response({"error": "Reviewed rows can only be applied to one uploaded file"}, status=400)

    governorates = list(Governorate.objects.exclude(lat__isnull=True).exclude(lon__isnull=True))
    if not governorates:
        return Response({"error": "No governorates with lat/lon found"}, status=400)

    all_vars = list(ClimateVariable.objects.all())
    vars_by_param = {v.source_parameter.lower(): v for v in all_vars if v.source_parameter}
    vars_by_code = {v.code: v for v in all_vars}
    is_admin = user_role(request.user) == "admin"
    dry_run = bool(data.get("dry_run"))
    results = []
    for fname in filenames:
        try:
            if is_admin:
                if dry_run:
                    owned_upload = UploadHistory.objects.filter(
                        upload_type=UploadHistory.UploadType.CLIMATE_NETCDF,
                        stored_filename=fname,
                        user=request.user,
                    ).exists()
                    if not owned_upload:
                        raise ValueError("You can only inspect a NetCDF file that you uploaded.")
                    results.append(_import_one(
                        fname, data, governorates, vars_by_param, vars_by_code, timezone.now()
                    ))
                else:
                    results.append(_queue_netcdf_import_for_approval(fname, data, request.user))
            else:
                # Each file is isolated so a bad file does not stop the batch.
                results.append(_import_one(fname, data, governorates, vars_by_param, vars_by_code, timezone.now()))
        except ValueError as e:          # أخطاء متوقعة برسائل واضحة
            results.append({"filename": fname, "status": "error", "error": str(e)})
        except Exception:
            logger.exception("NetCDF import failed for %s", fname)
            results.append({"filename": fname, "status": "error", "error": "Failed to import file"})

    ok = [r for r in results if r["status"] in ("success", "dry_run", "pending_approval")]
    status_code = 200 if ok else 400
    return Response({
        "status": "success" if len(ok) == len(results) else ("partial" if ok else "error"),
        "files": len(results),
        "rows_processed": sum(r.get("rows_processed", 0) for r in results),
        "results": results,
    }, status=status_code)
    """
    كل الحقول اختيارية ماعدا الملفات. الباقي بيتكشف من الملف نفسه.

    {
      "filename": "x.nc"  |  "filenames": ["a.nc","b.nc"]  |  "all": true,
      "dry_run": true,                  # يرجّع اللي هيحصل من غير ما يكتب
      "target": "historical|future",    # الافتراضي: auto من scenario/السنة
      "resolution": "monthly|daily|hourly", # الافتراضي: auto من محور الوقت
      "variables": ["TEMP_AVG"],        # فلتر بـ ClimateVariable.code
      "variable_map": {"t2m": "TEMP_AVG"},
      "agg": "mean" | {"PRECIP": "sum"},
      "replace": true,                  # يمسح القديم لنفس النطاق قبل الإدخال
      "max_distance_deg": 0.5,
      "delete_after": false,
      # overrides: source, data_mode, scenario, scenario_family,
      #            model_name, ensemble_member, method, data_quality
    }
    """
    data = request.data
    filenames = _resolve_files(data)
    if not filenames:
        return Response({"error": "Send filename, filenames or all=true"}, status=400)

    governorates = list(Governorate.objects.exclude(lat__isnull=True).exclude(lon__isnull=True))
    if not governorates:
        return Response({"error": "No governorates with lat/lon found"}, status=400)

    all_vars = list(ClimateVariable.objects.all())
    vars_by_param = {v.source_parameter.lower(): v for v in all_vars if v.source_parameter}
    vars_by_code = {v.code: v for v in all_vars}
    now = timezone.now()

    results = []
    for fname in filenames:
        try:
            # كل ملف في transaction مستقلة: فشل ملف ما بيوقفش الباقي
            results.append(_import_one(fname, data, governorates, vars_by_param, vars_by_code, now))
        except ValueError as e:          # أخطاء متوقعة برسائل واضحة
            results.append({"filename": fname, "status": "error", "error": str(e)})
        except Exception:
            logger.exception("NetCDF import failed for %s", fname)
            results.append({"filename": fname, "status": "error", "error": "Failed to import file"})

    ok = [r for r in results if r["status"] in ("success", "dry_run")]
    return Response({
        "status": "success" if len(ok) == len(results) else ("partial" if ok else "error"),
        "files": len(results),
        "rows_processed": sum(r.get("rows_processed", 0) for r in results),
        "results": results,
    }, status=200 if ok else 400)
