"""Risk layer catalog — list and retrieve GeoTIFF layers."""

from django.conf import settings
from django.db.models import Count
from django.http import HttpResponse, JsonResponse
from rest_framework.decorators import api_view

from apps.climate_api.models.risk import RiskGeotiffLayer ,SectorRiskCategory
from rest_framework.decorators import api_view
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from rest_framework import serializers


class SectorRiskCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = SectorRiskCategory
        fields = [
            "id", "code", "name_en", "name_ar", "name_fr",
            "level", "sort_order", "is_active", "parent",
        ]

def get_descendants(sector):
    """Return all descendants (children, grandchildren, ...) level by level."""
    result = []
    current_ids = [sector.id]
    while current_ids:
        children = list(
            SectorRiskCategory.objects.filter(parent_id__in=current_ids)
        )
        result.extend(children)
        current_ids = [c.id for c in children]
    return result


@api_view(["GET"])
def sector_children(request, sector_id):

    sector = get_object_or_404(SectorRiskCategory, pk=sector_id)

    # ?recursive=true -> all descendants, otherwise direct children only
    recursive = request.query_params.get("recursive", "false").lower() == "true"

    if recursive:
        children = get_descendants(sector)
        children.sort(key=lambda c: (c.level, c.sort_order))
    else:
        children = SectorRiskCategory.objects.filter(
            parent=sector
        ).order_by("sort_order")

    # Optional: ?active_only=true
    if request.query_params.get("active_only", "false").lower() == "true":
        children = [c for c in children if c.is_active]

    return Response({
        "sector": SectorRiskCategorySerializer(sector).data,
        "count": len(children),
        "children": SectorRiskCategorySerializer(children, many=True).data,
    })

@api_view(["GET"])
def root_sectors(request):
    sectors = SectorRiskCategory.objects.filter(
        parent__isnull=True
    ).order_by("sort_order")

    # Optional: ?active_only=true
    if request.query_params.get("active_only", "false").lower() == "true":
        sectors = sectors.filter(is_active=True)

    return Response({
        "count": sectors.count(),
        "sectors": SectorRiskCategorySerializer(sectors, many=True).data,
    })

@api_view(["GET"])
def risk_Active_Sectors(request):
    """List all sectors with at least one active layer."""
    qs = (
        RiskGeotiffLayer.objects.filter(is_active=True)
        .values("sector_code")
        .annotate(layer_count=Count("id"))
        .order_by("sector_code")
    )
    return JsonResponse(
        {"ok": True, "sectors": list(qs)},
        json_dumps_params={"ensure_ascii": False},
    )

