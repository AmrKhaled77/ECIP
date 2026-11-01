import argparse
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management.base import CommandError
from django.test import SimpleTestCase

from apps.climate_api.management.commands.seed_tourism_sector_tiffs import (
    Command,
    normalize_directory_parts,
    parse_year_and_scenario,
)


class TourismSectorSeederTests(SimpleTestCase):
    def test_defaults_match_installed_database_models(self):
        parser = argparse.ArgumentParser()
        Command().add_arguments(parser)

        options = parser.parse_args(["--root", "data"])

        self.assertEqual(options.model, "climate_api.RiskGeotiffLayer")
        self.assertEqual(options.category_model, "climate_api.SectorRiskCategory")

    def test_repeated_dataset_root_is_removed(self):
        self.assertEqual(
            normalize_directory_parts(
                ["Coastal_Flood_Hazard", "Coastal_Flood_Hazard", "SLR"]
            ),
            ["Coastal_Flood_Hazard", "SLR"],
        )

    def test_ssp_scenarios_are_normalized(self):
        examples = (
            ("Coastal_SSP1-2.6_2050", (2050, "SSP1-2.6")),
            ("Coastal_SSP2-4,5_2060", (2060, "SSP2-4.5")),
            ("Coastal_SSP5-8.5_2070", (2070, "SSP5-8.5")),
            ("Coastal_SSP126_2050", (2050, "SSP1-2.6")),
            ("Coastal_SSP245_2060", (2060, "SSP2-4.5")),
            ("Coastal_SSP585_2070", (2070, "SSP5-8.5")),
            ("HDTRHI_SSP26_2025_2049", (2049, "SSP1-2.6")),
            ("SPEI12_SSP45_2059", (2059, "SSP2-4.5")),
            ("Wmean_SSP85_2075_2099", (2099, "SSP5-8.5")),
        )

        for stem, expected in examples:
            with self.subTest(stem=stem):
                self.assertEqual(parse_year_and_scenario(stem), expected)

    def test_years_before_2024_are_historical(self):
        self.assertEqual(parse_year_and_scenario("Tourism_1995_2014"), (2014, "Historical"))
        self.assertEqual(parse_year_and_scenario("Tourism_SSP26_2023"), (2023, "Historical"))

    def test_unstated_scenario_is_blank(self):
        self.assertEqual(parse_year_and_scenario("Tourism_2050"), (2050, ""))
        self.assertEqual(parse_year_and_scenario("Tourism_Map"), (2024, ""))

    def test_resolves_existing_leaf_category_without_creating_categories(self):
        command = Command()
        tourism = SimpleNamespace(pk=501, level=1, parent_id=None, name_en="Tourism", code="tourism")
        top_category = SimpleNamespace(pk=502, level=2, parent_id=501, name_en="Coastal Flood Hazard")
        leaf_category = SimpleNamespace(pk=503, level=3, parent_id=502, name_en="SLR")
        model = SimpleNamespace(
            objects=SimpleNamespace(
                filter=lambda **_kwargs: SimpleNamespace(exists=lambda: False)
            )
        )

        with (
            patch.object(command, "ensure_tourism_root", return_value=tourism),
            patch.object(command, "find_category", side_effect=[top_category, leaf_category]),
        ):
            sector, subsector = command.resolve_hierarchy(
                model, ["Coastal Flood Hazard", "SLR"], {}
            )

        self.assertIs(sector, tourism)
        self.assertIs(subsector, leaf_category)

    def test_missing_tourism_root_is_not_created(self):
        command = Command()
        with patch.object(command, "find_category", return_value=None):
            with self.assertRaises(CommandError):
                command.ensure_tourism_root(object(), {})
