
"""Climate variables list: climate-variables/"""

from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.climate_api.api.climate.palettes import get_climate_metric_colors
from apps.climate_api.models import ClimateVariable


@api_view(["GET"])
def climate_variables_list(request):
    data = []

    for var in ClimateVariable.objects.all().order_by("code"):
        data.append({
            "id": var.id,
            "code": var.code,
            "name_ar": var.name_ar,
            "name_en": var.name_en,
            "name_fr": getattr(var, "name_fr", "") or var.name_en,
            "unit": var.unit,
            "source_parameter": var.source_parameter,
            "colors": get_climate_metric_colors(var.code),
        })

    return Response(data)
