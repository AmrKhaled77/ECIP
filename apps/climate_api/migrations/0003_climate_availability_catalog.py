from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('climate_api', '0002_make_risk_hazard_fields_nullable')]

    operations = [
        migrations.CreateModel(
            name='FutureClimateAvailability',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('variable_id', models.IntegerField()),
                ('geography_type', models.CharField(max_length=30)),
                ('scenario_family', models.CharField(max_length=20)),
                ('scenario', models.CharField(max_length=40)),
                ('model_name', models.CharField(max_length=120)),
                ('ensemble_member', models.CharField(max_length=80)),
                ('temporal_resolution', models.CharField(max_length=20)),
                ('year', models.SmallIntegerField()),
                ('month', models.SmallIntegerField()),
                ('geography_count', models.PositiveIntegerField()),
                ('row_count', models.BigIntegerField()),
                ('days_mask', models.BigIntegerField(blank=True, null=True)),
                ('refreshed_at', models.DateTimeField(auto_now=True)),
            ],
            options={'db_table': 'climate_api_future_availability_catalog'},
        ),
        migrations.AddConstraint('futureclimateavailability', models.UniqueConstraint(
            fields=('variable_id','geography_type','scenario_family','scenario','model_name',
                    'ensemble_member','temporal_resolution','year','month'), name='future_avail_natural_key')),
        migrations.AddConstraint('futureclimateavailability', models.CheckConstraint(
            condition=models.Q(month__gte=1, month__lte=12), name='future_avail_month_valid')),
        migrations.AddConstraint('futureclimateavailability', models.CheckConstraint(
            condition=models.Q(year__gte=1, year__lte=9999), name='future_avail_year_valid')),
        migrations.AddConstraint('futureclimateavailability', models.CheckConstraint(
            condition=models.Q(row_count__gte=0), name='future_avail_rows_nonnegative')),
        migrations.AddConstraint('futureclimateavailability', models.CheckConstraint(
            condition=models.Q(geography_count__gte=0), name='future_avail_geos_nonnegative')),
        migrations.AddConstraint('futureclimateavailability', models.CheckConstraint(
            condition=(models.Q(temporal_resolution='monthly', days_mask__isnull=True) |
                       (models.Q(temporal_resolution__in=('daily','hourly')) & models.Q(days_mask__isnull=False))),
            name='future_avail_mask_matches_resolution')),
        migrations.AddIndex('futureclimateavailability', models.Index(
            fields=['variable_id','scenario','temporal_resolution','year'], name='future_avail_lookup_idx')),
        migrations.AddIndex('futureclimateavailability', models.Index(
            fields=['scenario_family','model_name','temporal_resolution'], name='future_avail_series_idx')),
        migrations.CreateModel(
            name='HistoricalClimateAvailability',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('dataset', models.CharField(max_length=20)),
                ('variable_id', models.IntegerField()),
                ('source', models.CharField(max_length=120)),
                ('data_mode', models.CharField(default='', max_length=50)),
                ('year', models.SmallIntegerField()),
                ('month', models.SmallIntegerField()),
                ('geography_count', models.PositiveIntegerField()),
                ('row_count', models.BigIntegerField()),
                ('refreshed_at', models.DateTimeField(auto_now=True)),
            ],
            options={'db_table': 'climate_api_historical_availability_catalog'},
        ),
        migrations.AddConstraint('historicalclimateavailability', models.UniqueConstraint(
            fields=('dataset','variable_id','source','data_mode','year','month'), name='historical_avail_natural_key')),
        migrations.AddConstraint('historicalclimateavailability', models.CheckConstraint(
            condition=models.Q(dataset__in=('governorate','protected_area')), name='historical_avail_dataset_valid')),
        migrations.AddConstraint('historicalclimateavailability', models.CheckConstraint(
            condition=models.Q(month__gte=1, month__lte=12), name='historical_avail_month_valid')),
        migrations.AddConstraint('historicalclimateavailability', models.CheckConstraint(
            condition=models.Q(year__gte=1, year__lte=9999), name='historical_avail_year_valid')),
        migrations.AddConstraint('historicalclimateavailability', models.CheckConstraint(
            condition=models.Q(row_count__gte=0), name='historical_avail_rows_nonnegative')),
        migrations.AddConstraint('historicalclimateavailability', models.CheckConstraint(
            condition=models.Q(geography_count__gte=0), name='historical_avail_geos_nonnegative')),
        migrations.AddIndex('historicalclimateavailability', models.Index(
            fields=['dataset','variable_id','year','month'], name='hist_avail_lookup_idx')),
        migrations.AddIndex('historicalclimateavailability', models.Index(
            fields=['source','data_mode'], name='hist_avail_source_idx')),
    ]
