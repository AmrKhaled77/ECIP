"""Future scenarios: future-scenarios/, future-climate-observations/"""
from rest_framework.decorators import api_view
from rest_framework.response import Response


from apps.climate_api.models import FutureClimateObservation
from apps.climate_api.services.climate_cascade import (
    CascadeSelectionError, climate_cascade_options,
)


@api_view(["GET"])
def future_scenarios_list(request):
    """Dynamic, catalog-backed cascade selectors for future climate coverage."""
    try:
        return Response(climate_cascade_options(request.query_params))
    except CascadeSelectionError as exc:
        return Response({"error": exc.payload}, status=400)


@api_view(["GET"])
def climate_map_filters(request):
    """Catalog-backed filters shared by historical, future, and heat maps."""
    try:
        return Response(climate_cascade_options(request.query_params))
    except CascadeSelectionError as exc:
        return Response({"error": exc.payload}, status=400)


@api_view(["GET"])
def future_climate_observations(request):
    geography_type = request.GET.get("geography_type")
    geography_code = request.GET.get("geography_code")
    variable_code = request.GET.get("variable")
    scenario_family = request.GET.get("scenario_family")
    scenario = request.GET.get("scenario")
    model_name = request.GET.get("model_name")
    temporal_resolution = request.GET.get("temporal_resolution")
    year = request.GET.get("year")
    month = request.GET.get("month")
    day = request.GET.get("day")
    hour = request.GET.get("hour")

    qs = FutureClimateObservation.objects.select_related("variable").all()

    if geography_type:
        qs = qs.filter(geography_type=geography_type)
    if geography_code:
        qs = qs.filter(geography_code=geography_code)
    if variable_code:
        qs = qs.filter(variable__code=variable_code)
    if scenario_family:
        qs = qs.filter(scenario_family=scenario_family)
    if scenario:
        qs = qs.filter(scenario=scenario)
    if model_name:
        qs = qs.filter(model_name=model_name)
    if temporal_resolution:
        qs = qs.filter(temporal_resolution=temporal_resolution)
    if year:
        qs = qs.filter(year=int(year))
    if month:
        qs = qs.filter(month=int(month))
    if day:
        qs = qs.filter(day=int(day))
    if hour is not None and hour != "":
        qs = qs.filter(hour=int(hour))

    qs = qs.order_by("year", "month", "day", "hour", "geography_code")[:10000]

    data = []
    for obs in qs:
        data.append({
            "geography_type": obs.geography_type,
            "geography_code": obs.geography_code,
            "geography_name_ar": obs.geography_name_ar,
            "geography_name_en": obs.geography_name_en,
            "geography_name_fr": getattr(obs, "geography_name_fr", "") or obs.geography_name_en,
            "variable": obs.variable.code,
            "variable_name_ar": obs.variable.name_ar,
            "variable_name_en": obs.variable.name_en,
            "scenario_family": obs.scenario_family,
            "scenario": obs.scenario,
            "model_name": obs.model_name,
            "ensemble_member": obs.ensemble_member,
            "temporal_resolution": obs.temporal_resolution,
            "year": obs.year,
            "month": obs.month,
            "day": obs.day,
            "hour": obs.hour,
            "value": obs.value,
            "unit": obs.unit or obs.variable.unit,
            "source": obs.source,
            "method": obs.method,
            "data_quality": obs.data_quality,
        })

    return Response(data)
