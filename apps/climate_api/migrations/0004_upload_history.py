import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("climate_api", "0003_climate_availability_catalog"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="UploadHistory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("uploader_username", models.CharField(max_length=150)),
                ("uploader_name", models.CharField(blank=True, max_length=310)),
                ("uploader_role", models.CharField(max_length=20)),
                ("upload_type", models.CharField(choices=[("climate_netcdf", "Climate NetCDF"), ("risk_geotiff", "Risk GeoTIFF")], max_length=32)),
                ("original_filename", models.CharField(max_length=500)),
                ("stored_filename", models.CharField(max_length=500)),
                ("reference_id", models.PositiveBigIntegerField(blank=True, null=True)),
                ("is_replacement", models.BooleanField(default=False)),
                ("uploaded_at", models.DateTimeField(auto_now_add=True)),
                ("user", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="upload_history", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "db_table": "climate_api_uploadhistory",
                "ordering": ["-uploaded_at", "-pk"],
            },
        ),
        migrations.AddIndex(
            model_name="uploadhistory",
            index=models.Index(fields=["user", "-uploaded_at"], name="uploadhist_user_time_idx"),
        ),
        migrations.AddIndex(
            model_name="uploadhistory",
            index=models.Index(fields=["-uploaded_at"], name="uploadhist_time_idx"),
        ),
    ]
