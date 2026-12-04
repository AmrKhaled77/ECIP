import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import rasterio
from django.test import SimpleTestCase
from django.urls import reverse
from rasterio.transform import from_origin
from rest_framework.test import APIRequestFactory

from apps.climate_api.api.risk import governorate_profile as views
from apps.climate_api.api.risk.catalog import risk_raster_preview_png
from apps.climate_api.models.climate import Governorate
from apps.climate_api.models.risk import RiskGeotiffLayer, RiskGovernorateSummary, RiskMarkazSummary


def polygon(west, east):
    return {
        "type": "Polygon",
        "coordinates": [[[west, 29], [east, 29], [east, 30], [west, 30], [west, 29]]],
    }


class GovernorateRiskProfileTests(SimpleTestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.url = reverse("governorate-risk-profile")

    def test_requires_governorate_and_valid_year(self):
        for params in ({"year": 2050}, {"governorate": "cairo"}, {"governorate": "cairo", "year": "2050.5"}):
            with self.subTest(params=params):
                self.assertEqual(views.governorate_risk_profile(self.factory.get(self.url, params)).status_code, 400)

    def test_available_years_require_local_coverage_and_are_unique(self):
        governorate = Governorate(code="cairo", name_en="Cairo")
        geography = {"features": [{"properties": {"name": "Cairo"}, "geometry": polygon(30, 32)}]}
        source = Mock()
        source.open.return_value = StringIO(json.dumps(geography))
        layers = [RiskGeotiffLayer(id=index, year=year) for index, year in enumerate((2025, 2030, 2030, 2050), start=1)]
        with (
            patch.object(views, "_find_geojson", return_value=source),
            patch.object(views.Governorate.objects, "exclude", return_value=[governorate]),
            patch.object(views.RiskGeotiffLayer.objects, "filter") as select_layers,
            patch.object(views.RiskGovernorateSummary.objects, "filter") as select_summaries,
            patch.object(views, "_read_governorate_statistics", side_effect=[{"pixel_count": 0}, {"pixel_count": 4}, None]) as read_stats,
        ):
            select_layers.return_value.order_by.return_value = layers
            select_summaries.return_value.order_by.return_value = []
            url = reverse("governorate-risk-years")
            response = views.governorate_risk_profile(self.factory.get(url, {"governorate": "cairo"}), available_years=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content), {"ok": True, "years": [2030]})
        self.assertEqual([call.args[0].id for call in read_stats.call_args_list], [1, 2, 4])
        select_layers.assert_called_once_with(is_active=True)

    def test_returns_every_layer_with_local_pixels_and_reads_missing_markaz_stats(self):
        governorate = Governorate(id=1, code="cairo", name_en="Cairo")
        geography = {"features": [{"properties": {"name": "Cairo"}, "geometry": polygon(30, 32)}]}
        source = Mock()
        source.open.return_value = StringIO(json.dumps(geography))
        markaz = SimpleNamespace(code="east", name_en="East", name_ar="", geom=SimpleNamespace(geojson=json.dumps(polygon(31, 32))))

        with TemporaryDirectory() as directory, self.settings(BASE_DIR=Path(directory)):
            uploads = Path(directory) / "uploads" / "uploads" / "risk_rasters" / "pre_loaded"
            uploads.mkdir(parents=True)
            layers = []
            for layer_id, pixels in enumerate(([2, 4, 90], [1, -999, 50], [-999, -999, 5]), start=1):
                filename = f"risk-{layer_id}.tif"
                with rasterio.open(
                    uploads / filename, "w", driver="GTiff", height=1, width=3, count=1,
                    dtype="int16", transform=from_origin(30, 30, 1, 1), crs="EPSG:4326", nodata=-999,
                ) as raster:
                    raster.write(np.array([pixels], dtype="int16"), 1)
                layers.append(RiskGeotiffLayer(
                    id=layer_id, is_active=True, year=2050, scenario="SSP2-4.5",
                    sector_code="transport", raster_file_path=f"uploads/risk_rasters/pre_loaded/{filename}",
                    crs="EPSG:4326", bounds_json=[], value_scale=2,
                    scaled_min=0, scaled_max=100, classification_json=[],
                ))

            cached = RiskMarkazSummary(
                layer_id=2, markaz_code="east", markaz_name_en="East", mean_value=None, pixel_count=0,
            )
            with (
                patch.object(views, "_find_geojson", return_value=source),
                patch.object(views.Governorate.objects, "exclude", return_value=[governorate]),
                patch.object(views.RiskGeotiffLayer.objects, "filter") as select_layers,
                patch.object(views.RiskGovernorateSummary.objects, "filter") as select_summaries,
                patch.object(views.RiskMarkazSummary.objects, "filter", return_value=[cached]),
                patch.object(views.Markaz.objects, "filter", return_value=[markaz]),
            ):
                select_layers.return_value.order_by.return_value = layers
                select_summaries.return_value.order_by.return_value = [
                    RiskGovernorateSummary(layer_id=1, pixel_count=0, metadata_json={}),
                ]
                response = views.governorate_risk_profile(self.factory.get(self.url, {
                    "governorate": "CAIRO", "year": 2050, "sector": "transport", "scenario": "ssp2-4.5",
                }))
            for layer in layers[:2]:
                with patch.object(RiskGeotiffLayer.objects, "get", return_value=layer):
                    preview = risk_raster_preview_png(self.factory.get("/"), layer.pk)
                self.assertEqual(preview.status_code, 200)
                self.assertEqual(preview["Content-Type"], "image/png")

        select_layers.assert_called_once_with(is_active=True, year=2050, sector_code="transport", scenario__iexact="ssp2-4.5")
        self.assertEqual(response.status_code, 200)
        profile = json.loads(response.content)
        self.assertEqual(profile["governorate"]["bounds"], [30, 29, 32, 30])
        self.assertEqual(profile["count"], 2)
        self.assertEqual(profile["unavailable_layer_count"], 0)
        first, second = profile["risks"]
        self.assertEqual([risk["layer"]["id"] for risk in profile["risks"]], [1, 2])
        self.assertEqual(first["summary"]["mean_value"], 6)
        self.assertEqual(second["summary"]["mean_value"], 2)
        self.assertEqual(first["markaz_summaries"][0]["mean_value"], 8)
        self.assertTrue(first["layer"]["raster_file_exists"])
        self.assertEqual(first["layer"]["leaflet_bounds"], [[29, 30], [30, 33]])
        self.assertIsNone(second["markaz_summaries"][0]["mean_value"])
        self.assertTrue(first["layer"]["preview_url"].endswith("/risk-rasters/layer/1/preview.png"))
        self.assertTrue(first["layer"]["geotiff_url"].endswith("/export/risk-layers/1/download/"))

    def test_preview_accepts_a_constant_value_raster(self):
        layer = RiskGeotiffLayer(id=1, value_scale=1, scaled_min=4, scaled_max=4, classification_json=[])
        with TemporaryDirectory() as directory:
            path = Path(directory) / "constant.tif"
            with rasterio.open(path, "w", driver="GTiff", height=1, width=1, count=1, dtype="int16", transform=from_origin(30, 30, 1, 1)) as raster:
                raster.write(np.array([[4]], dtype="int16"), 1)
            with (
                patch("apps.climate_api.api.risk.catalog.RiskGeotiffLayer.objects.get", return_value=layer),
                patch("apps.climate_api.api.risk.catalog.resolve_managed_raster_path", return_value=(path, "")),
            ):
                response = risk_raster_preview_png(self.factory.get("/"), layer.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
