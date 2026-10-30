from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APIClient


class MapQuery:
    def __init__(self, rows):
        self.rows = rows
        self.filters = []

    def select_related(self, *_args):
        return self

    def filter(self, **kwargs):
        self.filters.append(kwargs)
        return self

    def order_by(self, *_args):
        return self

    def values(self, *_args):
        return self

    def annotate(self, **_kwargs):
        return self

    def __iter__(self):
        return iter(self.rows)


class ClimateMapFilterTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.params = {
            "geography_type": "governorate", "variable": "pre",
            "scenario_family": "SSP", "scenario": "SSP2-4.5",
            "model_name": "Model-B", "ensemble_member": "r2i1p1f1",
            "temporal_resolution": "daily", "year": 2040, "month": 7, "day": 12,
        }
        self.selected = {
            "geography_type": "governorate", "variable": "pre",
            "scenario_family": "SSP", "scenario": "SSP2-4.5",
            "model_name": "Model-B", "ensemble_member": "r2i1p1f1",
            "temporal_resolution": "daily", "year": 2040, "month": 7,
        }

    def test_future_map_rejects_missing_filters_instead_of_using_defaults(self):
        response = self.client.get("/api/v1/future-climate-map/")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "missing_selection")

    def test_future_map_filters_selected_ensemble_member_and_day(self):
        variable = SimpleNamespace(code="pre", unit="mm")
        row = SimpleNamespace(
            geography_code="G1", geography_name_ar="محافظة", geography_name_en="Governorate",
            geography_name_fr="", geography_type="governorate", variable=variable,
            value=4.5, unit="mm", scenario_family="SSP", scenario="SSP2-4.5",
            model_name="Model-B", ensemble_member="r2i1p1f1", temporal_resolution="daily",
            year=2040, month=7, day=12, hour=None, source="source", method="method",
            data_quality="good",
        )
        query = MapQuery([row])
        cascade = {"selected": {**self.selected, "day": 12}, "options": {"days": [12]}}
        with patch("apps.climate_api.api.climate.maps.climate_cascade_options", return_value=cascade), \
             patch("apps.climate_api.api.climate.maps.FutureClimateObservation.objects", query):
            response = self.client.get("/api/v1/future-climate-map/", self.params)

        self.assertEqual(response.status_code, 200)
        self.assertIn({"model_name": "Model-B"}, query.filters)
        self.assertIn({"ensemble_member": "r2i1p1f1"}, query.filters)
        self.assertIn({"day": 12}, query.filters)
        self.assertEqual(response.json()[0]["ensemble_member"], "r2i1p1f1")

    def test_future_map_without_model_filters_returns_ensemble_mean_for_selected_governorate(self):
        row = {
            "geography_code": "aswan", "geography_name_ar": "أسوان",
            "geography_name_en": "Aswan", "geography_name_fr": "Assouan",
            "geography_type": "governorate", "unit": "mm", "scenario_family": "SSP",
            "scenario": "SSP2-4.5", "temporal_resolution": "monthly", "year": 2040,
            "month": 7, "day": None, "hour": None, "value": 12.5,
        }
        params = {key: value for key, value in self.params.items()
                  if key not in ("model_name", "ensemble_member", "day", "temporal_resolution")}
        params.update({"temporal_resolution": "monthly", "geography_code": "aswan"})
        selected = {key: value for key, value in self.selected.items()
                    if key not in ("model_name", "ensemble_member")}
        selected["temporal_resolution"] = "monthly"
        query = MapQuery([row])
        with patch("apps.climate_api.api.climate.maps.climate_cascade_options",
                   return_value={"selected": selected, "options": {"days": []}}), \
             patch("apps.climate_api.api.climate.maps.FutureClimateObservation.objects", query):
            response = self.client.get("/api/v1/future-climate-map/", params)

        self.assertEqual(response.status_code, 200)
        self.assertIn({"geography_code": "aswan"}, query.filters)
        self.assertEqual(response.json()[0]["value"], 12.5)
        self.assertEqual(response.json()[0]["model_name"], None)
        self.assertEqual(response.json()[0]["data_quality"], "ensemble_mean")

    def test_future_map_without_geography_filter_queries_all_catalog_geographies(self):
        params = {
            "variable": "pre", "scenario_family": "SSP", "scenario": "SSP2-4.5",
            "temporal_resolution": "monthly", "year": 2040, "month": 7,
        }
        selected = {key: value for key, value in params.items() if key != "temporal_resolution"}
        selected["temporal_resolution"] = "monthly"
        row = {
            "geography_code": "PA-1", "geography_name_ar": "محمية", "geography_name_en": "Protected area",
            "geography_name_fr": "", "geography_type": "protected_area", "unit": "mm",
            "scenario_family": "SSP", "scenario": "SSP2-4.5", "temporal_resolution": "monthly",
            "year": 2040, "month": 7, "day": None, "hour": None, "value": 1.5,
        }
        query = MapQuery([row])
        with patch("apps.climate_api.api.climate.maps.climate_cascade_options",
                   return_value={"selected": selected, "options": {"days": [], "hours": []}}), \
             patch("apps.climate_api.api.climate.maps.FutureClimateObservation.objects", query):
            response = self.client.get("/api/v1/future-climate-map/", params)

        self.assertEqual(response.status_code, 200)
        self.assertNotIn({"geography_type": "governorate"}, query.filters)
        self.assertEqual(response.json()[0]["geography_type"], "protected_area")

    def test_future_hourly_map_filters_the_selected_hour(self):
        params = {
            "variable": "pre", "scenario_family": "SSP", "scenario": "SSP2-4.5",
            "model_name": "Model-B", "ensemble_member": "r2i1p1f1",
            "temporal_resolution": "hourly", "year": 2040, "month": 7, "day": 12, "hour": 18,
        }
        selected = {**self.selected, **{key: value for key, value in params.items()}}
        selected["year"] = 2040
        selected["month"] = 7
        row = SimpleNamespace(
            geography_code="G1", geography_name_ar="محافظة", geography_name_en="Governorate",
            geography_name_fr="", geography_type="governorate", variable=SimpleNamespace(code="pre", unit="mm"),
            value=4.5, unit="mm", scenario_family="SSP", scenario="SSP2-4.5",
            model_name="Model-B", ensemble_member="r2i1p1f1", temporal_resolution="hourly",
            year=2040, month=7, day=12, hour=18, source="source", method="method", data_quality="good",
        )
        query = MapQuery([row])
        with patch("apps.climate_api.api.climate.maps.climate_cascade_options",
                   return_value={"selected": selected, "options": {"days": [12], "hours": [18]}}), \
             patch("apps.climate_api.api.climate.maps.FutureClimateObservation.objects", query):
            response = self.client.get("/api/v1/future-climate-map/", params)

        self.assertEqual(response.status_code, 200)
        self.assertIn({"hour": 18}, query.filters)
        self.assertEqual(response.json()[0]["hour"], 18)

    def test_heat_days_map_uses_selected_model_and_ensemble_member_across_geographies(self):
        params = {
            "variable": "tmx", "scenario_family": "SSP", "scenario": "SSP2-4.5",
            "model_name": "Model-B", "ensemble_member": "r2i1p1f1",
            "year": 2040, "month": 7,
        }
        row = {
            "geography_code": "PA-1", "geography_name_ar": "محمية", "geography_name_en": "Protected area",
            "geography_type": "protected_area", "scenario_family": "SSP", "model_name": "Model-B",
            "ensemble_member": "r2i1p1f1", "days_count": 3, "average_temperature": 41.25,
            "max_temperature": 43, "min_temperature": 40.5,
        }
        query = MapQuery([row])
        selected = {**params, "temporal_resolution": "daily"}
        with patch("apps.climate_api.api.climate.maps.climate_cascade_options",
                   return_value={"selected": selected, "options": {}}), \
             patch("apps.climate_api.api.climate.maps.FutureClimateObservation.objects", query):
            response = self.client.get("/api/v1/future-heat-days-map/", params)

        self.assertEqual(response.status_code, 200)
        self.assertIn({"model_name": "Model-B"}, query.filters)
        self.assertIn({"ensemble_member": "r2i1p1f1"}, query.filters)
        self.assertNotIn({"geography_type": "governorate"}, query.filters)
        self.assertEqual(response.json()[0]["value"], 3)
        self.assertEqual(response.json()[0]["geography_type"], "protected_area")
