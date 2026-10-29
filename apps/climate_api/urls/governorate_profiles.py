"""Routes for the Governorate Climate Profile feature."""

from django.urls import path

from apps.climate_api.api.governorate_profile.governorate_profiles import (
    governorate_profile,
    governorate_profile_csv,
    governorate_profile_excel,
    governorate_profile_reference,
)

urlpatterns = [
    path("profiles/governorate-v2/reference/", governorate_profile_reference, name="governorate-profile-reference"),
    path("profiles/governorate-v2/", governorate_profile, name="governorate-profile"),
    path("profiles/governorate-v2.csv/", governorate_profile_csv, name="governorate-profile-csv"),
    path("profiles/governorate-v2.xlsx/", governorate_profile_excel, name="governorate-profile-excel"),
]
