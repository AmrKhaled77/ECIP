from pathlib import Path

from django.test import SimpleTestCase

from apps.climate_api.management.commands.seed_desert_hazards import (
    SECTOR,
    SUBSECTORS,
    identify_subsector,
    period_metadata,
    period_from_filename,
)


class DesertHazardSeederTests(SimpleTestCase):
    def test_taxonomy_codes_match_existing_database_ids(self):
        self.assertEqual(SECTOR["code"], "61")
        self.assertEqual(SUBSECTORS["drought"]["code"], "62")
        self.assertEqual(SUBSECTORS["desertification"]["code"], "63")

    def test_recognizes_correctly_spelled_desertification_folder(self):
        path = Path("desertification/DR.KHALED/LD2001_05.tif")

        self.assertEqual(identify_subsector(path), "desertification")

    def test_recognizes_legacy_misspelled_desertification_folder(self):
        path = Path("desirtification/DR.KHALED/LD2001_05.tif")

        self.assertEqual(identify_subsector(path), "desertification")

    def test_recognizes_drought_raster_under_nested_drought_folder(self):
        path = Path("DROUGHT/DROUGHT/DROUGHT_HAZ.tif")

        self.assertEqual(identify_subsector(path), "drought")

    def test_does_not_classify_unrelated_tiff(self):
        self.assertIsNone(identify_subsector(Path("other/map.tif")))

    def test_two_digit_end_year_is_expanded_while_start_year_is_preserved(self):
        self.assertEqual(period_from_filename("LD2001_05.tif"), (2001, 2005))

    def test_full_end_year_is_preserved(self):
        self.assertEqual(
            period_from_filename("LD2020_2024.tif"),
            (2020, 2024),
        )

    def test_desertification_raster_year_uses_period_start(self):
        self.assertEqual(
            period_metadata("LD2010_14.tif"),
            {"year": 2010, "period": "2010-2014"},
        )
