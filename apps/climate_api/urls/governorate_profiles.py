"""Routes for the Governorate Climate Profile feature."""

from django.urls import path

from apps.climate_api.api.governorate_profile.governorate_profiles import (
    governorate_profile,
    governorate_profile_csv,
    governorate_profile_excel,
    governorate_profile_reference,
)

urlpatterns = [
    path("governorate-profile/reference/", governorate_profile_reference, name="governorate-profile-reference"),
    path("governorate-profile/", governorate_profile, name="governorate-profile"),
    path("governorate-profile/export/csv/", governorate_profile_csv, name="governorate-profile-csv"),
    path("governorate-profile/export/excel/", governorate_profile_excel, name="governorate-profile-excel"),
]
