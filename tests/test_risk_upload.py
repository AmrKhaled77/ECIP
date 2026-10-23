from types import SimpleNamespace
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory

from apps.climate_api.utils.fs_helper import save_upload
from apps.climate_api.utils.risk.risk_validation import validate_upload_request


SECTOR = SimpleNamespace(
    pk=17,
    parent_id=None,
    name_ar="قطاع من قاعدة البيانات",
    name_en="Database sector",
)
SUBSECTOR = SimpleNamespace(
    pk=23,
    parent_id=17,
    name_ar="قطاع فرعي من قاعدة البيانات",
    name_en="Database subsector",
)
NESTED_SUBSECTOR = SimpleNamespace(
    pk=24,
    parent_id=23,
    name_ar="قطاع فرعي متداخل",
    name_en="Nested subsector",
)


def category_lookup(*, pk):
    return {17: SECTOR, 23: SUBSECTOR, 24: NESTED_SUBSECTOR}[pk]


def make_upload_request(**fields):
    return RequestFactory().post(
        "/api/v1/risk-rasters/upload/",
        {
            "tif_file": SimpleUploadedFile("drought_index.tif", b"raster data"),
            **fields,
        },
    )


def test_upload_uses_frontend_sector_ids_as_codes():
    request = make_upload_request(
        sector_id="17",
        subsector_id="23",
        year="2030",
    )

    with patch(
        "apps.climate_api.models.risk.SectorRiskCategory.objects.get",
        side_effect=category_lookup,
    ):
        form = validate_upload_request(request)

    assert form["sector"] == "17"
    assert form["subsector"] == "23"
    assert form["year"] == 2030
    assert form["sector_name_ar"] == SECTOR.name_ar
    assert form["sector_name_en"] == SECTOR.name_en
    assert form["subsector_name_ar"] == SUBSECTOR.name_ar
    assert form["subsector_name_en"] == SUBSECTOR.name_en


def test_upload_accepts_legacy_sector_fields():
    request = make_upload_request(
        sector="17",
        subsector="23",
        year="2030",
    )

    with patch(
        "apps.climate_api.models.risk.SectorRiskCategory.objects.get",
        side_effect=category_lookup,
    ):
        form = validate_upload_request(request)

    assert form["sector"] == "17"
    assert form["subsector"] == "23"


def test_upload_accepts_nested_subsector_under_selected_sector():
    request = make_upload_request(
        sector_id="17",
        subsector_id="24",
        year="2030",
    )

    with patch(
        "apps.climate_api.models.risk.SectorRiskCategory.objects.get",
        side_effect=category_lookup,
    ):
        form = validate_upload_request(request)

    assert form["sector"] == "17"
    assert form["subsector"] == "24"
    assert form["subsector_name_en"] == NESTED_SUBSECTOR.name_en


def test_saved_filename_contains_sector_id_year_and_tif_code(tmp_path):
    request = make_upload_request(
        sector_id="17",
        subsector_id="23",
        year="2030",
    )
    with patch(
        "apps.climate_api.models.risk.SectorRiskCategory.objects.get",
        side_effect=category_lookup,
    ):
        form = validate_upload_request(request)

    path, stored_name = save_upload(form, tmp_path)

    assert stored_name.startswith("17_2030_drought_index_")
    assert stored_name.endswith(".tif")
    assert path.is_file()
