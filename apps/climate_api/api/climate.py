# """
# API views for climate variables and future scenarios.
# Migrated from apps.climate.views.basic
# """

# from django.db.models import Count
# from rest_framework.decorators import api_view
# from rest_framework.response import Response

# from apps.climate_api.models import ClimateVariable, FutureClimateObservation


# @api_view(["GET"])
# def climate_variables_list(request):
#     data = []

#     for var in ClimateVariable.objects.all().order_by("code"):
#         data.append({
#             "id": var.id,
#             "code": var.code,
#             "name_ar": var.name_ar,
#             "name_en": var.name_en,
#             "name_fr": getattr(var, "name_fr", "") or var.name_en,
#             "unit": var.unit,
#             "source_parameter": var.source_parameter,
#         })

#     return Response(data)


# @api_view(["GET"])
# def future_scenarios_list(request):
#     rows = (
#         FutureClimateObservation.objects
#         .values(
#             "scenario_family",
#             "scenario",
#             "model_name",
#             "temporal_resolution",
#         )
#         .annotate(count=Count("id"))
#         .order_by(
#             "scenario_family",
#             "scenario",
#             "model_name",
#             "temporal_resolution",
#         )
#     )

#     return Response(list(rows))
