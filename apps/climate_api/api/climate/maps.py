"""Map data: latest/future climate maps and heat-days map."""
from django.db.models import Avg, Min, Max, Count, Q
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status

from apps.climate_api.api.climate.palettes import get_climate_metric_colors
from apps.climate_api.models import (
    ClimateObservation,
    ProtectedAreaClimateObservation,
    FutureClimateObservation,
)
from apps.climate_api.services.climate_cascade import (
    CascadeSelectionError, climate_cascade_options,
)

@api_view(["GET"])
def latest_climate_map(request):
    variable_code = request.GET.get("variable")
    year = request.GET.get("year")
    month = request.GET.get("month")
    invalid = _validate_historical_map_selection(variable_code, year, month)
    if invalid:
        return invalid
    year, month = int(year), int(month)

    qs = ClimateObservation.objects.select_related("governorate", "variable").filter(
        variable__code=variable_code,
        year=year,
        month=month,
    ).order_by("governorate__name_ar")

    colors = get_climate_metric_colors(variable_code)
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
            "colors": colors,
        })

    return Response(data)


@api_view(["GET"])
def latest_protected_area_climate_map(request):
    variable_code = request.GET.get("variable")
    year = request.GET.get("year")
    month = request.GET.get("month")
    invalid = _validate_historical_map_selection(variable_code, year, month)
    if invalid:
        return invalid
    year, month = int(year), int(month)

    qs = ProtectedAreaClimateObservation.objects.select_related(
        "protected_area",
        "variable"
    ).filter(
        variable__code=variable_code,
        year=year,
        month=month,
    ).order_by("protected_area__name_ar")

    colors = get_climate_metric_colors(variable_code)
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
            "colors": colors,
        })

    return Response(data)


def _validate_historical_map_selection(variable_code, year, month):
    missing = [field for field, value in (("variable", variable_code), ("year", year), ("month", month))
               if value in (None, "")]
    if missing:
        return Response({"error": {"code": "missing_selection", "required": missing,
                                    "message": "Select a variable, year, and month."}},
                        status=status.HTTP_400_BAD_REQUEST)
    try:
        selected_year, selected_month = int(year), int(month)
    except (TypeError, ValueError):
        return Response({"error": {"code": "invalid_selection", "field": "year_month",
                                    "message": "year and month must be integers."}},
                        status=status.HTTP_400_BAD_REQUEST)
    if not 1 <= selected_month <= 12:
        return Response({"error": {"code": "invalid_selection", "field": "month",
                                    "message": "month must be between 1 and 12."}},
                        status=status.HTTP_400_BAD_REQUEST)
    try:
        climate_cascade_options({
            "data_type": "historical", "variable": variable_code,
            "year": selected_year, "month": selected_month,
        })
    except CascadeSelectionError as exc:
        return Response({"error": exc.payload}, status=status.HTTP_400_BAD_REQUEST)
    return None


@api_view(["GET"])
def future_climate_map(request):
    # Validate the same complete selection used by the availability cascade before
    # querying source observations. This prevents default scenarios/resolutions and
    # stale or unsupported combinations from producing plausible-looking maps.
    required = ("variable", "scenario", "temporal_resolution", "year", "month")
    missing = [field for field in required if not request.GET.get(field)]
    if missing:
        return Response({"error": {"code": "missing_selection", "required": missing,
                                     "message": "Select all required future climate filters."}},
                        status=status.HTTP_400_BAD_REQUEST)
    try:
        selection = climate_cascade_options(request.query_params)["selected"]
    except CascadeSelectionError as exc:
        return Response({"error": exc.payload}, status=status.HTTP_400_BAD_REQUEST)

    variable_code = selection["variable"]
    scenario = selection["scenario"]
    scenario_family = selection.get("scenario_family")
    model_name = selection.get("model_name")
    ensemble_member = selection.get("ensemble_member")
    temporal_resolution = selection["temporal_resolution"]
    year = selection["year"]
    month = selection["month"]
    day = selection.get("day")
    hour = selection.get("hour")

    if temporal_resolution in ("daily", "hourly") and day is None:
        return Response({"error": {"code": "missing_selection", "required": ["day"],
                                     "message": "Select a day for daily or hourly data."}},
                        status=status.HTTP_400_BAD_REQUEST)
    if temporal_resolution == "hourly" and hour is None:
        return Response({"error": {"code": "missing_selection", "required": ["hour"],
                                     "message": "Select an hour for hourly data."}},
                        status=status.HTTP_400_BAD_REQUEST)
    qs = FutureClimateObservation.objects.select_related("variable").filter(
        variable__code=variable_code,
        scenario=scenario,
        temporal_resolution=temporal_resolution,
        year=year,
        month=month,
    )

    if scenario_family:
        qs = qs.filter(scenario_family=scenario_family)
    if model_name:
        qs = qs.filter(model_name=model_name)
    if ensemble_member:
        qs = qs.filter(ensemble_member=ensemble_member)
    geography_code = request.GET.get("geography_code")
    if geography_code:
        qs = qs.filter(geography_code=geography_code)
    geography_type = request.GET.get("geography_type")
    if geography_type:
        qs = qs.filter(geography_type=geography_type)

    if day is not None:
        qs = qs.filter(day=day)

    if temporal_resolution == "hourly":
        qs = qs.filter(hour=hour)

    if model_name and ensemble_member:
        rows = qs.order_by("geography_name_ar", "geography_code")
        aggregated = False
    else:
        rows = qs.values(
            "geography_code", "geography_name_ar", "geography_name_en",
            "geography_name_fr", "geography_type", "unit", "scenario_family",
            "scenario", "temporal_resolution", "year", "month", "day", "hour",
        ).annotate(value=Avg("value")).order_by("geography_name_ar", "geography_code")
        aggregated = True

    colors = get_climate_metric_colors(variable_code)
    data = []
    for obs in rows:
        if aggregated:
            data.append({
                "code": obs["geography_code"],
                "name_ar": obs["geography_name_ar"],
                "name_en": obs["geography_name_en"],
                "name_fr": obs["geography_name_fr"] or obs["geography_name_en"],
                "geography_type": obs["geography_type"],
                "variable": variable_code,
                "value": obs["value"],
                "unit": obs["unit"],
                "scenario_family": obs["scenario_family"],
                "scenario": obs["scenario"],
                "model_name": model_name,
                "ensemble_member": ensemble_member,
                "temporal_resolution": obs["temporal_resolution"],
                "year": obs["year"], "month": obs["month"],
                "day": obs["day"], "hour": obs["hour"],
                "source": "climate ensemble average",
                "method": _ensemble_method(model_name, ensemble_member),
                "data_quality": "ensemble_mean",
                "colors": colors,
            })
        else:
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
                "ensemble_member": obs.ensemble_member,
                "temporal_resolution": obs.temporal_resolution,
                "year": obs.year,
                "month": obs.month,
                "day": obs.day,
                "hour": obs.hour,
                "source": obs.source,
                "method": obs.method,
                "data_quality": obs.data_quality,
                "colors": colors,
            })

    return Response(data)


def _ensemble_method(model_name, ensemble_member):
    averaged = []
    if not model_name:
        averaged.append("models")
    if not ensemble_member:
        averaged.append("ensemble members")
    return "Mean across available " + " and ".join(averaged) if averaged else "Selected model and ensemble member"


@api_view(["GET"])
def future_heat_days_map(request):
    required = ("scenario", "year", "month")
    missing = [field for field in required if not request.GET.get(field)]
    if missing:
        return Response({"error": {"code": "missing_selection", "required": missing,
                                    "message": "Select a future heat-days scenario, year, and month."}},
                        status=status.HTTP_400_BAD_REQUEST)
    params = request.query_params.copy()
    params["data_type"] = "heat"
    try:
        selection = climate_cascade_options(params)["selected"]
    except CascadeSelectionError as exc:
        return Response({"error": exc.payload}, status=status.HTTP_400_BAD_REQUEST)

    variable_code = selection["variable"]
    scenario = selection["scenario"]
    scenario_family = selection.get("scenario_family")
    model_name = selection.get("model_name")
    ensemble_member = selection.get("ensemble_member")
    year = selection["year"]
    try:
        month = int(request.GET["month"])
        threshold = float(request.GET.get("threshold", 40))
    except (TypeError, ValueError):
        return Response({"error": {"code": "invalid_selection", "field": "month_or_threshold",
                                    "message": "month and threshold must be numeric."}},
                        status=status.HTTP_400_BAD_REQUEST)
    if not 1 <= month <= 12:
        return Response({"error": {"code": "invalid_selection", "field": "month",
                                    "message": "month must be between 1 and 12."}},
                        status=status.HTTP_400_BAD_REQUEST)

    qs = FutureClimateObservation.objects.filter(
        variable__code=variable_code,
        scenario=scenario,
        temporal_resolution="daily",
        year=year,
        month=month,
    )
    if scenario_family:
        qs = qs.filter(scenario_family=scenario_family)
    if model_name:
        qs = qs.filter(model_name=model_name)
    if ensemble_member:
        qs = qs.filter(ensemble_member=ensemble_member)
    geography_type = request.GET.get("geography_type")
    if geography_type:
        qs = qs.filter(geography_type=geography_type)

    series_rows = list(qs.values(
        "geography_code", "geography_name_ar", "geography_name_en", "geography_type",
        "scenario_family", "model_name", "ensemble_member",
    ).annotate(
        days_count=Count("id", filter=Q(value__gt=threshold)),
        average_temperature=Avg("value"),
        max_temperature=Max("value"),
        min_temperature=Min("value"),
    ).order_by("geography_name_ar"))

    grouped = {}
    for row in series_rows:
        key = (row["geography_type"], row["geography_code"])
        grouped.setdefault(key, []).append(row)

    colors = get_climate_metric_colors("heat_days_over_threshold")
    data = []
    for rows in grouped.values():
        first = rows[0]
        mean = lambda name: sum(row[name] or 0 for row in rows) / len(rows)
        data.append({
            "code": first["geography_code"],
            "name_ar": first["geography_name_ar"],
            "name_en": first["geography_name_en"],
            "geography_type": first["geography_type"],
            "variable": "heat_days_over_threshold",
            "source_variable": variable_code,
            "value": mean("days_count"),
            "unit": "يوم",
            "threshold": threshold,
            "average_temperature": round(mean("average_temperature"), 3),
            "max_temperature": round(mean("max_temperature"), 3),
            "min_temperature": round(mean("min_temperature"), 3),
            "scenario_family": scenario_family or first.get("scenario_family"),
            "scenario": scenario,
            "model_name": model_name,
            "ensemble_member": ensemble_member,
            "temporal_resolution": "daily_count",
            "year": year,
            "month": month,
            "day": None,
            "hour": None,
            "method": f"Derived daily threshold counts; {_ensemble_method(model_name, ensemble_member)}",
            "data_quality": "derived_indicator_from_daily",
            "colors": colors,
        })

    return Response(data)
