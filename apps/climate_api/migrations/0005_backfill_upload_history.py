from pathlib import Path

from django.conf import settings
from django.db import migrations


def backfill_existing_risk_uploads(apps, schema_editor):
    connection = schema_editor.connection
    table_name = "climate_api_riskgeotifflayer"
    if table_name not in connection.introspection.table_names():
        return

    with connection.cursor() as cursor:
        columns = {
            column.name
            for column in connection.introspection.get_table_description(cursor, table_name)
        }
    required = {"id", "source_file_name", "raster_file_path", "metadata_json", "created_at"}
    if not required.issubset(columns):
        return

    RiskLayer = apps.get_model("climate_api", "RiskGeotiffLayer")
    UploadHistory = apps.get_model("climate_api", "UploadHistory")
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    db_alias = connection.alias

    layers = RiskLayer.objects.using(db_alias).all().iterator(chunk_size=200)
    for layer in layers:
        metadata = layer.metadata_json if isinstance(layer.metadata_json, dict) else {}
        if metadata.get("source") != "user_upload":
            continue

        original_name = metadata.get("original_file_name") or layer.source_file_name
        stored_name = metadata.get("stored_file_name") or Path(layer.raster_file_path or "").name
        if not original_name or not stored_name:
            continue

        username = str(metadata.get("uploaded_by") or metadata.get("uploaded_by_username") or "Unknown")[:150]
        user = User.objects.using(db_alias).filter(username=username).first() if username != "Unknown" else None
        uploader_name = " ".join(
            part for part in (getattr(user, "first_name", ""), getattr(user, "last_name", "")) if part
        )
        uploader_role = "unknown"
        if user is not None:
            if user.is_superuser and username == "ECIP-admin":
                uploader_role = "super_admin"
            elif user.groups.filter(name="ECIP Admins").exists():
                uploader_role = "admin"
            else:
                uploader_role = "staff"

        history = UploadHistory.objects.using(db_alias).create(
            user=user,
            uploader_username=username,
            uploader_name=uploader_name,
            uploader_role=uploader_role,
            upload_type="risk_geotiff",
            original_filename=str(original_name)[:500],
            stored_filename=str(stored_name)[:500],
            reference_id=layer.pk,
            is_replacement=False,
        )
        if layer.created_at:
            UploadHistory.objects.using(db_alias).filter(pk=history.pk).update(uploaded_at=layer.created_at)


class Migration(migrations.Migration):
    dependencies = [("climate_api", "0004_upload_history")]

    operations = [
        migrations.RunPython(backfill_existing_risk_uploads, migrations.RunPython.noop),
    ]
