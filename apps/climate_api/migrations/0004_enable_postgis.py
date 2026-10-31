from django.contrib.postgres.operations import CreateExtension
from django.db import migrations


class Migration(migrations.Migration):
    """Turns on PostGIS. Needs a DB user allowed to CREATE EXTENSION (otherwise ask your DBA to run
    `CREATE EXTENSION postgis;` once, then this migration is a no-op)."""
    dependencies = [('climate_api', '0003_climate_availability_catalog')]
    operations = [CreateExtension("postgis")]
