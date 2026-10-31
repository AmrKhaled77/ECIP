import json
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from apps.climate_api.api.risk.catalog import risk_available_scenarios
from apps.climate_api.utils.risk.risk_validation import parse_layer_filters


class RiskAvailableScenariosTests(SimpleTestCase):
    def setUp(self):
        self.request_factory = APIRequestFactory()

    @patch("apps.climate_api.api.risk.catalog.RiskGeotiffLayer.objects.filter")
    def test_returns_distinct_scenarios_for_requested_filters(self, filter_layers):
        filter_layers.return_value.values_list.return_value.distinct.return_value.order_by.return_value = [
            "",
            "100-year",
            "50-year",
        ]
        request = self.request_factory.get(
            "/api/v1/risk-rasters/scenarios/",
            {"year": "2023", "sector": "58", "subsector": "60"},
        )

        response = risk_available_scenarios(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            json.loads(response.content),
            {"ok": True, "year": 2023, "scenarios": ["", "100-year", "50-year"]},
        )
        filter_layers.assert_called_once_with(
            is_active=True,
            year=2023,
            sector_code="58",
            subsector_code="60",
        )

    def test_missing_filters_return_bad_request(self):
        request = self.request_factory.get("/api/v1/risk-rasters/scenarios/")

        response = risk_available_scenarios(request)

        self.assertEqual(response.status_code, 400)
        error_body = json.loads(response.content)
        self.assertEqual(error_body["ok"], False)
        self.assertIn("year is required", error_body["error"])

    def test_invalid_year_returns_bad_request(self):
        request = self.request_factory.get(
            "/api/v1/risk-rasters/scenarios/",
            {"year": "2101", "sector": "58", "subsector": "60"},
        )

        response = risk_available_scenarios(request)

        self.assertEqual(response.status_code, 400)
        error_body = json.loads(response.content)
        self.assertIn(
            "year must be an integer between 1901 and 2100",
            error_body["error"],
        )

    def test_scenario_filter_is_case_insensitive(self):
        request = Request(self.request_factory.get(
            "/api/v1/risk-rasters/layers/",
            {"scenario": "historical"},
        ))

        self.assertEqual(
            parse_layer_filters(request),
            {"scenario__iexact": "historical"},
        )
