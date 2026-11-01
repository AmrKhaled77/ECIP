import numpy as np
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase

from rasterio.io import MemoryFile
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.windows import Window
from rasterio.warp import calculate_default_transform, reproject

from apps.climate_api.management.commands.seed_coastal_hazards import (
    classify_tif,
    read_band_statistics,
    reproject_raster,
)


class CoastalHazardsSeederTests(SimpleTestCase):
    def test_red_sea_scenario_and_year_are_read_from_directory_and_filename(self):
        layer = classify_tif(
            Path("Dr Samir Red Sea/Deliverable/SSP5_8_5/2050H.tif")
        )

        self.assertEqual(layer["subsector"], "red_sea")
        self.assertEqual(layer["year"], 2050)
        self.assertEqual(layer["scenario"], "SSP5-8.5")
        self.assertEqual(layer["hazard_code"], "red_sea_flooding")

    def test_red_sea_a_b_maps_have_distinct_hazard_codes(self):
        first = classify_tif(Path("SSP5_4_5/2100AH.tif"))
        second = classify_tif(Path("SSP5_4_5/2100BH.tif"))

        self.assertEqual(first["year"], 2100)
        self.assertEqual(second["year"], 2100)
        self.assertNotEqual(first["hazard_code"], second["hazard_code"])
        self.assertEqual(first["scenario"], "SSP5-4.5")

    def test_nap_damage_maps_use_damage_subsector_and_return_period_scenario(self):
        layer = classify_tif(
            Path("Samir Coastal Data/NAP/Agriculture/F_2023_100_damagemap.tif")
        )

        self.assertEqual(layer["subsector"], "agriculture_damage")
        self.assertEqual(layer["hazard_code"], "nap_agriculture_damage_rp_100")
        self.assertEqual(layer["year"], 2023)
        self.assertEqual(layer["scenario"], "100-year")
        self.assertEqual(layer["return_period"], 100)

    def test_nap_damage_groups_have_distinct_subsectors(self):
        cases = {
            "Agriculture": "agriculture_damage",
            "Flood": "flood_damage",
            "Urban": "urban_damage",
        }

        for folder, expected_subsector in cases.items():
            with self.subTest(folder=folder):
                layer = classify_tif(
                    Path(f"Samir Coastal Data/NAP/{folder}/F_2050_50_damagemap.tif")
                )
                self.assertEqual(layer["subsector"], expected_subsector)
                self.assertEqual(layer["scenario"], "50-year")

    def test_nap_risk_maps_use_damage_subsector_and_empty_scenario(self):
        layer = classify_tif(Path("Samir Coastal Data/NAP/Urban/R_2023.tif"))

        self.assertEqual(layer["subsector"], "urban_damage")
        self.assertEqual(layer["scenario"], "")
        self.assertIsNone(layer["return_period"])

    def test_nap_2100_variants_are_separate(self):
        first = classify_tif(Path("Samir Coastal Data/NAP/Urban/F_2100A_10_damagemap.tif"))
        second = classify_tif(Path("Samir Coastal Data/NAP/Urban/F_2100B_10_damagemap.tif"))

        self.assertEqual(first["scenario"], "10-year")
        self.assertEqual(second["scenario"], "10-year")
        self.assertNotEqual(first["hazard_code"], second["hazard_code"])

    def test_masks_and_dtm_are_not_seeded_as_hazard_layers(self):
        mask = classify_tif(Path("SSP5_8_5/mask/2050Mask.tif"))
        terrain = classify_tif(Path("DTM/DTM_03.tif"))

        self.assertIsNone(mask)
        self.assertIsNone(terrain)

    def test_unrecognized_tiff_is_ignored(self):
        self.assertIsNone(classify_tif(Path("Structures/MedFloodStruc04.tif")))

    def test_statistics_are_calculated_across_small_windows(self):
        source_data = np.array(
            [[1, 2, -999], [4, 5, 6]],
            dtype="float32",
        )
        with MemoryFile() as memory_file:
            with memory_file.open(
                driver="GTiff",
                width=3,
                height=2,
                count=1,
                dtype="float32",
                nodata=-999,
                transform=from_origin(0, 2, 1, 1),
            ) as dataset:
                dataset.write(source_data, 1)
                stats = read_band_statistics(
                    dataset,
                    np,
                    Window,
                    window_size=2,
                )

        valid = np.array([1, 2, 4, 5, 6], dtype="float64")
        self.assertEqual(stats["valid_pixel_count"], 5)
        self.assertEqual(stats["min"], float(valid.min()))
        self.assertEqual(stats["max"], float(valid.max()))
        self.assertAlmostEqual(stats["mean"], float(valid.mean()))
        self.assertAlmostEqual(stats["std"], float(valid.std()))

    def test_projected_raster_is_stored_in_wgs84_with_values_preserved(self):
        source_data = np.array([[1, 2], [3, 0]], dtype="uint8")
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.tif"
            destination = Path(directory) / "wgs84.tif"
            with rasterio.open(
                source,
                "w",
                driver="GTiff",
                width=2,
                height=2,
                count=1,
                dtype="uint8",
                crs="EPSG:32636",
                transform=from_origin(500000, 3500000, 1000, 1000),
                nodata=0,
            ) as dataset:
                dataset.write(source_data, 1)

            reproject_raster(
                source,
                destination,
                rasterio,
                calculate_default_transform,
                reproject,
                Resampling,
            )

            with rasterio.open(destination) as dataset:
                self.assertEqual(dataset.crs.to_epsg(), 4326)
                self.assertGreater(dataset.width, 0)
                self.assertGreater(dataset.height, 0)
                self.assertEqual(dataset.nodata, 0)
                self.assertTrue(set(np.unique(dataset.read(1))).issubset({0, 1, 2, 3}))
                self.assertAlmostEqual(dataset.bounds.left, 33.0, delta=0.1)
