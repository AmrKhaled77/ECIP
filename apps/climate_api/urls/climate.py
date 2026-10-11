"""URLs for climate variables and future scenarios."""

from django.urls import path
from apps.climate_api.api.climate import climate_variables_list, future_scenarios_list

urlpatterns = [
    path("climate-variables/", climate_variables_list),
    path("future-scenarios/", future_scenarios_list),
]
