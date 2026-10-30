# apps/climate_api/urls/auth.py
from django.urls import path
from apps.climate_api.api.auth.views import (
    csrf_cookie_view,
    current_user_view,
    login_view,
    logout_view,
    update_user_status_view,
    user_accounts_view,
)

urlpatterns = [
    path('csrf/', csrf_cookie_view, name='api-csrf'),
    path('login/', login_view, name='api-login'),
    path('logout/', logout_view, name='api-logout'),
    path('me/', current_user_view, name='api-current-user'),
    path('users/', user_accounts_view, name='api-users'),
    path('users/<int:user_id>/', update_user_status_view, name='api-user-status'),
]
