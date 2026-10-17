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
