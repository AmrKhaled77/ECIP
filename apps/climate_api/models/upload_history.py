from django.conf import settings
from django.db import models


class UploadHistory(models.Model):
    class UploadType(models.TextChoices):
        CLIMATE_NETCDF = "climate_netcdf", "Climate NetCDF"
        RISK_GEOTIFF = "risk_geotiff", "Risk GeoTIFF"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="upload_history",
    )
    uploader_username = models.CharField(max_length=150)
    uploader_name = models.CharField(max_length=310, blank=True)
    uploader_role = models.CharField(max_length=20)
    upload_type = models.CharField(max_length=32, choices=UploadType.choices)
    original_filename = models.CharField(max_length=500)
    stored_filename = models.CharField(max_length=500)
    reference_id = models.PositiveBigIntegerField(null=True, blank=True)
    is_replacement = models.BooleanField(default=False)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    is_imported = models.BooleanField(default=False)
    is_active = models.BooleanField(default=False)
    rows_imported = models.PositiveBigIntegerField(default=0)
    imported_at = models.DateTimeField(null=True, blank=True)
    import_metadata_json = models.JSONField(default=dict)

    class Meta:
        db_table = "climate_api_uploadhistory"
        ordering = ["-uploaded_at", "-pk"]
        indexes = [
            models.Index(fields=["user", "-uploaded_at"], name="uploadhist_user_time_idx"),
            models.Index(fields=["-uploaded_at"], name="uploadhist_time_idx"),
        ]


class UploadHistoryRow(models.Model):
    upload = models.ForeignKey(
        UploadHistory,
        on_delete=models.CASCADE,
        related_name="rows",
    )
    row_number = models.PositiveBigIntegerField()
    row_data = models.JSONField()

    class Meta:
        db_table = "climate_api_uploadhistoryrow"
        ordering = ["row_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["upload", "row_number"],
                name="uploadhist_row_number_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["upload", "row_number"], name="uploadhist_row_order_idx"),
        ]
