from django.db import models


class Governorate(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(unique=True, max_length=80)
    name_ar = models.CharField(max_length=120)
    name_en = models.CharField(max_length=120)
    lat = models.FloatField(blank=True, null=True)
    lon = models.FloatField(blank=True, null=True)
    name_fr = models.CharField(max_length=200)

    class Meta:
        managed = False
        db_table = 'climate_api_governorate'

    def __str__(self):
        return f"{self.name_en} ({self.code})"


class ClimateVariable(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(unique=True, max_length=50)
    name_ar = models.CharField(max_length=150)
    name_en = models.CharField(max_length=150)
    unit = models.CharField(max_length=50)
    source_parameter = models.CharField(max_length=100)
    name_fr = models.CharField(max_length=160)

    class Meta:
        managed = False
        db_table = 'climate_api_climatevariable'

    def __str__(self):
        return f"{self.name_en} ({self.code})"


class ClimateObservation(models.Model):
    id = models.BigAutoField(primary_key=True)
    year = models.IntegerField()
    month = models.IntegerField()
    value = models.FloatField()
    source = models.CharField(max_length=120)
    data_mode = models.CharField(max_length=50)
    created_at = models.DateTimeField()
    variable = models.ForeignKey('ClimateVariable', models.DO_NOTHING)
    governorate = models.ForeignKey('Governorate', models.DO_NOTHING)

    class Meta:
        managed = False
        db_table = 'climate_api_climateobservation'
        unique_together = (('governorate', 'variable', 'year', 'month', 'source', 'data_mode'),)

    def __str__(self):
        return f"{self.governorate.code} - {self.variable.code} ({self.year}/{self.month}): {self.value}"


class FutureClimateObservation(models.Model):
    id = models.BigAutoField(primary_key=True)
    geography_type = models.CharField(max_length=30)
    geography_code = models.CharField(max_length=120)
    geography_name_ar = models.CharField(max_length=200)
    geography_name_en = models.CharField(max_length=200)
    scenario_family = models.CharField(max_length=20)
    scenario = models.CharField(max_length=40)
    model_name = models.CharField(max_length=120)
    ensemble_member = models.CharField(max_length=80)
    temporal_resolution = models.CharField(max_length=20)
    year = models.IntegerField()
    month = models.IntegerField()
    day = models.IntegerField(blank=True, null=True)
    hour = models.IntegerField(blank=True, null=True)
    value = models.FloatField()
    unit = models.CharField(max_length=50)
    source = models.CharField(max_length=200)
    method = models.CharField(max_length=200)
    data_quality = models.CharField(max_length=120)
    created_at = models.DateTimeField()
    variable = models.ForeignKey('ClimateVariable', models.DO_NOTHING)
    geography_name_fr = models.CharField(max_length=200)

    class Meta:
        managed = False
        db_table = 'climate_api_futureclimateobservation'

    def __str__(self):
        return f"{self.geography_code} - {self.scenario} ({self.year}): {self.value}"


class FutureClimateAvailability(models.Model):
    """One available future series per calendar month, including sub-monthly day masks."""
    variable_id = models.IntegerField()
    geography_type = models.CharField(max_length=30)
    scenario_family = models.CharField(max_length=20)
    scenario = models.CharField(max_length=40)
    model_name = models.CharField(max_length=120)
    ensemble_member = models.CharField(max_length=80)
    temporal_resolution = models.CharField(max_length=20)
    year = models.SmallIntegerField()
    month = models.SmallIntegerField()
    geography_count = models.PositiveIntegerField()
    row_count = models.BigIntegerField()
    days_mask = models.BigIntegerField(blank=True, null=True)
    refreshed_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'climate_api_future_availability_catalog'
        constraints = [
            models.UniqueConstraint(fields=(
                'variable_id', 'geography_type', 'scenario_family', 'scenario',
                'model_name', 'ensemble_member', 'temporal_resolution', 'year', 'month',
            ), name='future_avail_natural_key'),
            models.CheckConstraint(condition=models.Q(month__gte=1, month__lte=12), name='future_avail_month_valid'),
            models.CheckConstraint(condition=models.Q(year__gte=1, year__lte=9999), name='future_avail_year_valid'),
            models.CheckConstraint(condition=models.Q(row_count__gte=0), name='future_avail_rows_nonnegative'),
            models.CheckConstraint(condition=models.Q(geography_count__gte=0), name='future_avail_geos_nonnegative'),
            models.CheckConstraint(condition=(
                models.Q(temporal_resolution='monthly', days_mask__isnull=True) |
                (models.Q(temporal_resolution__in=('daily', 'hourly')) & models.Q(days_mask__isnull=False))
            ), name='future_avail_mask_matches_resolution'),
        ]
        indexes = [
            models.Index(fields=('variable_id', 'scenario', 'temporal_resolution', 'year'), name='future_avail_lookup_idx'),
            models.Index(fields=('scenario_family', 'model_name', 'temporal_resolution'), name='future_avail_series_idx'),
        ]


class HistoricalClimateAvailability(models.Model):
    """Monthly coverage for governorate and protected-area historical observations."""
    DATASET_GOVERNORATE = 'governorate'
    DATASET_PROTECTED_AREA = 'protected_area'
    dataset = models.CharField(max_length=20)
    variable_id = models.IntegerField()
    source = models.CharField(max_length=120)
    data_mode = models.CharField(max_length=50, default='')
    year = models.SmallIntegerField()
    month = models.SmallIntegerField()
    geography_count = models.PositiveIntegerField()
    row_count = models.BigIntegerField()
    refreshed_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'climate_api_historical_availability_catalog'
        constraints = [
            models.UniqueConstraint(fields=('dataset', 'variable_id', 'source', 'data_mode', 'year', 'month'), name='historical_avail_natural_key'),
            models.CheckConstraint(condition=models.Q(dataset__in=('governorate', 'protected_area')), name='historical_avail_dataset_valid'),
            models.CheckConstraint(condition=models.Q(month__gte=1, month__lte=12), name='historical_avail_month_valid'),
            models.CheckConstraint(condition=models.Q(year__gte=1, year__lte=9999), name='historical_avail_year_valid'),
            models.CheckConstraint(condition=models.Q(row_count__gte=0), name='historical_avail_rows_nonnegative'),
            models.CheckConstraint(condition=models.Q(geography_count__gte=0), name='historical_avail_geos_nonnegative'),
        ]
        indexes = [
            models.Index(fields=('dataset', 'variable_id', 'year', 'month'), name='hist_avail_lookup_idx'),
            models.Index(fields=('source', 'data_mode'), name='hist_avail_source_idx'),
        ]
