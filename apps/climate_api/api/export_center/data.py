from rest_framework.response import Response

from apps.climate_api.services.export_center.datasets import summarize
from .base import ExportBaseView


class PreviewView(ExportBaseView):
    """First rows + statistical summary, shown before downloading."""

    def get(self, request):
        export = self.build_export_request(request)
        limit = export.limit("preview")
        results = [export.dataset.to_row(obj) for obj in export.queryset[:limit]]
        return Response({
            "dataset": export.dataset.name,
            "filters": export.filters,
            "summary": summarize(export.queryset),
            "limit": limit,
            "results": results,
        })


class DataView(ExportBaseView):
    """Paginated JSON rows (limit / offset) - the 'API URL' export."""

    def get(self, request):
        export = self.build_export_request(request)
        limit = export.limit("json")
        offset = export.params["offset"]
        results = [export.dataset.to_row(obj) for obj in export.queryset[offset:offset + limit]]
        return Response({
            "dataset": export.dataset.name,
            "filters": export.filters,
            "count": export.queryset.count(),
            "limit": limit,
            "offset": offset,
            "results": results,
        })
