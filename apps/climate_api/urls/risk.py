"""URLs for risk catalog, upload, actions, and zonal stats."""

from django.urls import path
from apps.climate_api.api.risk import actions as views_risk_raster_actions
from apps.climate_api.api.risk import catalog
from apps.climate_api.api.risk import upload

urlpatterns = [
    path("risk-rasters/layer/<int:layer_id>/delete/",  views_risk_raster_actions.delete_risk_raster_layer,  name="risk_raster_layer_delete"),
    path("risk-rasters/layer/<int:layer_id>/publish/", views_risk_raster_actions.publish_risk_raster_layer, name="risk_raster_layer_publish"),
    path("risk-rasters/layer/<int:layer_id>/replace/", views_risk_raster_actions.replace_risk_raster_layer, name="risk_raster_layer_replace"),
    
    path("risk-rasters/layers/", catalog.risk_raster_layers),
    path("risk-rasters/layer/<int:layer_id>/", catalog.risk_raster_layer_detail),
    path("risk-rasters/layer/<int:layer_id>/preview.png", catalog.risk_raster_preview_png),
    # path("risk-rasters/catalog/", catalog.risk_raster_catalog),

    path("risk-rasters/upload/", upload.upload_risk_raster),

] 


