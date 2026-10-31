from django.contrib.gis.db import models as gis_models
from django.db import models

from apps.climate_api.api.markaz.conf import GOVERNORATE_MODEL, VARIABLE_MODEL

class Markaz(models.Model):
    """One مركز (district) polygon from the .gdb, linked to its governorate."""
    governorate = models.ForeignKey(GOVERNORATE_MODEL, on_delete=models.PROTECT, related_name="marakez")
    code = models.SlugField(max_length=100, unique=True)
    name_ar = models.CharField(max_length=150)
    name_en = models.CharField(max_length=150, blank=True, default="")
    source_object_id = models.CharField(max_length=64, unique=True, help_text="OBJECTID in the .gdb")
    area_km2 = models.FloatField(null=True, blank=True)
    geom = gis_models.MultiPolygonField(srid=4326)
    centroid = gis_models.PointField(srid=4326, help_text="A point guaranteed to be INSIDE the polygon")

    class Meta:
        ordering = ["governorate_id", "name_ar"]
        verbose_name_plural = "markaz"

    def __str__(self) -> str:
        return f"{self.name_ar} ({self.code})"

class _Observation(models.Model):
    """One climate value for one markaz, variable and month."""

    markaz = models.ForeignKey(Markaz, on_delete=models.CASCADE, related_name="%(class)s_set")
    variable = models.ForeignKey(VARIABLE_MODEL, on_delete=models.PROTECT, related_name="+")
    year = models.SmallIntegerField()
    month = models.SmallIntegerField()
    value = models.FloatField()
    method = models.CharField(max_length=10, default="mean")  # "mean" | "mode"
    cells = models.PositiveSmallIntegerField(help_text="Grid cells that overlap the markaz")
    coverage = models.FloatField(help_text="Share (0–1) of the markaz area on cells with data; 0 = nearest-cell fallback")
    source = models.CharField(max_length=60, blank=True, default="")

    class Meta:
        abstract = True

class MarkazClimateObservation(_Observation):
    """Historical values (mirrors the governorate-level ClimateObservation)."""

    data_mode = models.CharField(max_length=30, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["markaz", "variable", "year", "month", "source", "data_mode"], name="uniq_markaz_obs"
            )
        ]
        indexes = [models.Index(fields=["variable", "year", "month"], name="markaz_obs_lookup")]

class MarkazFutureClimateObservation(_Observation):
    """Projected values (mirrors the governorate-level FutureClimateObservation, monthly only)."""

    scenario_family = models.CharField(max_length=30, blank=True, default="")
    scenario = models.CharField(max_length=60)
    model_name = models.CharField(max_length=100, blank=True, default="")
    ensemble_member = models.CharField(max_length=60, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["markaz", "variable", "scenario_family", "scenario", "model_name", "ensemble_member", "year", "month"],
                name="uniq_markaz_future_obs",
            )
        ]
        indexes = [models.Index(fields=["variable", "scenario", "year", "month"], name="markaz_future_lookup")]