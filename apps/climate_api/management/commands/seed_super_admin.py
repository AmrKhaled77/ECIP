import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.climate_api.api.auth.permissions import SUPER_ADMIN_USERNAME


class Command(BaseCommand):
    help = "Create the initial ECIP super admin if it does not already exist."

    def handle(self, *args, **options):
        password = os.environ.get("ECIP_SUPERADMIN_PASSWORD", "ECIP")
        if not password:
            raise CommandError("ECIP_SUPERADMIN_PASSWORD cannot be empty.")

        User = get_user_model()
        user = User.objects.filter(username=SUPER_ADMIN_USERNAME).first()
        if user is None:
            User.objects.create_superuser(username=SUPER_ADMIN_USERNAME, password=password)
            self.stdout.write(self.style.SUCCESS(f"Created super admin '{SUPER_ADMIN_USERNAME}'."))
            return

        if not user.is_superuser:
            raise CommandError(
                f"The username '{SUPER_ADMIN_USERNAME}' is already used by a non-superuser. "
                "Rename that account before seeding the ECIP super admin."
            )

        changed = []
        if not user.is_active:
            user.is_active = True
            changed.append("is_active")
        if not user.is_staff:
            user.is_staff = True
            changed.append("is_staff")
        if changed:
            user.save(update_fields=changed)
        self.stdout.write(self.style.SUCCESS(f"Super admin '{SUPER_ADMIN_USERNAME}' is ready."))
