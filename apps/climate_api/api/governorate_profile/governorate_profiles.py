"""HTTP endpoints for the Governorate Climate Profile."""
import csv
from io import BytesIO, StringIO

from django.http import HttpResponse
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.climate_api.models import ClimateVariable, FutureClimateObservation, Governorate
from apps.climate_api.services.governorate_profile.analysis import (
    build_governorate_profile,
    build_reference_data,
)


DEFAULTS = {
    "variable": "tmp",
    "scenario": "SSP2-4.5",
    "baseline_start": 1991,
    "baseline_end": 2020,
    "future_start": 2041,
    "future_end": 2060,
}


def _profile_inputs(request):
    """Validate query parameters and return (values, error_response)."""
    values = {}
    try:
        for key, default in DEFAULTS.items():
            raw = request.query_params.get(key, default)
            if key.endswith("_start") or key.endswith("_end"):
                values[key] = int(raw)
            else:
                values[key] = str(raw).strip()
    except (TypeError, ValueError):
        return None, Response(
            {"ok": False, "error": "Year parameters must be integers."},
            status=400,
        )

    for prefix in ("baseline", "future"):
        start, end = values[f"{prefix}_start"], values[f"{prefix}_end"]
        if not (1800 <= start <= 2200) or not (1800 <= end <= 2200):
            return None, Response(
                {"ok": False, "error": f"{prefix.title()} years must be between 1800 and 2200."},
                status=400,
            )
        if start > end:
            return None, Response(
                {"ok": False, "error": f"{prefix.title()} start year must not exceed end year."},
                status=400,
            )

    if not values["variable"]:
        return None, Response({"ok": False, "error": "Variable is required."}, status=400)
    if not values["scenario"]:
        return None, Response({"ok": False, "error": "Scenario is required."}, status=400)

    return values, None


def _get_profile(request):
    values, error = _profile_inputs(request)
    if error:
        return None, error

    governorate_code = (request.query_params.get("governorate") or "").strip()
    if not governorate_code:
        return None, Response(
            {"ok": False, "error": "The governorate parameter is required."},
            status=400,
        )

    try:
        governorate = Governorate.objects.get(code__iexact=governorate_code)
    except Governorate.DoesNotExist:
        return None, Response(
            {"ok": False, "error": f"Governorate '{governorate_code}' was not found."},
            status=404,
        )

    try:
        variable = ClimateVariable.objects.get(code__iexact=values["variable"])
    except ClimateVariable.DoesNotExist:
        return None, Response(
            {"ok": False, "error": f"Climate variable '{values['variable']}' was not found."},
            status=404,
        )

    scenario_exists = FutureClimateObservation.objects.filter(
        scenario=values["scenario"],
        temporal_resolution__iexact="monthly",
    ).exists()
    if not scenario_exists:
        return None, Response(
            {"ok": False, "error": f"Scenario '{values['scenario']}' has no monthly projection records."},
            status=404,
        )

    profile = build_governorate_profile(
        governorate=governorate,
        variable=variable,
        scenario=values["scenario"],
        baseline_start=values["baseline_start"],
        baseline_end=values["baseline_end"],
        future_start=values["future_start"],
        future_end=values["future_end"],
    )
    return profile, None


@api_view(["GET"])
def governorate_profile_reference(request):
    """Return governorates, climate variables, scenarios, and data coverage."""
    return Response(build_reference_data())


@api_view(["GET"])
def governorate_profile(request):
    """Return the complete climate profile for one governorate."""
    profile, error = _get_profile(request)
    if error:
        return error
    return Response(profile)


def _flat_export_rows(profile):
    rows = []
    summary = profile["selected_summary"]
    for key, value in summary.items():
        rows.append({"section": "selected_summary", "item": key, "value": value})

    for item in profile["comparison"]:
        rows.append({"section": "comparison", **item})

    for item in profile["monthly"]:
        rows.append({"section": "monthly", **item})

    for item in profile["annual_historical"]:
        rows.append({"section": "annual_historical", **item})

    for item in profile["annual_future"]:
        rows.append({"section": "annual_future", **item})

    for item in profile["seasonal"]:
        rows.append({"section": "seasonal", **item})

    for period in ("historical", "future"):
        for extreme_type, item in profile["extremes"][period].items():
            if item:
                rows.append({
                    "section": "extremes",
                    "period": period,
                    "extreme": extreme_type,
                    **item,
                })
    return rows


@api_view(["GET"])
def governorate_profile_csv(request):
    profile, error = _get_profile(request)
    if error:
        return error

    rows = _flat_export_rows(profile)
    output = StringIO()
    output.write("\ufeff")  # UTF-8 BOM at start for correct Arabic display in Excel
    fieldnames = sorted({key for row in rows for key in row})
    writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)

    response = HttpResponse(
        output.getvalue(),
        content_type="text/csv; charset=utf-8",
    )
    response["Content-Disposition"] = (
        f'attachment; filename="governorate-profile-{profile["governorate"]["code"]}.csv"'
    )
    return response


@api_view(["GET"])
def governorate_profile_excel(request):
    profile, error = _get_profile(request)
    if error:
        return error

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        return Response(
            {"ok": False, "error": "Excel export requires openpyxl. Install it with pip install openpyxl."},
            status=503,
        )

    workbook = Workbook()
    overview = workbook.active
    overview.title = "Overview"
    overview_rows = [
        ("Governorate", profile["governorate"]["name_en"]),
        ("Governorate code", profile["governorate"]["code"]),
        ("Variable", profile["variable"]["name_en"]),
        ("Variable code", profile["variable"]["code"]),
        ("Unit", profile["variable"]["unit"]),
        ("Scenario", profile["scenario"]),
        ("Baseline start", profile["baseline_period"]["start"]),
        ("Baseline end", profile["baseline_period"]["end"]),
        ("Future start", profile["future_period"]["start"]),
        ("Future end", profile["future_period"]["end"]),
        ("Baseline value", profile["selected_summary"]["baseline_value"]),
        ("Future value", profile["selected_summary"]["future_value"]),
        ("Absolute change", profile["selected_summary"]["absolute_change"]),
        ("Percent change", profile["selected_summary"]["percent_change"]),
        ("Historical trend per year", profile["historical_trend_slope_per_year"]),
        ("Future trend per year", profile["future_trend_slope_per_year"]),
    ]
    for row in overview_rows:
        overview.append(row)

    sheets = [
        ("Comparison", profile["comparison"]),
        ("Monthly", profile["monthly"]),
        ("Historical annual", profile["annual_historical"]),
        ("Future annual", profile["annual_future"]),
        ("Seasonal", profile["seasonal"]),
    ]
    for title, rows in sheets:
        ws = workbook.create_sheet(title=title)
        if not rows:
            ws.append(["No data available"])
            continue
        headers = list(rows[0].keys())
        ws.append(headers)
        for row in rows:
            ws.append([row.get(header) for header in headers])

    extremes = workbook.create_sheet("Extremes")
    extremes.append(["period", "extreme", "year", "month", "value"])
    for period in ("historical", "future"):
        for kind in ("minimum", "maximum"):
            item = profile["extremes"][period][kind]
            if item:
                extremes.append([period, kind, item["year"], item["month"], item["value"]])

    for ws in workbook.worksheets:
        ws.freeze_panes = "A2"
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="24516B")
        for col in ws.columns:
            width = min(max(max(len(str(cell.value or "")) for cell in col) + 2, 12), 36)
            ws.column_dimensions[get_column_letter(col[0].column)].width = width

    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = (
        f'attachment; filename="governorate-profile-{profile["governorate"]["code"]}.xlsx"'
    )
    return response
