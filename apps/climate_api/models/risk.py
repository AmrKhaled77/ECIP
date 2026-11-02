from django.db import models


class RiskGeotiffLayer(models.Model):
    id = models.BigAutoField(primary_key=True)
    sector_code = models.CharField(max_length=255)
    sector_name_ar = models.CharField(max_length=255)
    sector_name_en = models.CharField(max_length=255)
    subsector_code = models.CharField(max_length=255)
    subsector_name_ar = models.CharField(max_length=255)
    subsector_name_en = models.CharField(max_length=255)
    hazard_code = models.CharField(max_length=255, blank=True, null=True)
    hazard_name_ar = models.CharField(max_length=255, blank=True, null=True)
    hazard_name_en = models.CharField(max_length=255, blank=True, null=True)
    year = models.IntegerField()
    scenario = models.CharField(max_length=255)
    temporal_resolution = models.CharField(max_length=80)
    source_file_name = models.CharField(max_length=500)
    raster_file_path = models.CharField(max_length=800)
    preview_url = models.CharField(max_length=600)
    crs = models.CharField(max_length=255)
    dtype = models.CharField(max_length=80)
    width = models.IntegerField(blank=True, null=True)
    height = models.IntegerField(blank=True, null=True)
    pixel_size_x = models.FloatField(blank=True, null=True)
    pixel_size_y = models.FloatField(blank=True, null=True)
    nodata_value = models.FloatField(blank=True, null=True)
    raw_min = models.FloatField(blank=True, null=True)
    raw_max = models.FloatField(blank=True, null=True)
    raw_mean = models.FloatField(blank=True, null=True)
    raw_std = models.FloatField(blank=True, null=True)
    value_scale = models.FloatField()
    scaled_min = models.FloatField(blank=True, null=True)
    scaled_max = models.FloatField(blank=True, null=True)
    scaled_mean = models.FloatField(blank=True, null=True)
    scaled_std = models.FloatField(blank=True, null=True)
    bounds_json = models.JSONField()
    transform_json = models.JSONField()
    classification_json = models.JSONField()
    metadata_json = models.JSONField()
    is_active = models.BooleanField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'climate_api_riskgeotifflayer'
        unique_together = (('sector_code', 'subsector_code', 'hazard_code', 'year', 'scenario'),)

    def __str__(self):
        return f"{self.sector_code} - {self.hazard_code} ({self.year})"


class RiskGovernorateSummary(models.Model):
    id = models.BigAutoField(primary_key=True)
    governorate_code = models.CharField(max_length=100)
    governorate_name_ar = models.CharField(max_length=255)
    governorate_name_en = models.CharField(max_length=255)
    pixel_count = models.IntegerField()
    min_value = models.FloatField(blank=True, null=True)
    max_value = models.FloatField(blank=True, null=True)
    mean_value = models.FloatField(blank=True, null=True)
    median_value = models.FloatField(blank=True, null=True)
    std_value = models.FloatField(blank=True, null=True)
    risk_class = models.IntegerField(blank=True, null=True)
    risk_label_ar = models.CharField(max_length=100)
    risk_label_en = models.CharField(max_length=100)
    risk_color = models.CharField(max_length=30)
    metadata_json = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)
    layer = models.ForeignKey('RiskGeotiffLayer', models.DO_NOTHING)

    class Meta:
        managed = False
        db_table = 'climate_api_riskgovernoratesummary'
        unique_together = (('layer', 'governorate_code'),)

    def __str__(self):
        return f"{self.governorate_name_en} - {self.risk_label_en}"


class RiskMarkazSummary(models.Model):
    """Cached risk raster statistics for one Markaz and one uploaded layer."""
    id = models.BigAutoField(primary_key=True)
    layer_id = models.BigIntegerField()
    markaz_code = models.CharField(max_length=100)
    markaz_name_ar = models.CharField(max_length=150)
    markaz_name_en = models.CharField(max_length=150)
    governorate_code = models.CharField(max_length=100)
    pixel_count = models.IntegerField()
    mean_value = models.FloatField(blank=True, null=True)
    risk_class = models.IntegerField(blank=True, null=True)
    risk_label_ar = models.CharField(max_length=100)
    risk_label_en = models.CharField(max_length=100)
    risk_color = models.CharField(max_length=30)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "climate_api_riskmarkazsummary"
        constraints = [
            models.UniqueConstraint(fields=("layer_id", "markaz_code"), name="uniq_risk_markaz_layer")
        ]
        indexes = [models.Index(fields=("layer_id", "governorate_code"), name="risk_markaz_layer_gov_idx")]

    def __str__(self):
        return f"{self.markaz_name_en} - {self.risk_label_en}"


class SectorRiskCategory(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(unique=True, max_length=160)
    name_en = models.CharField(max_length=220)
    name_ar = models.CharField(max_length=220)
    level = models.IntegerField()
    sort_order = models.IntegerField()
    is_active = models.BooleanField()
    parent = models.ForeignKey('self', models.DO_NOTHING, blank=True, null=True)
    name_fr = models.CharField(max_length=220)

    class Meta:
        managed = False
        db_table = 'climate_api_sectorriskcategory'

    def __str__(self):
        return f"{self.name_en} ({self.code})"


class SectorRiskRaster(models.Model):
    id = models.BigAutoField(primary_key=True)
    title = models.CharField(max_length=250)
    year = models.IntegerField()
    scenario = models.CharField(max_length=40)
    risk_type = models.CharField(max_length=120)
    raster_file = models.CharField(max_length=100)
    original_filename = models.CharField(max_length=255)
    source = models.CharField(max_length=220)
    notes = models.TextField()
    uploaded_at = models.DateTimeField()
    category = models.ForeignKey('SectorRiskCategory', models.DO_NOTHING)

    class Meta:
        managed = False
        db_table = 'climate_api_sectorriskraster'

    def __str__(self):
        return f"{self.title} ({self.year})"
