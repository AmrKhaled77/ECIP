import math

from apps.climate_api.api.auth.permissions import user_role
from django.utils import timezone

from apps.climate_api.models import UploadHistory, UploadHistoryRow


def record_file_upload(
    *, user, upload_type, original_filename, stored_filename, reference_id=None,
    is_replacement=False, rows=None, is_imported=False, imported_at=None,
    import_metadata=None, is_active=False,
):
    display_name = " ".join(part for part in (user.first_name, user.last_name) if part).strip()
    rows = rows or []
    if is_imported and imported_at is None:
        imported_at = timezone.now()
    history = UploadHistory.objects.create(
        user=user,
        uploader_username=user.get_username(),
        uploader_name=display_name,
        uploader_role=user_role(user),
        upload_type=upload_type,
        original_filename=original_filename,
        stored_filename=stored_filename,
        reference_id=reference_id,
        is_replacement=is_replacement,
        is_imported=is_imported,
        is_active=is_active,
        rows_imported=len(rows),
        imported_at=imported_at,
        import_metadata_json=import_metadata or {},
    )
    if rows:
        UploadHistoryRow.objects.bulk_create([
            UploadHistoryRow(upload=history, row_number=index, row_data=row)
            for index, row in enumerate(rows, start=1)
        ])
    return history


def risk_layer_history_row(layer):
    def finite(value):
        if value is None:
            return None
        numeric = float(value)
        return numeric if math.isfinite(numeric) else None

    return {
        "layer_id": layer.pk,
        "sector_code": layer.sector_code,
        "sector_name": layer.sector_name_en,
        "subsector_code": layer.subsector_code,
        "subsector_name": layer.subsector_name_en,
        "hazard_code": layer.hazard_code,
        "hazard_name": layer.hazard_name_en,
        "year": layer.year,
        "scenario": layer.scenario,
        "temporal_resolution": layer.temporal_resolution,
        "source_file_name": layer.source_file_name,
        "crs": layer.crs,
        "width": layer.width,
        "height": layer.height,
        "raw_min": finite(layer.raw_min),
        "raw_max": finite(layer.raw_max),
        "raw_mean": finite(layer.raw_mean),
        "scaled_min": finite(layer.scaled_min),
        "scaled_max": finite(layer.scaled_max),
        "scaled_mean": finite(layer.scaled_mean),
    }
