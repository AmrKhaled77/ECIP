from django.conf import settings
from django.db import models


class ClimateUploadedFile(models.Model):
    id = models.BigAutoField(primary_key=True)
    file_name = models.CharField(max_length=255)
    file_path = models.CharField(max_length=600)
    file_type = models.CharField(max_length=80)
    notes = models.TextField()
    uploaded_at = models.DateTimeField()
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        models.DO_NOTHING,
        db_column='uploaded_by_id',
        blank=True,
        null=True
    )

    class Meta:
        managed = False
        db_table = 'climate_api_climateuploadedfile'

    def __str__(self):
        return f"{self.file_name} ({self.file_type})"
