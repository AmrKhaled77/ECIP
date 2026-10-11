"""Management command: import climate data into the database."""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Import climate CSV/NetCDF files into the database."

    def add_arguments(self, parser):
        parser.add_argument("file", help="Path to the file to import")
        parser.add_argument("--dry-run", action="store_true", help="Validate only, don't save")

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE(f"Importing {options['file']} …"))
        # TODO: implement import logic
        self.stdout.write(self.style.SUCCESS("Done."))
