"""Models must keep pointing at the legacy ecip_db tables."""

from django.apps import apps

EXPECTED_TABLES = {
    "Governorate": "climate_api_governorate",
    "ClimateVariable": "climate_api_climatevariable",
    "ClimateObservation": "climate_api_climateobservation",
    "FutureClimateObservation": "climate_api_futureclimateobservation",
    "ProtectedArea": "climate_api_protectedarea",
    "ProtectedAreaClimateObservation": "climate_api_protectedareaclimateobservation",
    "ProtectedAreaLocalPhoto": "climate_api_protectedarealocalphoto",
    "RiskGeotiffLayer": "climate_api_riskgeotifflayer",
    "RiskGovernorateSummary": "climate_api_riskgovernoratesummary",
    "SectorRiskCategory": "climate_api_sectorriskcategory",
    "SectorRiskRaster": "climate_api_sectorriskraster",
    "LossDamageEvent": "climate_api_lossdamageevent",
    "ClimateUploadedFile": "climate_api_climateuploadedfile",
}


def test_db_table_names_match_legacy_database():
    for model_name, table in EXPECTED_TABLES.items():
        assert apps.get_model("climate_api", model_name)._meta.db_table == table
