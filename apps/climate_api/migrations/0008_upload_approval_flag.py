from django.db import migrations, models


def mark_existing_imports_active(apps, schema_editor):
    UploadHistory = apps.get_model("climate_api", "UploadHistory")
    UploadHistory.objects.using(schema_editor.connection.alias).filter(
        is_imported=True,
    ).update(is_active=True)


class Migration(migrations.Migration):
    dependencies = [
        ("climate_api", "0007_merge_20261031_1811"),
        ("climate_api", "0007_merge_20261031_1821"),
        ("climate_api", "0007_merge_20261031_1852"),
    ]

    operations = [
        migrations.AddField(
            model_name="uploadhistory",
            name="is_active",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(mark_existing_imports_active, migrations.RunPython.noop),
    ]
