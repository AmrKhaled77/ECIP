from pathlib import Path

from django.test import SimpleTestCase

from apps.climate_api.management.commands.seed_bio_geotiffs import (
    identify_scenario,
    identify_layer,
    identify_period,
    select_unique_scenario_rows,
)


class SeedBioGeoTiffsDetectionTests(SimpleTestCase):
    def test_current_period_uses_2024(self):
        path = Path("Gazella dorcas/Current/Egypt/Raster/Propability_classes.tif")

        self.assertEqual(identify_period(path), (2024, "2024"))

    def test_misspelled_probability_classes_layer_is_detected(self):
        path = Path(
            "Gazella dorcas/Gazella dorcas/Current/Egypt/Raster/"
            "Propability/Propability_classes.tif"
        )

        self.assertEqual(identify_layer(path), "probability_classes")

    def test_misspelled_probability_layer_is_detected(self):
        path = Path(
            "Uromastyx aegyptia/Uromastyx aegyptia/Current/Governrate/"
            "13 Fayoum/Probabity_current.tif"
        )

        self.assertEqual(identify_layer(path), "probability")

    def test_scenario_comes_from_probability_classes_filename(self):
        self.assertEqual(
            identify_scenario(Path("Current/Egypt/Probability_classes.tif")),
            "probability_classes",
        )

    def test_scenario_recognizes_misspelled_probability_classes(self):
        self.assertEqual(
            identify_scenario(Path("Current/Egypt/Probability_classess.tif")),
            "probability_classes",
        )

    def test_scenario_recognizes_abbreviated_probability_classes(self):
        self.assertEqual(
            identify_scenario(
                Path("Egypt/Raster/Probability/2050_Prob_clas.tif")
            ),
            "probability_classes",
        )

    def test_scenario_comes_from_probability_filename(self):
        self.assertEqual(
            identify_scenario(Path("Current/Egypt/Probability.tif")),
            "probability",
        )

    def test_scenario_comes_from_suitability_filename(self):
        self.assertEqual(
            identify_scenario(Path("Current/Egypt/Suitability.tif")),
            "suitability",
        )

    def test_suitability_folder_identifies_short_filename(self):
        self.assertEqual(
            identify_scenario(Path("Current/Egypt/Suitability/Cu_More_50.tif")),
            "suitability",
        )

    def test_optimal_range_filename_has_its_own_scenario(self):
        self.assertEqual(
            identify_scenario(Path("Current/Egypt/Optimal_range.tif")),
            "optimal_range",
        )

    def test_probability_folder_identifies_probability_scenario(self):
        self.assertEqual(
            identify_scenario(Path("Probability/Egypt/Current.tif")),
            "probability",
        )

    def test_unknown_filename_and_folder_have_no_scenario(self):
        self.assertIsNone(identify_scenario(Path("Egypt/Unclassified.tif")))

    def test_one_row_per_each_of_four_scenarios_is_selected(self):
        def row(filename, scenario, layer_type):
            return {
                "sector_code": "47",
                "subsector_code": "48",
                "hazard_code": "risk",
                "year": 2050,
                "scenario": scenario,
                "source_file_name": filename,
                "metadata_json": {"layer_type": layer_type},
            }

        selected, skipped = select_unique_scenario_rows([
            row("Probability_classes_2050.tif", "probability_classes", "probability_classes"),
            row("Probability_2050.tif", "probability", "probability"),
            row("Probability_classes_copy_2050.tif", "probability_classes", "probability_classes"),
            row("Optimal_Range_2050.tif", "optimal_range", "optimal_range"),
            row("Suitability_2050.tif", "suitability", "suitability"),
        ])

        self.assertEqual(
            {item["source_file_name"] for item in selected},
            {
                "Probability_classes_2050.tif",
                "Probability_2050.tif",
                "Optimal_Range_2050.tif",
                "Suitability_2050.tif",
            },
        )
        self.assertEqual(len(skipped), 1)
