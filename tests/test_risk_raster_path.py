from io import BytesIO
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase, override_settings

from apps.climate_api.api.risk.catalog import risk_raster_preview_png
from apps.climate_api.api.risk.governorate_summaries import _extract_valid_values
from apps.climate_api.models.risk import RiskGeotiffLayer
from apps.climate_api.utils.risk.risk_helpers import resolve_managed_raster_path


class ResolveManagedRasterPathTests(SimpleTestCase):
    def test_nodata_values_are_removed_before_summary_scaling(self):
        import numpy as np

        clipped = np.ma.array(
            [0.0, 1.0, -9999.0, 65535.0],
            mask=[False, False, False, False],
        )

        values = _extract_valid_values(
            clipped,
            scale=10.0,
            nodata_values=(-9999.0, 65535.0),
        )

        np.testing.assert_array_equal(values, np.array([0.0, 10.0]))

    def setUp(self):
        temp_dir = TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.project_root = Path(temp_dir.name)
        self.raster = self.project_root / "uploads" / "risk_rasters" / "layer.tif"
        self.raster.parent.mkdir(parents=True)
        self.raster.touch()
        self.settings_override = override_settings(BASE_DIR=self.project_root)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

    def test_resolves_relative_upload_path(self):
        resolved, error = resolve_managed_raster_path("uploads/risk_rasters/layer.tif")

        self.assertEqual(resolved, self.raster)
        self.assertEqual(error, "")

    def test_resolves_absolute_path_with_windows_separators(self):
        raw_path = str(self.raster).replace("/", "\\")

        resolved, error = resolve_managed_raster_path(raw_path)

        self.assertEqual(resolved, self.raster)
        self.assertEqual(error, "")

    def test_resolves_absolute_path_with_posix_separators(self):
        relative_to_uploads = self.raster.as_posix().split("/uploads/", 1)[1]
        raw_path = f"/legacy/backend/uploads/{relative_to_uploads}"

        resolved, error = resolve_managed_raster_path(raw_path)

        self.assertEqual(resolved, self.raster)
        self.assertEqual(error, "")

    def test_rejects_paths_without_uploads_directory(self):
        resolved, error = resolve_managed_raster_path("other/layer.tif")

        self.assertIsNone(resolved)
        self.assertEqual(error, "outside_allowed_roots")

    def test_rejects_missing_raster(self):
        resolved, error = resolve_managed_raster_path("uploads/missing.tif")

        self.assertIsNone(resolved)
        self.assertEqual(error, "missing")

    def test_preview_endpoint_renders_png_for_absolute_posix_path(self):
        import numpy as np
        import rasterio
        from PIL import Image
        from rasterio.transform import from_origin

        with rasterio.open(
            self.raster,
            "w",
            driver="GTiff",
            width=2,
            height=2,
            count=1,
            dtype="float32",
            crs="EPSG:4326",
            transform=from_origin(30, 32, 1, 1),
            nodata=-9999,
        ) as dataset:
            dataset.write(np.array([[0, 1], [2, 3]], dtype="float32"), 1)

        relative_to_uploads = self.raster.as_posix().split("/uploads/", 1)[1]
        layer = SimpleNamespace(
            id=123,
            raster_file_path=f"/legacy/backend/uploads/{relative_to_uploads}",
            value_scale=1.0,
            scaled_min=0.0,
            scaled_max=3.0,
            classification_json=[],
        )
        request = RequestFactory().get("/api/v1/risk-rasters/layer/123/preview.png")

        with patch.object(RiskGeotiffLayer.objects, "get", return_value=layer):
            response = risk_raster_preview_png(request, layer.id)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        with Image.open(BytesIO(response.content)) as preview:
            self.assertEqual(preview.size, (2, 2))
