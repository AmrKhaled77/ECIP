from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from apps.climate_api.models import RiskGeotiffLayer
from apps.climate_api.services.export_center.constants import resolve_limit
from apps.climate_api.services.export_center.exporters.common import attachment_header
from apps.climate_api.services.export_center.rasters import resolve_managed_path
from apps.climate_api.services.export_center.serializers import RiskLayerQuerySerializer

from .base import ExportBaseView

RISK_FIELDS = (
    "id", "sector_code", "sector_name_ar", "sector_name_en",
    "subsector_code", "subsector_name_ar", "subsector_name_en",
    "hazard_code", "hazard_name_ar", "hazard_name_en",
    "year", "scenario", "temporal_resolution", "source_file_name", "crs",
    "scaled_min", "scaled_max", "scaled_mean",
)
FILTER_FIELDS = ("sector_code", "subsector_code", "hazard_code", "scenario", "year")


class RiskLayerListView(ExportBaseView):
    def get(self, request):
        serializer = RiskLayerQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        params = serializer.validated_data

        filters = {f: params[f] for f in FILTER_FIELDS if params.get(f) not in (None, "")}
        limit = resolve_limit("risk_layers", params.get("limit"))
        queryset = RiskGeotiffLayer.objects.filter(is_active=True, **filters)
        queryset = queryset.order_by("sector_code", "subsector_code", "hazard_code", "year", "scenario")
        return Response({
            "count": queryset.count(),
            "limit": limit,
            "results": list(queryset.values(*RISK_FIELDS)[:limit]),
        })


class RiskLayerDownloadView(ExportBaseView):
    throttle_scope = "export_download"

    def get(self, request, layer_id):
        layer = get_object_or_404(RiskGeotiffLayer, id=layer_id, is_active=True)
        path = resolve_managed_path(layer.raster_file_path)
        if path is None:
            raise NotFound("The registered GeoTIFF file is missing on disk.")
        if path.suffix.lower() not in {".tif", ".tiff"}:
            raise ValidationError("The registered file is not a GeoTIFF.")

        response = FileResponse(open(path, "rb"), content_type="image/tiff")
        response["Content-Disposition"] = attachment_header(layer.source_file_name or path.name)
        return response
