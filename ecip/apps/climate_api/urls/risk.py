"""URLs for risk catalog, upload, actions, and zonal stats."""

from django.urls import path

from apps.climate_api.api.risk import catalog

urlpatterns = [
    path("risk-rasters/layers/", catalog.risk_raster_layers),
    path("risk-rasters/layer/<int:layer_id>/", catalog.risk_raster_layer_detail),
    path("risk-rasters/layer/<int:layer_id>/preview.png", catalog.risk_raster_preview_png),
]
