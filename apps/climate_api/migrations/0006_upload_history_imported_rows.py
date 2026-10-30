import math

from django.db import migrations, models
import django.db.models.deletion


def backfill_risk_rows(apps, schema_editor):
    connection = schema_editor.connection
    table_names = set(connection.introspection.table_names())
    if "climate_api_uploadhistoryrow" not in table_names:
        return

    UploadHistory = apps.get_model("climate_api", "UploadHistory")
    UploadHistoryRow = apps.get_model("climate_api", "UploadHistoryRow")
    RiskLayer = apps.get_model("climate_api", "RiskGeotiffLayer")
    db_alias = connection.alias

    def finite(value):
        if value is None:
            return None
        numeric = float(value)
        return numeric if math.isfinite(numeric) else None

    uploads = UploadHistory.objects.using(db_alias).filter(upload_type="risk_geotiff")
    for upload in uploads.iterator(chunk_size=200):
        layer = RiskLayer.objects.using(db_alias).filter(pk=upload.reference_id).first()
        row_data = {"layer_id": upload.reference_id}
        if layer is not None:
            row_data.update({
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
            })
        UploadHistory.objects.using(db_alias).filter(pk=upload.pk).update(
            is_imported=True,
            rows_imported=1,
            imported_at=upload.uploaded_at,
        )
        UploadHistoryRow.objects.using(db_alias).get_or_create(
            upload_id=upload.pk,
            row_number=1,
            defaults={"row_data": row_data},
        )


class Migration(migrations.Migration):
    dependencies = [("climate_api", "0005_backfill_upload_history")]

    operations = [
        migrations.AddField(
            model_name="uploadhistory",
            name="is_imported",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="uploadhistory",
            name="rows_imported",
            field=models.PositiveBigIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="uploadhistory",
            name="imported_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="uploadhistory",
            name="import_metadata_json",
            field=models.JSONField(default=dict),
        ),
        migrations.CreateModel(
            name="UploadHistoryRow",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("row_number", models.PositiveBigIntegerField()),
                ("row_data", models.JSONField()),
                ("upload", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="rows", to="climate_api.uploadhistory")),
            ],
            options={
                "db_table": "climate_api_uploadhistoryrow",
                "ordering": ["row_number"],
            },
        ),
        migrations.AddConstraint(
            model_name="uploadhistoryrow",
            constraint=models.UniqueConstraint(fields=("upload", "row_number"), name="uploadhist_row_number_unique"),
        ),
        migrations.AddIndex(
            model_name="uploadhistoryrow",
            index=models.Index(fields=["upload", "row_number"], name="uploadhist_row_order_idx"),
        ),
        migrations.RunPython(backfill_risk_rows, migrations.RunPython.noop),
    ]
