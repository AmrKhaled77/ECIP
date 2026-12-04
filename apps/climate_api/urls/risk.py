"""URLs for risk catalog, upload, actions, and zonal stats."""

from django.urls import path
from apps.climate_api.api.risk import actions as views_risk_raster_actions
from apps.climate_api.api.risk import catalog
from apps.climate_api.api.risk import sectors
from apps.climate_api.api.risk import upload
from apps.climate_api.api.risk import comparison
from apps.climate_api.api.risk import governorate_profile

urlpatterns = [
    path("risk-rasters/layer/<int:layer_id>/delete/",  views_risk_raster_actions.delete_risk_raster_layer,  name="risk_raster_layer_delete"),
    path("risk-rasters/layer/<int:layer_id>/publish/", views_risk_raster_actions.publish_risk_raster_layer, name="risk_raster_layer_publish"),
    path("risk-rasters/layer/<int:layer_id>/replace/", views_risk_raster_actions.replace_risk_raster_layer, name="risk_raster_layer_replace"),
    
    path("risk-rasters/layers/", catalog.risk_raster_layers),
    path("risk-rasters/compare/", comparison.compare_risk_layers, name="risk-raster-compare"),
    path("risk-rasters/scenarios/", catalog.risk_available_scenarios, name="risk-available-scenarios"),
    path("risk-rasters/layer/<int:layer_id>/", catalog.risk_raster_layer_detail),
    path("risk-rasters/layer/<int:layer_id>/preview.png", catalog.risk_raster_preview_png, name="risk-raster-preview"),
    path("profiles/governorate-risk/", governorate_profile.governorate_risk_profile, name="governorate-risk-profile"),
    path("profiles/governorate-risk/years/", governorate_profile.governorate_risk_profile, {"available_years": True}, name="governorate-risk-years"),
    # path("risk-rasters/catalog/", catalog.risk_raster_catalog),

    path("risk-rasters/upload/", upload.upload_risk_raster),

    path("sectors/<int:sector_id>/children/", sectors.sector_children, name="sector-children"),
    path("sectors/roots", sectors.root_sectors, name="sector-roots"),

    path("sectors/active", sectors.risk_Active_Sectors, name="sector-active"),
    path("years/active/<int:sector_code>", catalog.risk_available_years, name="years-active"),
    path("risk-rasters/layer/<int:layer_id>/governorate-summaries/",
    catalog.risk_governorate_summaries,),
    path("risk-rasters/layer/<int:layer_id>/markaz-summaries/",
    catalog.risk_markaz_summaries, name="risk-markaz-summaries"),

] 

