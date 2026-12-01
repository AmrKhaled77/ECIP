# apps/climate_api/urls/auth.py
from django.urls import path
from apps.climate_api.api.auth.views import (
    change_password_view,
    approve_upload_view,
    csrf_cookie_view,
    current_user_view,
    decline_upload_view,
    login_view,
    logout_view,
    update_user_status_view,
    upload_history_view,
    upload_history_raster_preview_view,
    upload_history_rows_view,
    user_accounts_view,
)

urlpatterns = [
    path('csrf/', csrf_cookie_view, name='api-csrf'),
    path('login/', login_view, name='api-login'),
    path('logout/', logout_view, name='api-logout'),
    path('me/', current_user_view, name='api-current-user'),
    path('password/change/', change_password_view, name='api-password-change'),
    path('users/', user_accounts_view, name='api-users'),
    path('users/<int:user_id>/', update_user_status_view, name='api-user-status'),
    path('uploads/', upload_history_view, name='api-upload-history'),
    path('uploads/<int:upload_id>/approve/', approve_upload_view, name='api-upload-approve'),
    path('uploads/<int:upload_id>/decline/', decline_upload_view, name='api-upload-decline'),
    path('uploads/<int:upload_id>/preview.png', upload_history_raster_preview_view, name='api-upload-raster-preview'),
    path('uploads/<int:upload_id>/rows/', upload_history_rows_view, name='api-upload-history-rows'),
]
