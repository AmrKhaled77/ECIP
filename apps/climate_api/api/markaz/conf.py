"""Names of the models the markaz app links to. Edit these (or set them in settings.py)
to match your existing apps."""
from django.conf import settings

GOVERNORATE_MODEL = getattr(settings, "GOVERNORATE_MODEL", "climate_api.Governorate")
VARIABLE_MODEL = getattr(settings, "VARIABLE_MODEL", "climate_api.ClimateVariable")
