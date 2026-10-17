"""URLs for governorates and protected areas."""

from django.urls import path
from apps.climate_api.api.governorates import governorates_list, protected_areas_list

urlpatterns = [
    path("governorates/", governorates_list),
    path("protected-areas/", protected_areas_list),
]
