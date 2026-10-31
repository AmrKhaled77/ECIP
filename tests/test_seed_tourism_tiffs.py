from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from apps.climate_api.management.commands.seed_tourism_tiffs import (
    Command,
    parse_year_and_scenario,
)
from apps.climate_api.models.risk import SectorRiskCategory


class TourismCategorySeedingTests(SimpleTestCase):
    def test_files_without_a_year_are_assigned_to_2024(self):
        self.assertEqual(parse_year_and_scenario("SLA_Change"), (2024, "sla_change"))

    def test_year_in_filename_is_preserved(self):
        self.assertEqual(
            parse_year_and_scenario("SLR_Current_2015_2025"),
            (2025, "2015_2025"),
        )

    def test_category_model_does_not_define_icon_field(self):
        self.assertNotIn(
            "icon",
            {field.name for field in SectorRiskCategory._meta.get_fields()},
        )

    def test_new_categories_do_not_include_icon_field(self):
        model = Mock()
        model._meta.get_fields.return_value = [
            SimpleNamespace(name=name)
            for name in (
                "code", "name_en", "name_ar", "level", "sort_order",
                "is_active", "parent", "name_fr",
            )
        ]
        model.objects.filter.return_value.exists.return_value = False
        model.objects.order_by.return_value.values_list.return_value.first.return_value = 0
        command = Command()
        parent = SimpleNamespace(pk=58, level=1)

        with patch.object(command, "find_category", return_value=None):
            command.create_category(model, "SLR", parent=parent, level=2)

        self.assertNotIn("icon", model.objects.create.call_args.kwargs)
