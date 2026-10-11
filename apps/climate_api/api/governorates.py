"""
API views for governorates and protected areas.
Migrated from apps.climate.views.basic
"""

from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.climate_api.models import Governorate, ProtectedArea


@api_view(["GET"])
def governorates_list(request):
    data = []

    for gov in Governorate.objects.all().order_by("name_ar"):
        data.append({
            "id": gov.id,
            "code": gov.code,
            "name_ar": gov.name_ar,
            "name_en": gov.name_en,
            "name_fr": getattr(gov, "name_fr", "") or gov.name_en,
            "lat": gov.lat,
            "lon": gov.lon,
        })

    return Response(data)


@api_view(["GET"])
def protected_areas_list(request):
    data = []

    for item in ProtectedArea.objects.all().order_by("name_ar"):
        data.append({
            "id": item.id,
            "code": item.code,
            "name_ar": item.name_ar,
            "name_en": item.name_en,
            "name_fr": getattr(item, "name_fr", "") or item.name_en,
            "designation": item.designation,
            "iucn_category": item.iucn_category,
            "area_km2": item.area_km2,
            "lat": item.lat,
            "lon": item.lon,
            "source": item.source,
            "geojson_id": item.geojson_id,
        })

    return Response(data)
