from django.core.cache import cache
from django.db import connection
from django.db.models import Max, Min
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.climate_api.models import (
    ClimateObservation,
    ClimateVariable,
    FutureClimateObservation,
    Governorate,
    ProtectedArea,
    ProtectedAreaClimateObservation,
    RiskGeotiffLayer,
)
from apps.climate_api.services.export_center.constants import REFERENCE_CACHE_SECONDS
from apps.climate_api.services.export_center.datasets import DATASETS
from apps.climate_api.services.export_center.throttles import ExportScopedThrottle

FORMATS = ["json", "csv", "xlsx", "netcdf", "geotiff"]

COUNTED_MODELS = {
    "governorate": Governorate,
    "protected_area": ProtectedArea,
    "variable": ClimateVariable,
    "historical": ClimateObservation,
    "protected_area_historical": ProtectedAreaClimateObservation,
    "future": FutureClimateObservation,
    "risk_layer": RiskGeotiffLayer,
}


class HealthView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = []

    def get(self, request):
        counts = {}
        for key, model in COUNTED_MODELS.items():
            try:
                counts[key] = model.objects.count()
            except Exception:  # missing table: report, don't crash
                counts[key] = None
        return Response({
            "status": "ok" if all(v is not None for v in counts.values()) else "degraded",
            "database": {"engine": connection.vendor, "name": connection.settings_dict.get("NAME")},
            "counts": counts,
            "formats": FORMATS,
        })


class ReferenceView(APIView):
    """Everything the frontend needs to build the filter dropdowns."""
    permission_classes = [AllowAny]
    throttle_classes = [ExportScopedThrottle]
    throttle_scope = "export"
    cache_key = "export_center:reference:v1"

    def get(self, request):
        payload = cache.get(self.cache_key)
        if payload is None:
            payload = self.build_payload()
            cache.set(self.cache_key, payload, REFERENCE_CACHE_SECONDS)
        return Response(payload)

    @staticmethod
    def build_payload():
        name_fields = ("code", "name_ar", "name_en", "name_fr")

        def distinct(field, limit=None):
            queryset = (
                FutureClimateObservation.objects.order_by(field)
                .values_list(field, flat=True).distinct()
            )
            return list(queryset[:limit] if limit else queryset)

        year_ranges = {
            name: dataset.model.objects.aggregate(min=Min("year"), max=Max("year"))
            for name, dataset in DATASETS.items()
        }
        return {
            "datasets": sorted(DATASETS),
            "variables": list(ClimateVariable.objects.order_by("code").values(*name_fields, "unit")),
            "governorates": list(Governorate.objects.order_by("name_en").values(*name_fields)),
            "protected_areas": list(ProtectedArea.objects.order_by("name_en").values(*name_fields)),
            "future": {
                "scenario_families": distinct("scenario_family"),
                "scenarios": distinct("scenario"),
                "temporal_resolutions": distinct("temporal_resolution"),
                "models": distinct("model_name", limit=250),
            },
            "year_ranges": year_ranges,
        }
