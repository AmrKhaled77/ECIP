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
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response


from apps.climate_api.models import (  # عدّل اسم الـ app لو مختلف
    ClimateObservation,
    ClimateVariable,
    FutureClimateObservation,
    Governorate,
)
from apps.climate_api.services.availability_catalog import (
    refresh_future_series,
    refresh_historical_scope,
)
from .netcdf_core import (  # لو مش جوه package خليها: from netcdf_core import
    build_converter,
    candidate_variables,
    choose_agg,
    detect_axes,
    detect_target,
    extract_metadata,
    extract_points,
    nearest_points,
    time_info,
)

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
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.climate_api.models import (  # عدّل اسم الـ app لو مختلف
    ClimateObservation,
    ClimateVariable,
    FutureClimateObservation,
    Governorate,
)
from .netcdf_core import (  # لو مش جوه package خليها: from netcdf_core import
    build_converter,
    candidate_variables,
    choose_agg,
    describe_variable,
    detect_axes,
    detect_target,
    extract_metadata,
    extract_points,
    nearest_points,
    time_info,
)

logger = logging.getLogger(__name__)

UPLOAD_DIR = os.path.join(settings.BASE_DIR, "uploads")
MAX_UPLOAD_SIZE = int(os.environ.get("ECIP_MAX_UPLOAD_SIZE", 25 * 1024 * 1024))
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

    if uploaded_file.size > MAX_UPLOAD_SIZE:
        size_mb = MAX_UPLOAD_SIZE // (1024 * 1024)
        return f"File is too large. Maximum allowed size is {size_mb} MB."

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
# @permission_classes([AllowAny])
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


def _import_one(filename, data, governorates, vars_by_param, vars_by_code, now):
    report = {"filename": filename}

    if filename != os.path.basename(filename) or not upload_storage.exists(filename):
        report.update(status="error", error="File not found")
        return report

    path = upload_storage.path(filename)
    dry_run = bool(data.get("dry_run"))
    replace = data.get("replace", True)

    with xr.open_dataset(path) as ds:
        axes = detect_axes(ds)
        ti = time_info(ds, axes)
        meta = extract_metadata(ds, filename)

        # ---------- target / resolution ----------
        target = data.get("target") or detect_target(meta, ti.years, timezone.now().year)
        if target not in ("historical", "future"):
            raise ValueError("target must be 'historical' or 'future'")

        resolution = data.get("resolution", "monthly")
        if resolution not in ("monthly", "daily"):
            raise ValueError("resolution must be 'monthly' or 'daily'")
        if resolution == "daily" and ti.kind == "monthly":
            raise ValueError("File is monthly; cannot produce daily rows")
        if resolution == "daily" and target == "historical":
            raise ValueError("ClimateObservation has no day column; use monthly for historical")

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
            if name in var_map:
                cv = vars_by_code.get(var_map[name])
            if cv is None:
                cv = vars_by_param.get(name.lower())
            if cv is None and auto_create:
                spec = describe_variable(name, ds[name].attrs)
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
            report.update(status="dry_run", **base)
            return report

        # ---------- write ----------
        total, dropped_total = 0, 0
        no_data = {}
        with transaction.atomic():
            for name, cv, fn, agg, _, _created in plans:
                if replace:
                    if target == "historical":
                        ClimateObservation.objects.filter(
                            variable=cv, source=source, data_mode=data_mode,
                            year__in=years, governorate__in=govs,
                        ).delete()
                    else:
                        FutureClimateObservation.objects.filter(
                            variable=cv, geography_type="governorate", scenario=scenario,
                            model_name=model_name, ensemble_member=member,
                            temporal_resolution=resolution, year__in=years,
                        ).delete()

                seen = np.zeros(len(govs), dtype=bool)
                batch = []
                for periods, arr, dropped in extract_points(
                    ds, name, axes, ti, idx_arrays, resolution, agg, fn
                ):
                    dropped_total += dropped
                    for pi, gi in np.argwhere(~np.isnan(arr)):
                        y, m, d = periods[pi]
                        gov, val = govs[gi], float(arr[pi, gi])
                        seen[gi] = True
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
                                day=d if resolution == "daily" else None, hour=None,
                                value=val, unit=cv.unit, source=source,
                                method=data.get("method", "nearest-grid"),
                                data_quality=data.get("data_quality", "raw"),
                                variable=cv, created_at=now,
                            ))
                        if len(batch) >= BATCH_SIZE:
                            _flush(target, batch)
                            total += len(batch)
                            batch = []
                if batch:
                    _flush(target, batch)
                    total += len(batch)
                missing = [g.code for g, s in zip(govs, seen) if not s]
                if missing:
                    no_data[cv.code] = missing

                # Catalog changes commit or roll back with this file's source rows.
                # Refresh all months for the touched year(s), so replacement deletes
                # and sparse/empty file periods remove stale availability safely.
                if target == "future":
                    refresh_future_series(
                        variable_id=cv.id, geography_type="governorate",
                        scenario_family=family, scenario=scenario, model_name=model_name,
                        ensemble_member=member, temporal_resolution=resolution, years=years,
                    )
                else:
                    refresh_historical_scope(
                        dataset="governorate", variable_id=cv.id, source=source,
                        data_mode=data_mode, years=years,
                    )

    if data.get("delete_after"):
        upload_storage.delete(filename)

    report.update(
        status="success", rows_processed=total,
        incomplete_periods_dropped=dropped_total,
        governorates_without_data=no_data, **base,
    )
    return report


@api_view(["POST"])
# @permission_classes([AllowAny])
def import_netcdf_to_db(request):
    """
    كل الحقول اختيارية ماعدا الملفات. الباقي بيتكشف من الملف نفسه.

    {
      "filename": "x.nc"  |  "filenames": ["a.nc","b.nc"]  |  "all": true,
      "dry_run": true,                  # يرجّع اللي هيحصل من غير ما يكتب
      "target": "historical|future",    # الافتراضي: auto من scenario/السنة
      "resolution": "monthly|daily",    # الافتراضي monthly (daily للـ future بس)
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
      "resolution": "monthly|daily",    # الافتراضي monthly (daily للـ future بس)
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
