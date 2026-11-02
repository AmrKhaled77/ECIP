# Generated for cached per-Markaz raster means.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("climate_api", "0007_merge_20261031_1811"),
    ]

    operations = [
        migrations.CreateModel(
            name="RiskMarkazSummary",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("layer_id", models.BigIntegerField()),
                ("markaz_code", models.CharField(max_length=100)),
                ("markaz_name_ar", models.CharField(max_length=150)),
                ("markaz_name_en", models.CharField(max_length=150)),
                ("governorate_code", models.CharField(max_length=100)),
                ("pixel_count", models.IntegerField()),
                ("mean_value", models.FloatField(blank=True, null=True)),
                ("risk_class", models.IntegerField(blank=True, null=True)),
                ("risk_label_ar", models.CharField(max_length=100)),
                ("risk_label_en", models.CharField(max_length=100)),
                ("risk_color", models.CharField(max_length=30)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "climate_api_riskmarkazsummary"},
        ),
        migrations.AddConstraint(
            model_name="riskmarkazsummary",
            constraint=models.UniqueConstraint(
                fields=("layer_id", "markaz_code"), name="uniq_risk_markaz_layer"
            ),
        ),
        migrations.AddIndex(
            model_name="riskmarkazsummary",
            index=models.Index(
                fields=["layer_id", "governorate_code"], name="risk_markaz_layer_gov_idx"
            ),
        ),
    ]
