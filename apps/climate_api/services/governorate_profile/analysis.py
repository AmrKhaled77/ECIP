"""Data retrieval and climate calculations for Governorate Climate Profile."""
from collections import defaultdict
from statistics import mean
from django.db.models import Avg, Count, Max, Min

from apps.climate_api.models import (
    ClimateObservation,
    ClimateVariable,
    FutureClimateObservation,
)

MONTHS = [
    {"month": 1, "key": "jan"}, {"month": 2, "key": "feb"},
    {"month": 3, "key": "mar"}, {"month": 4, "key": "apr"},
    {"month": 5, "key": "may"}, {"month": 6, "key": "jun"},
    {"month": 7, "key": "jul"}, {"month": 8, "key": "aug"},
    {"month": 9, "key": "sep"}, {"month": 10, "key": "oct"},
    {"month": 11, "key": "nov"}, {"month": 12, "key": "dec"},
]
SEASONS = {
    "DJF": (12, 1, 2),
    "MAM": (3, 4, 5),
    "JJA": (6, 7, 8),
    "SON": (9, 10, 11),
}
PRECIPITATION_CODES = {"pre", "pr", "precip", "precipitation"}


def _round(value, digits=3):
    return round(float(value), digits) if value is not None else None


def _is_precipitation(variable):
    return variable.code.lower() in PRECIPITATION_CODES


def _rows_to_variable_month_maps(rows):
    """Map each variable to (year, month) means across duplicate records."""
    result = defaultdict(dict)
    for row in rows:
        if row["month"] is None or not 1 <= row["month"] <= 12:
            continue
        result[row["variable_id"]][(row["year"], row["month"])] = {
            "value": float(row["value"]) if row["value"] is not None else None,
            "records": int(row.get("records", 1)),
        }
    return dict(result)


def _historical_month_maps(governorate, start_year, end_year):
    """Fetch monthly means for all variables in one grouped database query."""
    rows = (
        ClimateObservation.objects
        .filter(
            governorate=governorate,
            year__gte=start_year,
            year__lte=end_year,
            month__gte=1,
            month__lte=12,
        )
        .values("variable_id", "year", "month")
        .annotate(value=Avg("value"), records=Count("id"))
        .order_by("variable_id", "year", "month")
    )
    return _rows_to_variable_month_maps(rows)


def _future_month_maps(governorate, scenario, start_year, end_year):
    # Do not mix temporal resolutions. Monthly records are required for monthly,
    # seasonal, and annual calculations in this implementation. Group every
    # variable in one query instead of rescanning the observations table once
    # per variable when constructing the profile's comparison rows.
    rows = (
        FutureClimateObservation.objects
        .filter(
            geography_type="governorate",
            # The geography index starts with (geography_type, geography_code).
            # Exact matching lets PostgreSQL use it; iexact wrapped the code in
            # UPPER() and forced a scan of the very large observations table.
            geography_code=governorate.code,
            scenario=scenario,
            temporal_resolution="monthly",
            year__gte=start_year,
            year__lte=end_year,
            month__gte=1,
            month__lte=12,
        )
        .values("variable_id", "year", "month")
        .annotate(value=Avg("value"), records=Count("id"))
        .order_by("variable_id", "year", "month")
    )
    return _rows_to_variable_month_maps(rows)


def _annual_series(month_map, variable):
    """Only return complete 12-month years to avoid biased annual statistics."""
    by_year = defaultdict(dict)
    for (year, month), item in month_map.items():
        if item["value"] is not None:
            by_year[year][month] = item["value"]

    precipitation = _is_precipitation(variable)
    series = []
    for year in sorted(by_year):
        values = by_year[year]
        if len(values) != 12:
            continue
        annual_value = sum(values.values()) if precipitation else mean(values.values())
        series.append({"year": year, "value": _round(annual_value), "months_count": 12})
    return series


def _monthly_climatology(month_map):
    by_month = defaultdict(list)
    for (_, month), item in month_map.items():
        if item["value"] is not None:
            by_month[month].append(item["value"])

    result = []
    for month in range(1, 13):
        values = by_month.get(month, [])
        result.append({
            "month": month,
            "baseline": _round(mean(values)) if values else None,
            "minimum": _round(min(values)) if values else None,
            "maximum": _round(max(values)) if values else None,
            "years_count": len(values),
        })
    return result


def _seasonal_summary(month_map, variable):
    by_season_year = defaultdict(dict)
    for (year, month), item in month_map.items():
        if item["value"] is None:
            continue
        if month in (12, 1, 2):
            season = "DJF"
            season_year = year + 1 if month == 12 else year
        elif month in (3, 4, 5):
            season, season_year = "MAM", year
        elif month in (6, 7, 8):
            season, season_year = "JJA", year
        else:
            season, season_year = "SON", year
        by_season_year[(season, season_year)][month] = item["value"]

    output = []
    precipitation = _is_precipitation(variable)
    for season, months in SEASONS.items():
        values = []
        for (record_season, _), month_values in by_season_year.items():
            if record_season != season or any(month not in month_values for month in months):
                continue
            season_value = (
                sum(month_values[month] for month in months)
                if precipitation else
                mean(month_values[month] for month in months)
            )
            values.append(season_value)
        output.append({
            "season": season,
            "value": _round(mean(values)) if values else None,
            "seasons_count": len(values),
        })
    return output


def _trend_slope(series):
    """Ordinary least-squares slope; returns None with fewer than 2 years."""
    points = [(float(item["year"]), float(item["value"])) for item in series
              if item.get("year") is not None and item.get("value") is not None]
    if len(points) < 2:
        return None
    x_mean = mean(x for x, _ in points)
    y_mean = mean(y for _, y in points)
    denominator = sum((x - x_mean) ** 2 for x, _ in points)
    if denominator == 0:
        return None
    return _round(sum((x - x_mean) * (y - y_mean) for x, y in points) / denominator)


def _extremes(month_map):
    values = [
        {"year": year, "month": month, "value": item["value"]}
        for (year, month), item in month_map.items()
        if item["value"] is not None
    ]
    if not values:
        return {"minimum": None, "maximum": None}
    low = min(values, key=lambda item: item["value"])
    high = max(values, key=lambda item: item["value"])
    return {
        "minimum": {**low, "value": _round(low["value"])},
        "maximum": {**high, "value": _round(high["value"])},
    }


def _summary(annual_series):
    values = [item["value"] for item in annual_series if item["value"] is not None]
    return {
        "value": _round(mean(values)) if values else None,
        "minimum": _round(min(values)) if values else None,
        "maximum": _round(max(values)) if values else None,
        "complete_years": len(values),
    }


def _localized_variable(variable):
    return {
        "code": variable.code,
        "name_ar": variable.name_ar,
        "name_en": variable.name_en,
        "name_fr": variable.name_fr or variable.name_en,
        "unit": variable.unit,
        "source_parameter": variable.source_parameter,
    }


def _comparison_row(variable, baseline_map, future_map):
    baseline = _summary(_annual_series(baseline_map, variable))["value"]
    future = _summary(_annual_series(future_map, variable))["value"]
    change = future - baseline if baseline is not None and future is not None else None
    percent = (
        (change / abs(baseline) * 100)
        if change is not None and baseline != 0 else None
    )
    return {
        **_localized_variable(variable),
        "baseline_value": _round(baseline),
        "future_value": _round(future),
        "absolute_change": _round(change),
        "percent_change": _round(percent, 2),
        "baseline_available": baseline is not None,
        "future_available": future is not None,
    }


def build_reference_data():
    from django.db.models import Min, Max
    from apps.climate_api.models import (
        Governorate, FutureClimateAvailability, HistoricalClimateAvailability,
    )

    governors = Governorate.objects.order_by("name_ar")
    variables = ClimateVariable.objects.order_by("name_en")
    # The availability catalogs are pre-aggregated from source observations.
    # Querying DISTINCT scenarios and min/max years from the raw future table can
    # scan tens of millions of rows and leave the map's initial selectors blank.
    scenarios = list(
        FutureClimateAvailability.objects
        .filter(temporal_resolution="monthly")
        .values_list("scenario", flat=True)
        .distinct()
        .order_by("scenario")
    )
    historical = HistoricalClimateAvailability.objects.aggregate(
        min_year=Min("year"),
        max_year=Max("year"),
    )
    future = FutureClimateAvailability.objects.aggregate(
        min_year=Min("year"),
        max_year=Max("year"),
    )
    return {
        "ok": True,
        "governorates": [{
            "id": gov.id, "code": gov.code,
            "name_ar": gov.name_ar, "name_en": gov.name_en,
            "name_fr": gov.name_fr or gov.name_en,
            "lat": gov.lat, "lon": gov.lon,
        } for gov in governors],
        "variables": [_localized_variable(variable) for variable in variables],
        "scenarios": scenarios,
        "historical_coverage": historical,
        "future_coverage": future,
        "year_ranges": {
            "historical": {
                "min": historical["min_year"] if historical["min_year"] is not None else 0,
                "max": historical["max_year"] if historical["max_year"] is not None else -1,
            },
            "future": {
                "min": future["min_year"] if future["min_year"] is not None else 0,
                "max": future["max_year"] if future["max_year"] is not None else -1,
            },
        },
    }


def build_governorate_profile(governorate, variable, scenario,
                              baseline_start, baseline_end, future_start, future_end):
    baseline_maps = _historical_month_maps(governorate, baseline_start, baseline_end)
    future_maps = _future_month_maps(
        governorate, scenario, future_start, future_end
    )
    baseline_map = baseline_maps.get(variable.id, {})
    future_map = future_maps.get(variable.id, {})

    baseline_annual = _annual_series(baseline_map, variable)
    future_annual = _annual_series(future_map, variable)
    baseline_summary = _summary(baseline_annual)
    future_summary = _summary(future_annual)
    baseline_value = baseline_summary["value"]
    future_value = future_summary["value"]
    change = future_value - baseline_value if baseline_value is not None and future_value is not None else None
    percent_change = (
        change / abs(baseline_value) * 100
        if change is not None and baseline_value != 0 else None
    )

    monthly_baseline = _monthly_climatology(baseline_map)
    monthly_future = _monthly_climatology(future_map)
    monthly = []
    for left, right in zip(monthly_baseline, monthly_future):
        b, f = left["baseline"], right["baseline"]
        monthly.append({
            "month": left["month"],
            "baseline": b,
            "future": f,
            "change": _round(f - b) if b is not None and f is not None else None,
            "baseline_min": left["minimum"],
            "baseline_max": left["maximum"],
            "future_min": right["minimum"],
            "future_max": right["maximum"],
            "baseline_years_count": left["years_count"],
            "future_years_count": right["years_count"],
        })

    baseline_seasons = {item["season"]: item for item in _seasonal_summary(baseline_map, variable)}
    future_seasons = {item["season"]: item for item in _seasonal_summary(future_map, variable)}
    seasonal = []
    for season in SEASONS:
        b = baseline_seasons[season]["value"]
        f = future_seasons[season]["value"]
        seasonal.append({
            "season": season, "baseline": b, "future": f,
            "change": _round(f - b) if b is not None and f is not None else None,
            "baseline_count": baseline_seasons[season]["seasons_count"],
            "future_count": future_seasons[season]["seasons_count"],
        })

    # Comparison across available variables. Each variable is queried independently
    # so its own unit and aggregation semantics are respected.
    comparison = []
    all_variables = ClimateVariable.objects.order_by("name_en")
    for item_variable in all_variables:
        b_map = baseline_maps.get(item_variable.id, {})
        f_map = future_maps.get(item_variable.id, {})
        comparison.append(_comparison_row(item_variable, b_map, f_map))

    return {
        "ok": True,
        "governorate": {
            "id": governorate.id, "code": governorate.code,
            "name_ar": governorate.name_ar, "name_en": governorate.name_en,
            "name_fr": governorate.name_fr or governorate.name_en,
            "lat": governorate.lat, "lon": governorate.lon,
        },
        "variable": _localized_variable(variable),
        "scenario": scenario,
        "baseline_period": {"start": baseline_start, "end": baseline_end},
        "future_period": {"start": future_start, "end": future_end},
        "selected_summary": {
            "code": variable.code,
            "baseline_value": baseline_value,
            "future_value": future_value,
            "absolute_change": _round(change),
            "percent_change": _round(percent_change, 2),
            "unit": variable.unit,
            "baseline_complete_years": baseline_summary["complete_years"],
            "future_complete_years": future_summary["complete_years"],
        },
        "comparison": comparison,
        "monthly": monthly,
        "annual_historical": baseline_annual,
        "annual_future": future_annual,
        "seasonal": seasonal,
        "historical_trend_slope_per_year": _trend_slope(baseline_annual),
        "future_trend_slope_per_year": _trend_slope(future_annual),
        "extremes": {
            "historical": _extremes(baseline_map),
            "future": _extremes(future_map),
        },
        "records": {
            "historical_months": len(baseline_map),
            "future_months": len(future_map),
        },
        "data_quality": {
            "annual_policy": "Annual statistics use only years with all 12 monthly values.",
            "duplicate_policy": "Multiple source/model records for the same year and month are averaged.",
            "future_resolution": "Only monthly future records are used; other resolutions are not mixed.",
            "extremes_policy": "Extremes are based on monthly aggregated values, not daily extremes.",
        },
    }
