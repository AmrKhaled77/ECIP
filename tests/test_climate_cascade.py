from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APIClient

from apps.climate_api.models import (
    ClimateVariable,
    FutureClimateAvailability,
    FutureClimateObservation,
    HistoricalClimateAvailability,
)


class Values(list):
    def distinct(self):
        return Values(dict.fromkeys(self))

    def order_by(self, _field):
        return Values(sorted(self, key=lambda value: (value is None, value)))


class CatalogQuery:
    def __init__(self, rows):
        self.rows = list(rows)

    def filter(self, **filters):
        def matches(row, expression, value):
            if expression.endswith("__in"):
                return getattr(row, expression[:-4]) in value
            return getattr(row, expression) == value
        rows = [row for row in self.rows if all(matches(row, key, value) for key, value in filters.items())]
        return CatalogQuery(rows)

    def exclude(self, **filters):
        rows = self.rows
        for expression, value in filters.items():
            field, lookup = expression.split("__", 1)
            if lookup == "isnull":
                rows = [row for row in rows if (getattr(row, field) is None) != value]
        return CatalogQuery(rows)

    def values_list(self, field, flat=False):
        assert flat
        return Values(getattr(row, field) for row in self.rows)


class CatalogManager:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return CatalogQuery(self.rows)

    def filter(self, **filters):
        return CatalogQuery(self.rows).filter(**filters)


class HourQuery:
    def __init__(self, hours):
        self.hours = hours

    def exclude(self, **_filters):
        return self

    def values_list(self, field, flat=False):
        assert field == "hour" and flat
        return Values(self.hours)


class HourManager:
    def __init__(self, hours):
        self.hours = hours
        self.filters = None

    def filter(self, **filters):
        self.filters = filters
        return HourQuery(self.hours)


class VariableManager:
    def __init__(self, variables):
        self.variables = variables

    def filter(self, **filters):
        variables = self.variables
        if "id__in" in filters:
            ids = set(filters["id__in"])
            variables = [variable for variable in variables if variable.id in ids]
        if "code" in filters:
            variables = [variable for variable in variables if variable.code == filters["code"]]
        return VariableList(variables)


class VariableList(list):
    def order_by(self, field):
        return VariableList(sorted(self, key=lambda variable: getattr(variable, field)))

    def filter(self, **filters):
        return VariableList([item for item in self if all(getattr(item, key) == value for key, value in filters.items())])


class ClimateCascadeApiTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.variables = [
            SimpleNamespace(id=1, code="pre", name_ar="مطر", name_en="Precipitation", name_fr="Precipitations", unit="mm"),
            SimpleNamespace(id=2, code="tmx", name_ar="حرارة", name_en="Maximum temperature", name_fr="Temperature maximale", unit="C"),
        ]
        self.rows = [
            SimpleNamespace(variable_id=1, geography_type="governorate", scenario_family="SSP",
                scenario="SSP1-2.6", model_name="Model-A", ensemble_member="r1i1p1f1",
                temporal_resolution="monthly", year=2024, month=12, days_mask=None),
            SimpleNamespace(variable_id=1, geography_type="governorate", scenario_family="SSP",
                scenario="SSP1-2.6", model_name="Model-A", ensemble_member="r1i1p1f1",
                temporal_resolution="monthly", year=2025, month=1, days_mask=None),
            SimpleNamespace(variable_id=1, geography_type="governorate", scenario_family="SSP",
                scenario="SSP2-4.5", model_name="Model-B", ensemble_member="r2i1p1f1",
                temporal_resolution="daily", year=2025, month=2,
                days_mask=(1 << 27) | (1 << 28)),
            SimpleNamespace(variable_id=2, geography_type="governorate", scenario_family="SSP",
                scenario="SSP5-8.5", model_name="Model-C", ensemble_member="r1i1p1f1",
                temporal_resolution="monthly", year=2093, month=12, days_mask=None),
            SimpleNamespace(variable_id=1, geography_type="protected_area", scenario_family="SSP",
                scenario="SSP2-4.5", model_name="Model-D", ensemble_member="r1i1p1f1",
                temporal_resolution="monthly", year=2040, month=3, days_mask=None),
        ]

    def get(self, params=None, rows=None):
        rows = self.rows if rows is None else rows
        with patch.object(FutureClimateAvailability, "objects", CatalogManager(rows)), \
             patch.object(ClimateVariable, "objects", VariableManager(self.variables)):
            return self.client.get("/api/v1/climate-map-filters/", {"data_type": "future", **(params or {})})

    def test_valid_selection_returns_only_supported_combination_and_calendar_coverage(self):
        response = self.get({
            "variable": "pre", "geography_type": "governorate", "scenario_family": "SSP",
            "scenario": "SSP2-4.5", "model_name": "Model-B", "ensemble_member": "r2i1p1f1",
            "temporal_resolution": "daily", "year": "2025", "month": "2",
        })

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["selected"]["year"], 2025)
        self.assertEqual(body["options"]["years"], [2025])
        self.assertEqual(body["options"]["months"], [2])
        self.assertEqual(body["options"]["days"], [28, 29])
        self.assertNotIn("geography_type", body["options"])

    def test_options_cascade_from_earlier_selections(self):
        response = self.get({"variable": "pre", "geography_type": "governorate", "scenario_family": "SSP",
                             "scenario": "SSP1-2.6", "model_name": "Model-A",
                             "ensemble_member": "r1i1p1f1", "temporal_resolution": "monthly"})

        self.assertEqual(response.status_code, 200)
        options = response.json()["options"]
        self.assertEqual(options["scenarios"], ["SSP1-2.6", "SSP2-4.5"])
        self.assertEqual(options["models"], ["Model-A"])
        self.assertEqual(options["ensemble_members"], ["r1i1p1f1"])
        self.assertEqual(options["temporal_resolutions"], ["monthly"])
        self.assertEqual(options["years"], [2024, 2025])
        self.assertEqual(options["months"], [])

    def test_empty_catalog_returns_empty_options_without_defaults(self):
        response = self.get(rows=[])

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["selected"], {})
        self.assertEqual(response.json()["options"]["variables"], [])
        self.assertNotIn("geography_types", response.json()["options"])

    def test_incompatible_selection_is_rejected_with_supported_values(self):
        response = self.get({
            "variable": "pre", "geography_type": "governorate", "scenario_family": "SSP",
            "scenario": "SSP1-2.6", "model_name": "Model-B",
        })

        self.assertEqual(response.status_code, 400)
        error = response.json()["error"]
        self.assertEqual(error["code"], "invalid_selection")
        self.assertEqual(error["field"], "model_name")
        self.assertEqual(error["allowed_values"], ["Model-A"])

    def test_downstream_selection_requires_every_prior_filter(self):
        response = self.get({"scenario": "SSP1-2.6"})

        self.assertEqual(response.status_code, 400)
        error = response.json()["error"]
        self.assertEqual(error["code"], "missing_prerequisite")
        self.assertEqual(error["required"], ["variable"])

    def test_invalid_day_is_rejected_using_catalog_day_mask(self):
        response = self.get({
            "variable": "pre", "geography_type": "governorate", "scenario_family": "SSP",
            "scenario": "SSP2-4.5", "model_name": "Model-B", "ensemble_member": "r2i1p1f1",
            "temporal_resolution": "daily", "year": "2025", "month": "2", "day": "30",
        })

        self.assertEqual(response.status_code, 400)
        error = response.json()["error"]
        self.assertEqual(error["field"], "day")
        self.assertEqual(error["allowed_values"], [28, 29])

    def test_years_are_scoped_to_the_selected_model_and_member(self):
        response = self.get({
            "variable": "pre", "scenario_family": "SSP", "scenario": "SSP2-4.5",
            "model_name": "Model-B", "ensemble_member": "r2i1p1f1",
            "temporal_resolution": "daily",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["options"]["years"], [2025])

    def test_historical_options_use_catalog_variable_year_and_month_coverage(self):
        rows = [
            SimpleNamespace(dataset="governorate", variable_id=1, source="source-a", data_mode="imported", year=2024, month=11),
            SimpleNamespace(dataset="governorate", variable_id=1, source="source-a", data_mode="imported", year=2024, month=12),
            SimpleNamespace(dataset="protected_area", variable_id=1, source="source-b", data_mode="imported", year=2025, month=2),
            SimpleNamespace(dataset="governorate", variable_id=2, source="source-c", data_mode="imported", year=2024, month=7),
        ]
        with patch.object(HistoricalClimateAvailability, "objects", CatalogManager(rows)), \
             patch.object(ClimateVariable, "objects", VariableManager(self.variables)):
            response = self.client.get("/api/v1/climate-map-filters/", {
                "data_type": "historical", "variable": "pre", "year": "2024",
            })

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["options"]["years"], [2024, 2025])
        self.assertEqual(body["options"]["months"], [11, 12])
        self.assertEqual(body["selected"]["year"], 2024)
        self.assertEqual(body["options"]["days"], [])

    def test_hour_options_come_from_matching_hourly_observations(self):
        hourly_rows = [
            SimpleNamespace(variable_id=1, geography_type="governorate", scenario_family="SSP",
                scenario="SSP1-2.6", model_name="Model-A", ensemble_member="r1i1p1f1",
                temporal_resolution="hourly", year=2025, month=2, days_mask=1 << 27),
        ]
        hours = HourManager([0, 6, 18])
        params = {
            "variable": "pre", "scenario_family": "SSP", "scenario": "SSP1-2.6",
            "model_name": "Model-A", "ensemble_member": "r1i1p1f1",
            "temporal_resolution": "hourly", "year": "2025", "month": "2", "day": "28",
        }
        with patch.object(FutureClimateAvailability, "objects", CatalogManager(hourly_rows)), \
             patch.object(ClimateVariable, "objects", VariableManager(self.variables)), \
             patch.object(FutureClimateObservation, "objects", hours):
            response = self.client.get("/api/v1/climate-map-filters/", params)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["options"]["hours"], [0, 6, 18])
        self.assertEqual(hours.filters["model_name"], "Model-A")
        self.assertEqual(hours.filters["ensemble_member"], "r1i1p1f1")

    def test_selected_hour_must_exist_in_observations(self):
        hourly_rows = [
            SimpleNamespace(variable_id=1, geography_type="governorate", scenario_family="SSP",
                scenario="SSP1-2.6", model_name="Model-A", ensemble_member="r1i1p1f1",
                temporal_resolution="hourly", year=2025, month=2, days_mask=1 << 27),
        ]
        params = {
            "variable": "pre", "scenario_family": "SSP", "scenario": "SSP1-2.6",
            "model_name": "Model-A", "ensemble_member": "r1i1p1f1",
            "temporal_resolution": "hourly", "year": "2025", "month": "2", "day": "28", "hour": "23",
        }
        with patch.object(FutureClimateAvailability, "objects", CatalogManager(hourly_rows)), \
             patch.object(ClimateVariable, "objects", VariableManager(self.variables)), \
             patch.object(FutureClimateObservation, "objects", HourManager([0, 6, 18])):
            response = self.client.get("/api/v1/climate-map-filters/", params)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["field"], "hour")
        self.assertEqual(response.json()["error"]["allowed_values"], [0, 6, 18])

    def test_heat_filters_infer_tmx_and_daily_resolution_from_available_records(self):
        rows = [
            SimpleNamespace(variable_id=2, geography_type="governorate", scenario_family="SSP",
                scenario="SSP5-8.5", model_name="Model-C", ensemble_member="r1i1p1f1",
                temporal_resolution="daily", year=2093, month=12, days_mask=1 << 30),
        ]
        with patch.object(FutureClimateAvailability, "objects", CatalogManager(rows)), \
             patch.object(ClimateVariable, "objects", VariableManager(self.variables)):
            response = self.client.get("/api/v1/climate-map-filters/", {"data_type": "heat"})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["selected"]["variable"], "tmx")
        self.assertEqual(body["selected"]["temporal_resolution"], "daily")
        self.assertEqual(body["selected"]["scenario_family"], "SSP")
        self.assertEqual(body["options"]["scenarios"], ["SSP5-8.5"])
        self.assertEqual(body["options"]["days"], [])
