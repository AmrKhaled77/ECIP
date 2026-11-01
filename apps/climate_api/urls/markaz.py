from django.urls import path
import apps.climate_api.api.markaz.views as views

urlpatterns = [
    path("markaz/", views.markaz_list),
    path("markaz/geojson/", views.markaz_geojson),
    path("markaz/lookup/", views.markaz_lookup),
    path("markaz-climate-map/", views.markaz_climate_map),
    path("markaz-future-climate-map/", views.markaz_future_climate_map),
    path("markaz-climate-period-map/", views.markaz_climate_period_map),
    path("markaz-climate/", views.markaz_climate_series),
]
