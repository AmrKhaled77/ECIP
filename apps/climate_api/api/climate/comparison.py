"""Climate comparison: climate-comparison/"""
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.climate_api.models import (
    ClimateObservation,
    ClimateVariable,
    Governorate,
)


from .comparison_engine import (
    ComparisonError,
    comparison_geographies,
    comparison_options,
    run_comparison,
)
from .helpers import apply_month_filter, build_year_series, summarize_queryset


@api_view(["GET"])
def climate_comparison(request):
    comparison_type = request.GET.get("type", "periods")
    variable_code = request.GET.get("variable", "tmp")
    month_value = request.GET.get("month", "all")

    try:
        variable = ClimateVariable.objects.get(code=variable_code)
    except ClimateVariable.DoesNotExist:
        return Response({"error": f"Variable '{variable_code}' was not found."}, status=404)

    base_qs = ClimateObservation.objects.select_related("governorate", "variable").filter(
        variable=variable
    )

    base_qs = apply_month_filter(base_qs, month_value)

    response_base = {
        "comparison_type": comparison_type,
        "month": month_value,
        "variable": {
            "code": variable.code,
            "name_ar": variable.name_ar,
            "name_en": variable.name_en,
            "unit": variable.unit,
        },
    }

    if comparison_type == "periods":
        governorate_code = request.GET.get("governorate", "cairo")

        try:
            governorate = Governorate.objects.get(code=governorate_code)
        except Governorate.DoesNotExist:
            return Response({"error": f"Governorate '{governorate_code}' was not found."}, status=404)

        p1_start = int(request.GET.get("period1_start", 1991))
        p1_end = int(request.GET.get("period1_end", 2020))
        p2_start = int(request.GET.get("period2_start", 2021))
        p2_end = int(request.GET.get("period2_end", 2024))

        p1_qs = base_qs.filter(
            governorate=governorate,
            year__gte=p1_start,
            year__lte=p1_end,
        )
        p2_qs = base_qs.filter(
            governorate=governorate,
            year__gte=p2_start,
            year__lte=p2_end,
        )

        p1_summary = summarize_queryset(p1_qs)
        p2_summary = summarize_queryset(p2_qs)

        difference = None
        percentage_change = None

        if p1_summary["average"] is not None and p2_summary["average"] is not None:
            difference = round(p2_summary["average"] - p1_summary["average"], 4)

            if p1_summary["average"] != 0:
                percentage_change = round((difference / p1_summary["average"]) * 100, 2)

        return Response({
            **response_base,
            "governorate": {
                "code": governorate.code,
                "name_ar": governorate.name_ar,
                "name_en": governorate.name_en,
            },
            "periods": [
                {
                    "label": "الفترة الأولى",
                    "start_year": p1_start,
                    "end_year": p1_end,
                    **p1_summary,
                    "series": build_year_series(p1_qs),
                },
                {
                    "label": "الفترة الثانية",
                    "start_year": p2_start,
                    "end_year": p2_end,
                    **p2_summary,
                    "series": build_year_series(p2_qs),
                },
            ],
            "difference": difference,
            "percentage_change": percentage_change,
        })

    if comparison_type == "governorates":
        governorate_codes = [
            item.strip()
            for item in request.GET.get("governorates", "cairo,giza").split(",")
            if item.strip()
        ]

        start_year = int(request.GET.get("start_year", 1991))
        end_year = int(request.GET.get("end_year", 2020))

        govs = list(Governorate.objects.filter(code__in=governorate_codes).order_by("name_ar"))

        results = []

        for gov in govs:
            gov_qs = base_qs.filter(
                governorate=gov,
                year__gte=start_year,
                year__lte=end_year,
            )

            summary = summarize_queryset(gov_qs)

            results.append({
                "governorate": {
                    "code": gov.code,
                    "name_ar": gov.name_ar,
                    "name_en": gov.name_en,
                },
                "start_year": start_year,
                "end_year": end_year,
                **summary,
                "series": build_year_series(gov_qs),
            })

        results = sorted(
            results,
            key=lambda item: item["average"] if item["average"] is not None else -999999,
            reverse=True,
        )

        return Response({
            **response_base,
            "start_year": start_year,
            "end_year": end_year,
            "governorates": results,
        })

    return Response({
        "error": "Invalid comparison type. Use periods or governorates."
    }, status=400)


@api_view(["POST"])
def climate_compare(request):
    """
    Unified comparison. Body:
    {
      "variable": "tmp", "month": "all",
      "sides": [ {side}, {side}, ... ]      # first side is the baseline
    }
    See comparison_engine.py for the side spec.
    """
    try:
        return Response(run_comparison(request.data))
    except ComparisonError as exc:
        return Response({"error": exc.message, **exc.extra}, status=exc.status)


@api_view(["GET"])
def climate_compare_options(request):
    """Scenarios/models in the future table and governorate-code mismatches."""
    return Response(comparison_options())


@api_view(["GET"])
def climate_compare_geographies(request):
    """Return locations with data for the selected variable and side filters."""
    try:
        return Response(comparison_geographies(request.query_params))
    except ComparisonError as exc:
        return Response({"error": exc.message, **exc.extra}, status=exc.status)
