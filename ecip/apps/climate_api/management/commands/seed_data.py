"""Management command: seed the database with initial/reference data."""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Seed governorates, climate variables, and other reference data."

    def add_arguments(self, parser):
        parser.add_argument(
            "--fixture",
            default="seed_data",
            help="Fixture name or path",
        )

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE("Seeding reference data …"))
        # TODO: implement seed logic
        self.stdout.write(self.style.SUCCESS("Done."))
