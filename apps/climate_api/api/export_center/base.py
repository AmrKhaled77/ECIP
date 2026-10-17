from dataclasses import dataclass

from django.db.models import QuerySet
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from apps.climate_api.services.export_center.constants import NON_FILTER_PARAMS, resolve_limit
from apps.climate_api.services.export_center.datasets import Dataset, get_dataset
from apps.climate_api.services.export_center.serializers import ExportQuerySerializer
from apps.climate_api.services.export_center.throttles import ExportScopedThrottle


@dataclass(frozen=True)
class ExportRequest:
    """A validated request: which dataset, which rows, which params."""
    dataset: Dataset
    queryset: QuerySet
    params: dict

    @property
    def filters(self) -> dict:
        return {k: v for k, v in self.params.items() if k not in NON_FILTER_PARAMS}

    def limit(self, kind: str) -> int:
        return resolve_limit(kind, self.params.get("limit"))


class ExportBaseView(APIView):
    # Export data is public like the other ECIP climate endpoints.
    # To restrict it, swap in apps.climate_api.api.auth.permissions.IsAdminOrStaff here.
    permission_classes = [AllowAny]
    throttle_classes = [ExportScopedThrottle]
    throttle_scope = "export"

    def build_export_request(self, request) -> ExportRequest:
        serializer = ExportQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        params = dict(serializer.validated_data)
        dataset = get_dataset(params["dataset"])
        return ExportRequest(dataset, dataset.get_queryset(params), params)


class DownloadBaseView(ExportBaseView):
    throttle_scope = "export_download"
