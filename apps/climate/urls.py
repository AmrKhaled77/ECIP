from django.urls import path

from .views import (

   
    governorates_list,
    protected_areas_list,
    climate_variables_list,
  
    future_scenarios_list,
    
)


urlpatterns = [
    path("governorates/", governorates_list),
    path("protected-areas/", protected_areas_list),
    path("climate-variables/", climate_variables_list),
    path("future-scenarios/", future_scenarios_list),
]