"""Map data: latest/future climate maps and heat-days map."""
from django.db.models import Avg, Min, Max, Count
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.climate_api.models import (
    ClimateObservation,
    ProtectedAreaClimateObservation,
    FutureClimateObservation,
)

@api_view(["GET"])
def latest_climate_map(request):
    variable_code = request.GET.get("variable", "tmp")
    year = int(request.GET.get("year", 2024))
    month = int(request.GET.get("month", 1))

    qs = ClimateObservation.objects.select_related("governorate", "variable").filter(
        variable__code=variable_code,
        year=year,
        month=month,
    ).order_by("governorate__name_ar")

    data = []
    for obs in qs:
        data.append({
            "code": obs.governorate.code,
            "name_ar": obs.governorate.name_ar,
            "name_en": obs.governorate.name_en,
            "name_fr": getattr(obs.governorate, "name_fr", "") or obs.governorate.name_en,
            "lat": obs.governorate.lat,
            "lon": obs.governorate.lon,
            "variable": obs.variable.code,
            "value": obs.value,
            "unit": obs.variable.unit,
            "year": obs.year,
            "month": obs.month,
            "source": obs.source,
        })

    return Response(data)


@api_view(["GET"])
def latest_protected_area_climate_map(request):
    variable_code = request.GET.get("variable", "tmp")
    year = int(request.GET.get("year", 2024))
    month = int(request.GET.get("month", 1))

    qs = ProtectedAreaClimateObservation.objects.select_related(
        "protected_area",
        "variable"
    ).filter(
        variable__code=variable_code,
        year=year,
        month=month,
    ).order_by("protected_area__name_ar")

    data = []
    for obs in qs:
        data.append({
            "code": obs.protected_area.code,
            "name_ar": obs.protected_area.name_ar,
            "name_en": obs.protected_area.name_en,
            "name_fr": getattr(obs.protected_area, "name_fr", "") or obs.protected_area.name_en,
            "lat": obs.protected_area.lat,
            "lon": obs.protected_area.lon,
            "variable": obs.variable.code,
            "value": obs.value,
            "unit": obs.variable.unit,
            "year": obs.year,
            "month": obs.month,
            "source": obs.source,
        })

    return Response(data)


@api_view(["GET"])
def future_climate_map(request):
    geography_type = request.GET.get("geography_type", "governorate")
    variable_code = request.GET.get("variable", "tmp")
    scenario_family = request.GET.get("scenario_family", "SSP")
    scenario = request.GET.get("scenario", "SSP2-4.5")
    model_name = request.GET.get("model_name")
    temporal_resolution = request.GET.get("temporal_resolution", "monthly")
    year = int(request.GET.get("year", 2050))
    month = int(request.GET.get("month", 1))
    day = request.GET.get("day")
    hour = request.GET.get("hour")

    qs = FutureClimateObservation.objects.select_related("variable").filter(
        geography_type=geography_type,
        variable__code=variable_code,
        scenario_family=scenario_family,
        scenario=scenario,
        temporal_resolution=temporal_resolution,
        year=year,
        month=month,
    )

    if model_name:
        qs = qs.filter(model_name=model_name)

    if temporal_resolution in ["daily", "hourly"] and day:
        qs = qs.filter(day=int(day))

    if temporal_resolution == "hourly" and hour is not None and hour != "":
        qs = qs.filter(hour=int(hour))

    qs = qs.order_by("geography_name_ar")[:10000]

    data = []
    for obs in qs:
        data.append({
            "code": obs.geography_code,
            "name_ar": obs.geography_name_ar,
            "name_en": obs.geography_name_en,
            "name_fr": getattr(obs, "geography_name_fr", "") or obs.geography_name_en,
            "geography_type": obs.geography_type,
            "variable": obs.variable.code,
            "value": obs.value,
            "unit": obs.unit or obs.variable.unit,
            "scenario_family": obs.scenario_family,
            "scenario": obs.scenario,
            "model_name": obs.model_name,
            "temporal_resolution": obs.temporal_resolution,
            "year": obs.year,
            "month": obs.month,
            "day": obs.day,
            "hour": obs.hour,
            "source": obs.source,
            "method": obs.method,
            "data_quality": obs.data_quality,
        })

    return Response(data)


@api_view(["GET"])
def future_heat_days_map(request):
    geography_type = request.GET.get("geography_type", "governorate")
    variable_code = request.GET.get("variable", "tmx")
    scenario_family = request.GET.get("scenario_family", "SSP")
    scenario = request.GET.get("scenario", "SSP2-4.5")
    model_name = request.GET.get("model_name")
    year = int(request.GET.get("year", 2030))
    month = request.GET.get("month")
    threshold = float(request.GET.get("threshold", 40))

    qs = FutureClimateObservation.objects.select_related("variable").filter(
        geography_type=geography_type,
        variable__code=variable_code,
        scenario_family=scenario_family,
        scenario=scenario,
        temporal_resolution="daily",
        year=year,
        value__gt=threshold,
    )

    if model_name:
        qs = qs.filter(model_name=model_name)

    if month and month != "all":
        qs = qs.filter(month=int(month))

    rows = (
        qs.values(
            "geography_code",
            "geography_name_ar",
            "geography_name_en",
            "geography_type",
        )
        .annotate(
            days_count=Count("id"),
            average_temperature=Avg("value"),
            max_temperature=Max("value"),
            min_temperature=Min("value"),
        )
        .order_by("geography_name_ar")
    )

    data = []
    for row in rows:
        data.append({
            "code": row["geography_code"],
            "name_ar": row["geography_name_ar"],
            "name_en": row["geography_name_en"],
            "geography_type": row["geography_type"],
            "variable": "heat_days_over_threshold",
            "source_variable": variable_code,
            "value": row["days_count"],
            "unit": "يوم",
            "threshold": threshold,
            "average_temperature": round(row["average_temperature"], 3) if row["average_temperature"] is not None else None,
            "max_temperature": round(row["max_temperature"], 3) if row["max_temperature"] is not None else None,
            "min_temperature": round(row["min_temperature"], 3) if row["min_temperature"] is not None else None,
            "scenario_family": scenario_family,
            "scenario": scenario,
            "model_name": model_name,
            "temporal_resolution": "daily_count",
            "year": year,
            "month": int(month) if month and month != "all" else None,
            "day": None,
            "hour": None,
            "method": f"Count of daily {variable_code} values greater than {threshold} C",
            "data_quality": "derived_indicator_from_daily",
        })

    return Response(data)
