from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('climate_api', '0001_initial'),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                'ALTER TABLE climate_api_riskgeotifflayer ALTER COLUMN hazard_code DROP NOT NULL;',
                'ALTER TABLE climate_api_riskgeotifflayer ALTER COLUMN hazard_name_ar DROP NOT NULL;',
                'ALTER TABLE climate_api_riskgeotifflayer ALTER COLUMN hazard_name_en DROP NOT NULL;',
            ],
            reverse_sql=[
                'ALTER TABLE climate_api_riskgeotifflayer ALTER COLUMN hazard_code SET NOT NULL;',
                'ALTER TABLE climate_api_riskgeotifflayer ALTER COLUMN hazard_name_ar SET NOT NULL;',
                'ALTER TABLE climate_api_riskgeotifflayer ALTER COLUMN hazard_name_en SET NOT NULL;',
            ],
        ),
    ]
