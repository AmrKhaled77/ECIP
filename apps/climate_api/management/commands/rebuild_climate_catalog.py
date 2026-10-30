from django.core.management.base import BaseCommand

from apps.climate_api.services.availability_catalog import rebuild_catalog


class Command(BaseCommand):
    help = 'Rebuild climate availability catalogs from the authoritative observation tables.'

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group()
        group.add_argument('--future-only', action='store_true')
        group.add_argument('--historical-only', action='store_true')

    def handle(self, *args, **options):
        future = not options['historical_only']
        historical = not options['future_only']
        rebuild_catalog(future, historical)
        self.stdout.write(self.style.SUCCESS('Climate availability catalog rebuild completed.'))
