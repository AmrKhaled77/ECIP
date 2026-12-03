from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import rasterio
from django.test import SimpleTestCase
from rasterio.transform import from_origin

from apps.climate_api.api.risk.comparison import _paired_raster_statistics


class PairedRiskRasterStatisticsTests(SimpleTestCase):
    def _write(self, path: Path, values, transform):
        array = np.asarray(values, dtype="float32")
        with rasterio.open(path, "w", driver="GTiff", height=array.shape[0], width=array.shape[1],
                           count=1, dtype="float32", crs="EPSG:4326", transform=transform,
                           nodata=-9999) as dst:
            dst.write(array, 1)

    def _layer(self, layer_id, path, scale=1.0):
        return SimpleNamespace(pk=layer_id, raster_file_path=f"uploads/{path.name}",
                               updated_at=None, value_scale=scale, nodata_value=-9999,
                               classification_json=[], scaled_min=0, scaled_max=10,
                               raw_min=0, raw_max=10)

    @patch("apps.climate_api.api.risk.comparison.cache.set")
    @patch("apps.climate_api.api.risk.comparison.cache.get", return_value=None)
    @patch("apps.climate_api.api.risk.comparison.resolve_managed_raster_path")
    def test_uses_common_overlap_and_ignores_nodata(self, resolve_path, _cache_get, _cache_set):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            left_path, right_path = root / "left.tif", root / "right.tif"
            self._write(left_path, [[1, 2], [3, -9999]], from_origin(0, 2, 1, 1))
            # This grid covers only the left half at two-degree resolution.
            self._write(right_path, [[10]], from_origin(0, 2, 2, 2))
            resolve_path.side_effect = lambda stored: (left_path if "left" in stored else right_path, "")
            result = _paired_raster_statistics(self._layer(1, left_path), self._layer(2, right_path, 0.1))

        self.assertEqual(result["common_grid"]["crs"], "EPSG:4326")
        self.assertEqual(result["statistics"][0]["valid_pixel_count"], 1)
        self.assertAlmostEqual(result["statistics"][0]["mean"], 1.0)
        self.assertAlmostEqual(result["statistics"][1]["mean"], 1.0)

    @patch("apps.climate_api.api.risk.comparison.cache.set")
    @patch("apps.climate_api.api.risk.comparison.cache.get", return_value=None)
    @patch("apps.climate_api.api.risk.comparison.resolve_managed_raster_path")
    def test_rejects_non_overlapping_rasters(self, resolve_path, _cache_get, _cache_set):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            left_path, right_path = root / "left.tif", root / "right.tif"
            self._write(left_path, [[1]], from_origin(0, 1, 1, 1))
            self._write(right_path, [[2]], from_origin(5, 1, 1, 1))
            resolve_path.side_effect = lambda stored: (left_path if "left" in stored else right_path, "")
            with self.assertRaisesMessage(ValueError, "do not overlap geographically"):
                _paired_raster_statistics(self._layer(1, left_path), self._layer(2, right_path))
