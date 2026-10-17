"""URLs for the export center (all under /api/v1/export/)."""

from django.urls import path

from apps.climate_api.api.export_center import (
    CsvDownloadView,
    DataView,
    ExcelDownloadView,
    HealthView,
    NetCDFDownloadView,
    PreviewView,
    ReferenceView,
    RiskLayerDownloadView,
    RiskLayerListView,
)

urlpatterns = [
    # meta
    path("export/health/", HealthView.as_view(), name="export-health"),
    path("export/reference/", ReferenceView.as_view(), name="export-reference"),
    # data
    path("export/preview/", PreviewView.as_view(), name="export-preview"),
    path("export/data/", DataView.as_view(), name="export-data"),
    # downloads
    path("export/download/csv/", CsvDownloadView.as_view(), name="export-download-csv"),
    path("export/download/xlsx/", ExcelDownloadView.as_view(), name="export-download-xlsx"),
    path("export/download/netcdf/", NetCDFDownloadView.as_view(), name="export-download-netcdf"),
    # risk GeoTIFF layers
    path("export/risk-layers/", RiskLayerListView.as_view(), name="export-risk-layers"),
    path(
        "export/risk-layers/<int:layer_id>/download/",
        RiskLayerDownloadView.as_view(),
        name="export-risk-layer-download",
    ),
]
