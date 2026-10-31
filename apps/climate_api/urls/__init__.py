"""
Root URL index for apps.climate_api.

Collects URLs from each sub-module and exposes a single urlpatterns list.
"""

from django.urls import include, path

urlpatterns = [
    path("", include("apps.climate_api.urls.climate")),
    path("", include("apps.climate_api.urls.governorates")),
    path("", include("apps.climate_api.urls.risk")),
    path("", include("apps.climate_api.urls.auth_upload")),
    path("", include("apps.climate_api.urls.export_center")),
    path("", include("apps.climate_api.urls.chatbot")),
    path("auth/", include("apps.climate_api.urls.auth")),
    path("", include("apps.climate_api.urls.governorate_profiles")),
    path("export/", include("apps.climate_api.urls.export_center")),
    path("", include("apps.climate_api.urls.markaz"))
]
