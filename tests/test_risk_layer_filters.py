from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase

from apps.climate_api.models.risk import SectorRiskCategory
from apps.climate_api.utils.risk.risk_validation import parse_layer_filters


class ParseLayerFiltersTests(SimpleTestCase):
    def setUp(self):
        self.request_factory = RequestFactory()

    @patch.object(SectorRiskCategory.objects, "get")
    def test_sector_ids_match_id_and_legacy_code_values(self, get_category):
        get_category.return_value = SimpleNamespace(pk=7, code="agriculture")
        request = self.request_factory.get(
            "/api/v1/risk/layers", {"sector_id": "7"}
        )

        filters = parse_layer_filters(request)

        self.assertEqual(filters, {"sector_code__in": ["7", "agriculture"]})
        get_category.assert_called_once_with(pk=7)

    @patch.object(SectorRiskCategory.objects, "get")
    def test_subsector_id_and_other_filters_are_combined(self, get_category):
        get_category.return_value = SimpleNamespace(pk=12, code="crops")
        request = self.request_factory.get(
            "/api/v1/risk/layers",
            {"sector_id": "7", "subsector_id": "12", "year": "2020"},
        )
        get_category.side_effect = [
            SimpleNamespace(pk=7, code="agriculture"),
            SimpleNamespace(pk=12, code="crops"),
        ]

        filters = parse_layer_filters(request)

        self.assertEqual(
            filters,
            {
                "sector_code__in": ["7", "agriculture"],
                "subsector_code__in": ["12", "crops"],
                "year": 2020,
            },
        )

    def test_invalid_sector_id_is_rejected(self):
        request = self.request_factory.get(
            "/api/v1/risk/layers", {"sector_id": "not-a-number"}
        )

        with self.assertRaisesMessage(ValueError, "sector_id must be an integer"):
            parse_layer_filters(request)
