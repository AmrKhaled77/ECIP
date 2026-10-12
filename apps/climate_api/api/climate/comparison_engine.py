"""
Unified climate comparison engine.

A comparison is a list of *sides* (2..MAX_SIDES). Each side is a small spec:

    {
      "label": "2050 SSP2-4.5",          # optional
      "source": "historical" | "future", # default: historical
      "governorate": "cairo",            # Governorate.code
      "years": [2041, 2060],
      "month": 7,                        # optional, overrides the request-level month
      "scenario": "SSP2-4.5",            # future only (required)
      "model_name": "ACCESS-CM2",        # future only (optional -> ensemble of all models)
      "geography_code": "cairo",         # future only (optional, defaults to governorate code)
      "data_source": "...", "data_mode": "..."   # historical only (optional filters)
    }

The first side is the baseline; every other side is compared against it.
Any comparison (period vs period, governorate vs governorate, historical vs
future, scenario vs scenario, model vs model, month vs month) is just a
different choice of side specs.
"""
from dataclasses import dataclass
from typing import Optional

from django.db.models import Avg, Count

from apps.climate_api.models import (
    ClimateObservation,
    ClimateVariable,
    FutureClimateObservation,
    Governorate,
)

from .helpers import apply_month_filter, summarize_queryset

MIN_SIDES = 2
MAX_SIDES = 8
FUTURE_RESOLUTION = "monthly"  # daily/hourly rows must never be mixed in

# Percentage change is misleading for temperature (0.5 -> 1.5 degC = "+200%").
_ABSOLUTE_ONLY_UNITS = {"c", "celsius", "degc", "k", "kelvin", "f", "fahrenheit"}
_ABSOLUTE_ONLY_CODES = {"tmp", "temp", "tmax", "tmin", "tas", "tasmax", "tasmin"}


class ComparisonError(Exception):
    def __init__(self, message, status=400, extra=None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = extra or {}


@dataclass
class Side:
    index: int
    label: str
    source: str
    governorate: Governorate
    start_year: int
    end_year: int
    month: str
    scenario: Optional[str] = None
    model_name: Optional[str] = None
    geography_code: Optional[str] = None
    data_source: Optional[str] = None
    data_mode: Optional[str] = None


# --------------------------------------------------------------------------
# Parsing / validation
# --------------------------------------------------------------------------

def _parse_month(value):
    if value in (None, "", "all"):
        return "all"
    try:
        month = int(value)
    except (TypeError, ValueError):
        raise ComparisonError(f"Invalid month '{value}'. Use 1-12 or 'all'.")
    if not 1 <= month <= 12:
        raise ComparisonError(f"Invalid month '{value}'. Use 1-12 or 'all'.")
    return str(month)


def _parse_years(value, where):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ComparisonError(f"{where}: 'years' must be [start, end].")
    try:
        start, end = int(value[0]), int(value[1])
    except (TypeError, ValueError):
        raise ComparisonError(f"{where}: 'years' must contain integers.")
    if start > end:
        raise ComparisonError(f"{where}: start year is after end year.")
    return start, end


def parse_sides(raw_sides, defaults):
    if not isinstance(raw_sides, list):
        raise ComparisonError("'sides' must be a list.")
    if not MIN_SIDES <= len(raw_sides) <= MAX_SIDES:
        raise ComparisonError(f"'sides' must contain between {MIN_SIDES} and {MAX_SIDES} items.")

    gov_cache = {}
    sides = []

    for i, raw in enumerate(raw_sides):
        where = f"sides[{i}]"
        if not isinstance(raw, dict):
            raise ComparisonError(f"{where} must be an object.")

        source = (raw.get("source") or "historical").lower()
        if source not in ("historical", "future"):
            raise ComparisonError(f"{where}: source must be 'historical' or 'future'.")

        gov_code = raw.get("governorate") or defaults.get("governorate")
        if not gov_code:
            raise ComparisonError(f"{where}: 'governorate' is required.")
        if gov_code not in gov_cache:
            try:
                gov_cache[gov_code] = Governorate.objects.get(code=gov_code)
            except Governorate.DoesNotExist:
                raise ComparisonError(f"{where}: governorate '{gov_code}' was not found.", status=404)

        start, end = _parse_years(raw.get("years") or defaults.get("years"), where)

        month = _parse_month(raw["month"]) if "month" in raw else defaults["month"]

        scenario = raw.get("scenario")
        if source == "future" and not scenario:
            raise ComparisonError(
                f"{where}: 'scenario' is required for future sides "
                "(mixing scenarios in one average is meaningless). "
                "See GET climate-compare/options/ for the available values."
            )

        side = Side(
            index=i,
            label=raw.get("label") or "",
            source=source,
            governorate=gov_cache[gov_code],
            start_year=start,
            end_year=end,
            month=month,
            scenario=scenario if source == "future" else None,
            model_name=(raw.get("model_name") or None) if source == "future" else None,
            geography_code=(raw.get("geography_code") or None) if source == "future" else None,
            data_source=(raw.get("data_source") or None) if source == "historical" else None,
            data_mode=(raw.get("data_mode") or None) if source == "historical" else None,
        )
        if not side.label:
            side.label = _auto_label(side)
        sides.append(side)

    return sides


def _auto_label(side):
    parts = [side.governorate.name_ar, f"{side.start_year}-{side.end_year}"]
    if side.source == "future":
        parts.append(side.scenario)
        if side.model_name:
            parts.append(side.model_name)
    if side.month != "all":
        parts.append(f"شهر {side.month}")
    return " | ".join(parts)


# --------------------------------------------------------------------------
# Adapters: one queryset per side, always exposing year / month / value
# --------------------------------------------------------------------------

def get_side_queryset(side, variable):
    if side.source == "historical":
        qs = ClimateObservation.objects.filter(
            variable=variable,
            governorate=side.governorate,
            year__gte=side.start_year,
            year__lte=side.end_year,
        )
        if side.data_source:
            qs = qs.filter(source=side.data_source)
        if side.data_mode:
            qs = qs.filter(data_mode=side.data_mode)
    else:
        qs = FutureClimateObservation.objects.filter(
            variable=variable,
            geography_type="governorate",
            geography_code=side.geography_code or side.governorate.code,
            temporal_resolution=FUTURE_RESOLUTION,
            scenario=side.scenario,
            year__gte=side.start_year,
            year__lte=side.end_year,
        )
        if side.model_name:
            qs = qs.filter(model_name=side.model_name)

    return apply_month_filter(qs, side.month)


# --------------------------------------------------------------------------
# Statistics
# --------------------------------------------------------------------------

def _r(value, digits=4):
    return round(value, digits) if value is not None else None


def year_series(qs):
    rows = (
        qs.values("year")
        .annotate(average=Avg("value"), count=Count("id"), months=Count("month", distinct=True))
        .order_by("year")
    )
    return [
        {"year": r["year"], "average": _r(r["average"]), "count": r["count"], "months_covered": r["months"]}
        for r in rows
    ]


def climatology(qs):
    """Mean value for each calendar month (12 numbers, None where no data)."""
    by_month = {r["month"]: r["average"] for r in qs.values("month").annotate(average=Avg("value"))}
    return [_r(by_month.get(m)) for m in range(1, 13)]


def trend_per_decade(series, month):
    """Least-squares slope of the yearly average, in value-units per decade.

    With month='all', years with fewer than 12 months are skipped so a partial
    year (e.g. the current one) does not fake a trend.
    """
    points = [
        (p["year"], p["average"])
        for p in series
        if p["average"] is not None and (month != "all" or p["months_covered"] >= 12)
    ]
    if len(points) < 3:
        return None
    n = len(points)
    mean_x = sum(x for x, _ in points) / n
    mean_y = sum(y for _, y in points) / n
    denom = sum((x - mean_x) ** 2 for x, _ in points)
    if denom == 0:
        return None
    slope = sum((x - mean_x) * (y - mean_y) for x, y in points) / denom
    return round(slope * 10, 4)


def percentage_allowed(variable):
    unit = (variable.unit or "").lower().replace("°", "").replace("deg", "").replace(" ", "")
    return not (unit in _ABSOLUTE_ONLY_UNITS or (variable.code or "").lower() in _ABSOLUTE_ONLY_CODES)


def _ensemble(qs):
    rows = list(
        qs.values("model_name").annotate(average=Avg("value"), count=Count("id")).order_by("model_name")
    )
    if not rows:
        return None
    avgs = [r["average"] for r in rows]
    return {
        "model_count": len(rows),
        "mean": _r(sum(avgs) / len(avgs)),
        "min": _r(min(avgs)),
        "max": _r(max(avgs)),
        "models": [
            {"model_name": r["model_name"], "average": _r(r["average"]), "count": r["count"]} for r in rows
        ],
    }


def summarize_side(side, qs):
    summary = summarize_queryset(qs)
    series = year_series(qs)
    warnings = []

    result = {
        "label": side.label,
        "source": side.source,
        "governorate": {
            "code": side.governorate.code,
            "name_ar": side.governorate.name_ar,
            "name_en": side.governorate.name_en,
        },
        "start_year": side.start_year,
        "end_year": side.end_year,
        "month": side.month,
        **summary,
        "series": series,
        "climatology": climatology(qs),
        "trend_per_decade": trend_per_decade(series, side.month),
    }

    if side.source == "future":
        result["scenario"] = side.scenario
        result["model_name"] = side.model_name
        if not side.model_name and summary["count"]:
            ens = _ensemble(qs)
            result["ensemble"] = ens
            # Mean of per-model means, so a model with more rows does not dominate.
            result["average"] = ens["mean"]
            if ens["model_count"] > 1:
                warnings.append(
                    f"'{side.label}': average is the multi-model ensemble mean "
                    f"({ens['model_count']} models, range {ens['min']} to {ens['max']})."
                )
    else:
        combos = list(qs.values("source", "data_mode").distinct()[:5]) if summary["count"] else []
        if len(combos) > 1:
            warnings.append(
                f"'{side.label}': several historical sources/data modes are mixed in one average "
                f"({combos}). Pass data_source / data_mode to pin one."
            )

    if summary["count"] == 0:
        warnings.append(
            f"'{side.label}': no data matched. Check years, scenario/model and that "
            "geography_code matches the governorate code (see climate-compare/options/)."
        )

    return result, warnings


def compare_to_baseline(base, other, allow_pct):
    b_avg, o_avg = base["average"], other["average"]
    diff = pct = None
    if b_avg is not None and o_avg is not None:
        diff = round(o_avg - b_avg, 4)
        if allow_pct and b_avg != 0:
            pct = round(diff / b_avg * 100, 2)

    diff_range = None
    ens = other.get("ensemble")
    if b_avg is not None and ens and ens["model_count"] > 1:
        diff_range = {"min": round(ens["min"] - b_avg, 4), "max": round(ens["max"] - b_avg, 4)}

    clim_diff = [
        round(o - b, 4) if (o is not None and b is not None) else None
        for b, o in zip(base["climatology"], other["climatology"])
    ]
    return {
        "difference": diff,
        "percentage_change": pct,
        "difference_range": diff_range,
        "climatology_difference": clim_diff,
    }


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def run_comparison(payload):
    if not isinstance(payload, dict):
        raise ComparisonError("Request body must be a JSON object.")

    variable_code = payload.get("variable", "tmp")
    try:
        variable = ClimateVariable.objects.get(code=variable_code)
    except ClimateVariable.DoesNotExist:
        raise ComparisonError(f"Variable '{variable_code}' was not found.", status=404)

    defaults = {
        "month": _parse_month(payload.get("month")),
        "governorate": payload.get("governorate"),
        "years": payload.get("years"),
    }
    sides = parse_sides(payload.get("sides"), defaults)
    allow_pct = percentage_allowed(variable)

    summaries, warnings = [], []
    for side in sides:
        summary, side_warnings = summarize_side(side, get_side_queryset(side, variable))
        summaries.append(summary)
        warnings.extend(side_warnings)

    base = summaries[0]
    for other in summaries[1:]:
        other["vs_baseline"] = compare_to_baseline(base, other, allow_pct)

    response = {
        "comparison_type": "sides",
        "variable": {
            "code": variable.code,
            "name_ar": variable.name_ar,
            "name_en": variable.name_en,
            "unit": variable.unit,
        },
        "month": defaults["month"],
        "percentage_change_available": allow_pct,
        "baseline_index": 0,
        "sides": summaries,
    }
    if not allow_pct:
        response["notes"] = ["percentage_change is disabled for temperature; use difference (absolute)."]
    if warnings:
        response["warnings"] = warnings
    return response


def comparison_options():
    """What the future table actually contains + code mismatches vs Governorate."""
    scenarios = list(
        FutureClimateObservation.objects.values("scenario_family", "scenario", "model_name", "temporal_resolution")
        .annotate(count=Count("id"))
        .order_by("scenario_family", "scenario", "model_name", "temporal_resolution")
    )
    future_codes = set(
        FutureClimateObservation.objects.filter(geography_type="governorate")
        .values_list("geography_code", flat=True)
        .distinct()
    )
    gov_codes = set(Governorate.objects.values_list("code", flat=True))
    return {
        "future_combinations": scenarios,
        "future_governorate_codes": sorted(future_codes),
        "unmatched_future_codes": sorted(future_codes - gov_codes),
        "governorates_without_future_data": sorted(gov_codes - future_codes),
    }
