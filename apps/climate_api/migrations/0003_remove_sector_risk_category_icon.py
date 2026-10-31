from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("climate_api", "0002_make_risk_hazard_fields_nullable"),
    ]

    operations = [
        migrations.RunSQL(
            sql=(
                "ALTER TABLE climate_api_sectorriskcategory "
                "DROP COLUMN IF EXISTS icon"
            ),
            reverse_sql=(
                "ALTER TABLE climate_api_sectorriskcategory "
                "ADD COLUMN icon VARCHAR(40) NOT NULL DEFAULT ''"
            ),
        ),
    ]
