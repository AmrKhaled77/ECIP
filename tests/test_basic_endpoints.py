import pytest
from rest_framework.test import APIClient

from apps.climate_api.models import (
    ClimateVariable,
    FutureClimateObservation,
    FutureClimateAvailability,
    Governorate,
    ProtectedArea,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def client():
    return APIClient()


def test_governorates_list_orders_by_arabic_name_and_falls_back_to_english_french(client):
    Governorate.objects.create(code="giza", name_ar="الجيزة", name_en="Giza", lat=30.0, lon=31.2)
    Governorate.objects.create(code="cairo", name_ar="أسوان", name_en="Aswan", name_fr="Assouan")

    response = client.get("/api/v1/governorates/")

    assert response.status_code == 200
    rows = response.json()
    assert [r["code"] for r in rows] == sorted(
        [r["code"] for r in rows], key=lambda c: {"cairo": 0, "giza": 1}[c]
    )
    by_code = {r["code"]: r for r in rows}
    assert by_code["giza"]["name_fr"] == "Giza"
    assert by_code["cairo"]["name_fr"] == "Assouan"


def test_protected_areas_list(client):
    ProtectedArea.objects.create(code="ras-mohamed", name_ar="رأس محمد", name_en="Ras Mohamed")

    rows = client.get("/api/v1/protected-areas/").json()

    assert len(rows) == 1
    assert rows[0]["code"] == "ras-mohamed"
    assert rows[0]["name_fr"] == "Ras Mohamed"


def test_climate_variables_list_is_ordered_by_code(client):
    ClimateVariable.objects.create(code="tmax", name_ar="عظمى", name_en="Max temp")
    ClimateVariable.objects.create(code="pr", name_ar="مطر", name_en="Rain", name_fr="Pluie")

    rows = client.get("/api/v1/climate-variables/").json()

    assert [r["code"] for r in rows] == ["pr", "tmax"]
    assert rows[0]["name_fr"] == "Pluie"


def test_future_scenarios_options_are_catalog_backed(client):
    var = ClimateVariable.objects.create(code="tmax", name_ar="x", name_en="x")
    common = dict(
        geography_type="governorate",
        geography_code="giza",
        variable=var,
        scenario_family="SSP",
        scenario="SSP2-4.5",
        model_name="m1",
        temporal_resolution="monthly",
        month=1,
        value=1.0,
    )
    FutureClimateObservation.objects.create(year=2030, **common)
    FutureClimateObservation.objects.create(year=2031, **common)
    FutureClimateAvailability.objects.create(
        variable_id=var.id, geography_type="governorate", scenario_family="SSP",
        scenario="SSP2-4.5", model_name="m1", ensemble_member="r1i1p1f1",
        temporal_resolution="monthly", year=2030, month=1, geography_count=1,
        row_count=1, days_mask=None,
    )

    body = client.get("/api/v1/future-scenarios/", {"variable": "tmax"}).json()

    assert body["selected"] == {"variable": "tmax"}
    assert body["options"]["scenarios"] == []
    assert body["options"]["geography_types"] == ["governorate"]
