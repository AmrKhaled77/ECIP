from apps.climate_api.services.export_center.exporters.csv_exporter import build_csv_response
from apps.climate_api.services.export_center.exporters.excel_exporter import build_excel_response
from apps.climate_api.services.export_center.exporters.netcdf_exporter import build_netcdf_response
from .base import DownloadBaseView


class CsvDownloadView(DownloadBaseView):
    def get(self, request):
        export = self.build_export_request(request)
        return build_csv_response(export.dataset, export.queryset, export.limit("csv"))


class ExcelDownloadView(DownloadBaseView):
    def get(self, request):
        export = self.build_export_request(request)
        return build_excel_response(export.dataset, export.queryset, export.limit("xlsx"), export.filters)


class NetCDFDownloadView(DownloadBaseView):
    def get(self, request):
        export = self.build_export_request(request)
        return build_netcdf_response(export.dataset, export.queryset, export.limit("netcdf"), export.filters)
