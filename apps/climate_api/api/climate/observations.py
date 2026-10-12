"""Historical observations: climate-observations/, protected-area-observations/"""
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.climate_api.models import (
    ClimateObservation,
    ProtectedAreaClimateObservation,
)
@api_view(["GET"])
def climate_observations(request):
    governorate_code = request.GET.get("governorate")
    variable_code = request.GET.get("variable")
    year = request.GET.get("year")
    month = request.GET.get("month")
    source = request.GET.get("source")

    qs = ClimateObservation.objects.select_related(
        "governorate",
        "variable"
    ).all()

    if governorate_code:
        qs = qs.filter(governorate__code=governorate_code)

    if variable_code:
        qs = qs.filter(variable__code=variable_code)

    if year:
        qs = qs.filter(year=int(year))

    if month:
        qs = qs.filter(month=int(month))

    if source:
        qs = qs.filter(source=source)

    qs = qs.order_by("year", "month")[:5000]

    data = []

    for obs in qs:
        data.append({
            "governorate": obs.governorate.name_ar,
            "governorate_en": obs.governorate.name_en,
            "governorate_fr": getattr(obs.governorate, "name_fr", "") or obs.governorate.name_en,
            "governorate_code": obs.governorate.code,
            "lat": obs.governorate.lat,
            "lon": obs.governorate.lon,
            "variable": obs.variable.code,
            "variable_name_ar": obs.variable.name_ar,
            "variable_name_en": obs.variable.name_en,
            "variable_name_fr": getattr(obs.variable, "name_fr", "") or obs.variable.name_en,
            "year": obs.year,
            "month": obs.month,
            "value": obs.value,
            "unit": obs.variable.unit,
            "source": obs.source,
            "data_mode": obs.data_mode,
        })

    return Response(data)


@api_view(["GET"])
def protected_area_observations(request):
    protected_area_code = request.GET.get("protected_area")
    variable_code = request.GET.get("variable")
    year = request.GET.get("year")
    month = request.GET.get("month")
    source = request.GET.get("source")

    qs = ProtectedAreaClimateObservation.objects.select_related(
        "protected_area",
        "variable"
    ).all()

    if protected_area_code:
        qs = qs.filter(protected_area__code=protected_area_code)

    if variable_code:
        qs = qs.filter(variable__code=variable_code)

    if year:
        qs = qs.filter(year=int(year))

    if month:
        qs = qs.filter(month=int(month))

    if source:
        qs = qs.filter(source=source)

    qs = qs.order_by("year", "month")[:5000]

    data = []

    for obs in qs:
        data.append({
            "protected_area": obs.protected_area.name_ar,
            "protected_area_en": obs.protected_area.name_en,
            "protected_area_fr": getattr(obs.protected_area, "name_fr", "") or obs.protected_area.name_en,
            "protected_area_code": obs.protected_area.code,
            "lat": obs.protected_area.lat,
            "lon": obs.protected_area.lon,
            "variable": obs.variable.code,
            "variable_name_ar": obs.variable.name_ar,
            "variable_name_en": obs.variable.name_en,
            "year": obs.year,
            "month": obs.month,
            "value": obs.value,
            "unit": obs.variable.unit,
            "source": obs.source,
            "data_mode": obs.data_mode,
        })

    return Response(data)
