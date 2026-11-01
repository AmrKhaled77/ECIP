from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APIClient


class FakeValues:
    def __init__(self, rows):
        self.rows = rows

    def annotate(self, **_kwargs):
        return self

    def order_by(self, *_args):
        return self

    def __iter__(self):
        return iter(self.rows)

    def iterator(self, **_kwargs):
        return iter(self.rows)


class FakeQueryset:
    def __init__(self, values_by_fields):
        self.values_by_fields = values_by_fields
        self.filter_calls = []

    def filter(self, **kwargs):
        self.filter_calls.append(kwargs)
        return self

    def values(self, *fields):
        return FakeValues(self.values_by_fields.get(tuple(fields), []))


class FakeMarkazManager:
    def __init__(self, markaz):
        self.markaz = markaz

    def select_related(self, *_args):
        return self

    def in_bulk(self, ids):
        return {key: value for key, value in {self.markaz.pk: self.markaz}.items() if key in ids}


class MarkazClimatePeriodMapTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.variable = SimpleNamespace(code="tmp", unit="°C")
        self.markaz = SimpleNamespace(
            pk=7, code="cairo-maadi", name_ar="المعادي", name_en="Maadi",
            governorate=SimpleNamespace(code="cairo"), centroid=SimpleNamespace(x=31.25, y=29.97),
        )

    def test_historical_period_averages_months_and_filters_governorate(self):
        query = FakeQueryset({
            ("source", "data_mode"): [{"source": "ERA5", "data_mode": "", "n": 2}],
            ("markaz_id",): [{
                "markaz_id": 7, "value": 20.0, "coverage": 0.9,
                "month_count": 2, "cells": 4,
            }],
        })
        params = {"dataset": "historical", "variable": "tmp", "year_from": 1991, "year_to": 2020, "governorate": "cairo"}
        with patch("apps.climate_api.api.markaz.views._variable", return_value=self.variable), \
             patch("apps.climate_api.api.markaz.views.MarkazClimateObservation.objects", query), \
             patch("apps.climate_api.api.markaz.views.Markaz.objects", FakeMarkazManager(self.markaz)):
            response = self.client.get("/api/v1/markaz-climate-period-map/", params)

        self.assertEqual(response.status_code, 200)
        row = response.json()[0]
        self.assertEqual(row["value"], 20.0)
        self.assertEqual(row["month_count"], 2)
        self.assertEqual(row["coverage"], 0.9)
        self.assertEqual(row["governorate"], "cairo")
        self.assertIn({"markaz__governorate__code__in": ["cairo"]}, query.filter_calls)

    def test_future_period_averages_models_within_month_before_averaging_months(self):
        query = FakeQueryset({
            ("markaz_id", "year", "month", "model_name"): [
                {"markaz_id": 7, "year": 2040, "month": 1, "model_name": "model-a", "value": 1.0, "coverage": 0.8, "cells": 3},
                {"markaz_id": 7, "year": 2040, "month": 1, "model_name": "model-b", "value": 3.0, "coverage": 0.8, "cells": 3},
                {"markaz_id": 7, "year": 2040, "month": 2, "model_name": "model-a", "value": 6.0, "coverage": 0.9, "cells": 4},
                {"markaz_id": 7, "year": 2040, "month": 2, "model_name": "model-b", "value": 10.0, "coverage": 0.9, "cells": 4},
            ],
        })
        params = {"dataset": "future", "variable": "tmp", "year_from": 2040, "year_to": 2040, "governorate": "cairo", "scenario": "SSP2-4.5"}
        with patch("apps.climate_api.api.markaz.views._variable", return_value=self.variable), \
             patch("apps.climate_api.api.markaz.views.MarkazFutureClimateObservation.objects", query), \
             patch("apps.climate_api.api.markaz.views.Markaz.objects", FakeMarkazManager(self.markaz)):
            response = self.client.get("/api/v1/markaz-climate-period-map/", params)

        self.assertEqual(response.status_code, 200)
        row = response.json()[0]
        self.assertEqual(row["value"], 5.0)
        self.assertEqual(row["month_count"], 2)
        self.assertEqual(row["model_count"], 2)
        self.assertEqual(row["scenario"], "SSP2-4.5")
        self.assertIn({"scenario": "SSP2-4.5", "variable": self.variable, "year__gte": 2040, "year__lte": 2040}, query.filter_calls)

    def test_empty_period_returns_an_empty_list(self):
        query = FakeQueryset({("source", "data_mode"): [], ("markaz_id",): []})
        with patch("apps.climate_api.api.markaz.views._variable", return_value=self.variable), \
             patch("apps.climate_api.api.markaz.views.MarkazClimateObservation.objects", query):
            response = self.client.get("/api/v1/markaz-climate-period-map/", {
                "dataset": "historical", "variable": "tmp", "year_from": 1990, "year_to": 1991,
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_invalid_range_and_missing_future_scenario_are_rejected(self):
        with patch("apps.climate_api.api.markaz.views._variable", return_value=self.variable):
            reversed_range = self.client.get("/api/v1/markaz-climate-period-map/", {
                "dataset": "historical", "variable": "tmp", "year_from": 2020, "year_to": 1991,
            })
            missing_scenario = self.client.get("/api/v1/markaz-climate-period-map/", {
                "dataset": "future", "variable": "tmp", "year_from": 2040, "year_to": 2050,
            })
        self.assertEqual(reversed_range.status_code, 400)
        self.assertEqual(missing_scenario.status_code, 400)
