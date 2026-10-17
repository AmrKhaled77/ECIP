"""Management command: download climate data from external source."""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Download raw climate data files from the configured source."

    def add_arguments(self, parser):
        parser.add_argument("--source", default="open-meteo", help="Data source name")
        parser.add_argument("--year", type=int, help="Year to download")

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE("Downloading climate data …"))
        # TODO: implement download logic
        self.stdout.write(self.style.SUCCESS("Done."))
