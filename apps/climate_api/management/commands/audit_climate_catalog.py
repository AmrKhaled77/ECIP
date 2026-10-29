import json

from django.core.management.base import BaseCommand, CommandError

from apps.climate_api.services.availability_catalog import audit_catalog


class Command(BaseCommand):
    help = 'Compare catalog aggregates with source data and report temporal coverage anomalies.'

    def add_arguments(self, parser):
        parser.add_argument('--deep-duplicates', action='store_true',
                            help='Scan large source tables for duplicate observation natural keys.')

    def handle(self, *args, **options):
        report = audit_catalog(check_duplicates=options['deep_duplicates'])
        self.stdout.write(json.dumps(report, indent=2, default=str))
        mismatches = report['future_mismatches']
        historical = report['historical_mismatches']
        mask_errors = any(row['submonthly_row_count_mismatches'] for row in report['resolution_day_mask_counts'])
        if (any(mismatches.values()) or any(historical.values()) or report['invalid_future_rows']
                or report['leap_day_mask_errors'] or report['scenario_family_collisions']
                or any(report['invalid_historical_months'].values()) or mask_errors
                or report['mask_semantics_errors']):
            raise CommandError('Catalog audit found inconsistencies.')
        if options['deep_duplicates'] and (report['duplicate_future_natural_keys']
                                            or report['duplicate_historical_natural_keys']):
            raise CommandError('Duplicate source observation keys were found.')
