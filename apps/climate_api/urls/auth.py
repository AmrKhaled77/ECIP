# apps/climate_api/urls/auth.py
from django.urls import path
from apps.climate_api.api.auth.views import (
    login_view, 
    logout_view, 
    current_user_view, 
    user_list_create_view
)

urlpatterns = [
    path('login/', login_view, name='api-login'),
    path('logout/', logout_view, name='api-logout'),
    path('me/', current_user_view, name='api-current-user'),
    path('users/', user_list_create_view, name='api-user-list-create'),
]