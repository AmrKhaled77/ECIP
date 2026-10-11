from django.conf import settings
from django.db import models


class ProtectedArea(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(unique=True, max_length=120)
    name_ar = models.CharField(max_length=200)
    name_en = models.CharField(max_length=200)
    designation = models.CharField(max_length=200)
    iucn_category = models.CharField(max_length=50)
    area_km2 = models.FloatField(blank=True, null=True)
    lat = models.FloatField(blank=True, null=True)
    lon = models.FloatField(blank=True, null=True)
    source = models.CharField(max_length=200)
    geojson_id = models.CharField(max_length=120)
    name_fr = models.CharField(max_length=220)

    class Meta:
        managed = False
        db_table = 'climate_api_protectedarea'

    def __str__(self):
        return f"{self.name_en} ({self.code})"


class ProtectedAreaClimateObservation(models.Model):
    id = models.BigAutoField(primary_key=True)
    year = models.IntegerField()
    month = models.IntegerField()
    value = models.FloatField()
    source = models.CharField(max_length=120)
    data_mode = models.CharField(max_length=50)
    created_at = models.DateTimeField()
    protected_area = models.ForeignKey('ProtectedArea', models.DO_NOTHING)
    variable = models.ForeignKey('climate_api.ClimateVariable', models.DO_NOTHING)

    class Meta:
        managed = False
        db_table = 'climate_api_protectedareaclimateobservation'
        unique_together = (('protected_area', 'variable', 'year', 'month', 'source', 'data_mode'),)

    def __str__(self):
        return f"{self.protected_area.code} ({self.year}/{self.month}): {self.value}"


class ProtectedAreaLocalPhoto(models.Model):
    id = models.BigAutoField(primary_key=True)
    protected_area_code = models.CharField(max_length=150)
    protected_area_name = models.CharField(max_length=255)
    file_url = models.CharField(max_length=500)
    file_name = models.CharField(max_length=255)
    caption = models.CharField(max_length=255)
    source_note = models.CharField(max_length=255)
    is_primary = models.BooleanField()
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
        db_table = 'climate_api_protectedarealocalphoto'

    def __str__(self):
        return f"{self.protected_area_name} - {self.file_name}"
