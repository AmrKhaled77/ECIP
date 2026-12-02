"""URLs for climate data endpoints."""

from django.urls import path
from apps.climate_api.api.climate.uploads import import_netcdf_to_db
from apps.climate_api.api.climate import (
    climate_variables_list,
    climate_observations,
    latest_climate_map,
    future_scenarios_list,
    climate_map_filters,
    future_climate_observations,
    future_climate_map,
    future_heat_days_map,
    climate_comparison,
    climate_compare,
    climate_compare_options,
    climate_compare_geographies,
    protected_area_observations,
    latest_protected_area_climate_map,
    upload_netcdf,
)

urlpatterns = [
    path("climate-variables/", climate_variables_list),
    path("climate-observations/", climate_observations),
    path("latest-climate-map/", latest_climate_map),
    path("future-scenarios/", future_scenarios_list),
    path("climate-map-filters/", climate_map_filters),
    path("future-climate-observations/", future_climate_observations),
    path("future-climate-map/", future_climate_map),
    path("future-heat-days-map/", future_heat_days_map),
    path("climate-comparison/", climate_comparison),
    path("climate-compare/", climate_compare),
    path("climate-compare/options/", climate_compare_options),
    path("climate-compare/geographies/", climate_compare_geographies),
    path("protected-area-observations/", protected_area_observations),
    path("latest-protected-area-climate-map/", latest_protected_area_climate_map),
    path("upload-netcdf/", upload_netcdf),
    path("import-netcdf/", import_netcdf_to_db),
]
