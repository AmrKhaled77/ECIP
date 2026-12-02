"""Climate comparisons over historical and future observation datasets."""
import calendar
from collections import defaultdict
from dataclasses import dataclass
from statistics import mean
from typing import Optional

from django.db.models import Avg, Count, Max, Min, Sum

from apps.climate_api.models import (
    ClimateObservation,
    ClimateVariable,
    FutureClimateAvailability,
    FutureClimateObservation,
    Governorate,
    HistoricalClimateAvailability,
    ProtectedArea,
    ProtectedAreaClimateObservation,
)

MIN_SIDES = 2
MAX_SIDES = 8
TEMPORAL_RESOLUTIONS = {"monthly", "daily", "hourly"}
HISTORICAL_GEOGRAPHIES = {"governorate", "protected_area"}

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
    geography_type: str
    geography_code: Optional[str]
    start_year: int
    end_year: int
    month: str
    scenario_family: Optional[str] = None
    scenario: Optional[str] = None
    model_name: Optional[str] = None
    ensemble_member: Optional[str] = None
    temporal_resolution: str = "monthly"
    data_source: Optional[str] = None
    data_mode: Optional[str] = None
    future_source: Optional[str] = None
    data_quality: Optional[str] = None
    method: Optional[str] = None
    day: Optional[int] = None
    hour: Optional[int] = None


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


def _optional_text(value):
    value = str(value or "").strip()
    return value or None


def parse_sides(raw_sides, defaults):
    if not isinstance(raw_sides, list):
        raise ComparisonError("'sides' must be a list.")
    if not MIN_SIDES <= len(raw_sides) <= MAX_SIDES:
        raise ComparisonError(f"'sides' must contain between {MIN_SIDES} and {MAX_SIDES} items.")

    sides = []
    for i, raw in enumerate(raw_sides):
        where = f"sides[{i}]"
        if not isinstance(raw, dict):
            raise ComparisonError(f"{where} must be an object.")

        source = (raw.get("source") or "historical").lower()
        if source not in ("historical", "future"):
            raise ComparisonError(f"{where}: source must be 'historical' or 'future'.")

        geography_type = _optional_text(raw.get("geography_type")) or "governorate"
        if source == "historical" and geography_type not in HISTORICAL_GEOGRAPHIES:
            raise ComparisonError(
                f"{where}: historical geography_type must be one of {sorted(HISTORICAL_GEOGRAPHIES)}."
            )

        if "geography_code" in raw:
            raw_code = raw.get("geography_code")
        else:
            raw_code = raw.get("governorate") or defaults.get("governorate")
        geography_code = _optional_text(raw_code)

        start, end = _parse_years(raw.get("years") or defaults.get("years"), where)
        month = _parse_month(raw["month"]) if "month" in raw else defaults["month"]
        scenario_family = _optional_text(raw.get("scenario_family"))
        scenario = _optional_text(raw.get("scenario"))
        model_name = _optional_text(raw.get("model_name"))
        ensemble_member = _optional_text(raw.get("ensemble_member"))
        temporal_resolution = _optional_text(raw.get("temporal_resolution")) or "monthly"
        try:
            day = int(raw["day"]) if raw.get("day") not in (None, "") else None
            hour = int(raw["hour"]) if raw.get("hour") not in (None, "") else None
        except (TypeError, ValueError):
            raise ComparisonError(f"{where}: day and hour must be integers.")

        if source == "future":
            if not scenario:
                raise ComparisonError(f"{where}: 'scenario' is required for future sides.")
            if temporal_resolution not in TEMPORAL_RESOLUTIONS:
                raise ComparisonError(
                    f"{where}: temporal_resolution must be one of {sorted(TEMPORAL_RESOLUTIONS)}."
                )
            if day is not None and (temporal_resolution == "monthly" or not 1 <= day <= 31):
                raise ComparisonError(f"{where}: day is available for daily/hourly data and must be 1-31.")
            if hour is not None and (temporal_resolution != "hourly" or not 0 <= hour <= 23):
                raise ComparisonError(f"{where}: hour is available for hourly data and must be 0-23.")
        elif temporal_resolution != "monthly":
            raise ComparisonError(f"{where}: historical observations are available monthly only.")
        elif day is not None or hour is not None:
            raise ComparisonError(f"{where}: day and hour filters require future daily/hourly data.")

        side = Side(
            index=i,
            label=_optional_text(raw.get("label")) or "",
            source=source,
            geography_type=geography_type,
            geography_code=geography_code,
            start_year=start,
            end_year=end,
            month=month,
            scenario_family=scenario_family if source == "future" else None,
            scenario=scenario if source == "future" else None,
            model_name=model_name if source == "future" else None,
            ensemble_member=ensemble_member if source == "future" else None,
            temporal_resolution=temporal_resolution if source == "future" else "monthly",
            data_source=_optional_text(raw.get("data_source")) if source == "historical" else None,
            data_mode=_optional_text(raw.get("data_mode")) if source == "historical" else None,
            future_source=_optional_text(raw.get("future_source")) if source == "future" else None,
            data_quality=_optional_text(raw.get("data_quality")) if source == "future" else None,
            method=_optional_text(raw.get("method")) if source == "future" else None,
            day=day if source == "future" else None,
            hour=hour if source == "future" else None,
        )
        if not side.label:
            side.label = _auto_label(side)
        sides.append(side)
    return sides


def _auto_label(side):
    location = side.geography_code or f"All {side.geography_type.replace('_', ' ')}s"
    parts = [location, f"{side.start_year}-{side.end_year}"]
    if side.source == "future":
        parts.append(side.scenario)
        parts.append(side.temporal_resolution)
        if side.model_name:
            parts.append(side.model_name)
        if side.ensemble_member:
            parts.append(side.ensemble_member)
    if side.month != "all":
        parts.append(f"Month {side.month}")
    return " | ".join(str(part) for part in parts if part)


def get_side_queryset(side, variable):
    if side.source == "historical":
        if side.geography_type == "protected_area":
            qs = ProtectedAreaClimateObservation.objects.filter(
                variable=variable,
                year__gte=side.start_year,
                year__lte=side.end_year,
            )
            if side.geography_code:
                qs = qs.filter(protected_area__code=side.geography_code)
            location_field = "protected_area__code"
        else:
            qs = ClimateObservation.objects.filter(
                variable=variable,
                year__gte=side.start_year,
                year__lte=side.end_year,
            )
            if side.geography_code:
                qs = qs.filter(governorate__code=side.geography_code)
            location_field = "governorate__code"
        if side.data_source:
            qs = qs.filter(source=side.data_source)
        if side.data_mode:
            qs = qs.filter(data_mode=side.data_mode)
        identity_fields = [location_field, "source", "data_mode"]
    else:
        qs = FutureClimateObservation.objects.filter(
            variable=variable,
            geography_type=side.geography_type,
            temporal_resolution=side.temporal_resolution,
            scenario=side.scenario,
            year__gte=side.start_year,
            year__lte=side.end_year,
        )
        if side.geography_code:
            qs = qs.filter(geography_code=side.geography_code)
        if side.scenario_family:
            qs = qs.filter(scenario_family=side.scenario_family)
        if side.model_name:
            qs = qs.filter(model_name=side.model_name)
        if side.ensemble_member:
            qs = qs.filter(ensemble_member=side.ensemble_member)
        if side.future_source:
            qs = qs.filter(source=side.future_source)
        if side.data_quality:
            qs = qs.filter(data_quality=side.data_quality)
        if side.method:
            qs = qs.filter(method=side.method)
        if side.day is not None:
            qs = qs.filter(day=side.day)
        if side.hour is not None:
            qs = qs.filter(hour=side.hour)
        location_field = "geography_code"
        identity_fields = [
            location_field, "model_name", "ensemble_member", "source", "data_quality", "method",
        ]

    if side.month != "all":
        qs = qs.filter(month=int(side.month))
    return qs, identity_fields


def _round(value, digits=6):
    return round(float(value), digits) if value is not None else None


def _mean_or_none(values):
    values = [value for value in values if value is not None]
    return mean(values) if values else None


def _month_has_complete_time_coverage(row, side):
    if side.source == "historical" or side.temporal_resolution == "monthly":
        expected_records = 1
    else:
        days = calendar.monthrange(row["year"], row["month"])[1]
        if side.temporal_resolution == "daily":
            expected_records = 1 if side.day is not None else days
        elif side.day is not None:
            expected_records = 1 if side.hour is not None else 24
        else:
            expected_records = days if side.hour is not None else days * 24
    return row["row_count"] >= expected_records


def _aggregate_expression(aggregation):
    return Sum("value") if aggregation == "annual_total" else Avg("value")


def _bucket_rows(qs, fields, aggregation):
    return list(
        qs.values(*fields)
        .annotate(
            bucket_value=_aggregate_expression(aggregation),
            row_count=Count("id"),
            minimum=Min("value"),
            maximum=Max("value"),
        )
        .order_by(*fields)
    )


def _annual_rows_from_monthly(monthly_rows, identity_fields, aggregation):
    grouped = {}
    for row in monthly_rows:
        identity = tuple(row[field] for field in identity_fields)
        key = (row["year"], *identity)
        item = grouped.setdefault(key, {
            "year": row["year"],
            "identity": identity,
            "row_count": 0,
            "weighted_sum": 0.0,
            "value_sum": 0.0,
        })
        item["row_count"] += row["row_count"]
        if aggregation == "annual_total":
            item["value_sum"] += row["bucket_value"] or 0
        else:
            item["weighted_sum"] += (row["bucket_value"] or 0) * row["row_count"]

    annual_rows = []
    for item in grouped.values():
        value = item["value_sum"] if aggregation == "annual_total" else item["weighted_sum"] / item["row_count"]
        annual_rows.append({
            "year": item["year"],
            "bucket_value": value,
            "row_count": item["row_count"],
            **dict(zip(identity_fields, item["identity"])),
        })
    return sorted(annual_rows, key=lambda row: tuple(row[field] for field in ("year", *identity_fields)))


def _annual_series_from_buckets(annual_rows, monthly_rows, side):
    values_by_year = defaultdict(list)
    counts_by_year = defaultdict(int)
    months_by_year = defaultdict(set)

    if side.source == "future":
        per_model_year = defaultdict(list)
        for row in annual_rows:
            per_model_year[(row["year"], row["model_name"])].append(row["bucket_value"])
            counts_by_year[row["year"]] += row["row_count"]
        for (year, _), values in per_model_year.items():
            values_by_year[year].append(_mean_or_none(values))
    else:
        for row in annual_rows:
            values_by_year[row["year"]].append(row["bucket_value"])
            counts_by_year[row["year"]] += row["row_count"]

    for row in monthly_rows:
        months_by_year[row["year"]].add(row["month"])

    return [
        {
            "year": year,
            "average": _round(_mean_or_none(values)),
            "count": counts_by_year[year],
            "months_covered": len(months_by_year[year]),
        }
        for year, values in sorted(values_by_year.items())
    ]


def _climatology_from_buckets(rows, side):
    per_year_month = defaultdict(list)
    for row in rows:
        key = (row["year"], row["month"])
        if side.source == "future":
            key += (row["model_name"],)
        per_year_month[key].append(row["bucket_value"])

    by_month = defaultdict(list)
    by_year_month = defaultdict(list)
    for key, values in per_year_month.items():
        year, month = key[:2]
        by_year_month[(year, month)].append(_mean_or_none(values))
    for (year, month), values in by_year_month.items():
        by_month[month].append(_mean_or_none(values))
    return [_round(_mean_or_none(by_month.get(month, []))) for month in range(1, 13)]


def trend_per_decade(series, month):
    points = [
        (point["year"], point["average"])
        for point in series
        if point["average"] is not None and (month != "all" or point["months_covered"] >= 12)
    ]
    if len(points) < 3:
        return None
    count = len(points)
    mean_x = sum(year for year, _ in points) / count
    mean_y = sum(value for _, value in points) / count
    denominator = sum((year - mean_x) ** 2 for year, _ in points)
    if denominator == 0:
        return None
    slope = sum((year - mean_x) * (value - mean_y) for year, value in points) / denominator
    return _round(slope * 10)


def percentage_allowed(variable):
    unit = (variable.unit or "").lower().replace("°", "").replace("deg", "").replace(" ", "")
    return not (unit in _ABSOLUTE_ONLY_UNITS or (variable.code or "").lower() in _ABSOLUTE_ONLY_CODES)


def _model_ensemble(annual_rows, side):
    if side.source != "future" or side.model_name:
        return None

    model_year_values = defaultdict(lambda: defaultdict(list))
    model_counts = defaultdict(int)
    for row in annual_rows:
        model_year_values[row["model_name"]][row["year"]].append(row["bucket_value"])
        model_counts[row["model_name"]] += row["row_count"]
    if not model_year_values:
        return None

    models = []
    for model_name, yearly in sorted(model_year_values.items()):
        average = _mean_or_none([_mean_or_none(values) for _, values in sorted(yearly.items())])
        models.append({
            "model_name": model_name,
            "average": _round(average),
            "count": model_counts[model_name],
        })
    averages = [model["average"] for model in models if model["average"] is not None]
    return {
        "model_count": len(averages),
        "member_count": len({row["ensemble_member"] for row in annual_rows}),
        "mean": _round(_mean_or_none(averages)),
        "min": _round(min(averages)) if averages else None,
        "max": _round(max(averages)) if averages else None,
        "models": models,
    }


def _geography_reference(side):
    if not side.geography_code:
        return {
            "type": side.geography_type,
            "code": None,
            "name_ar": "كل المواقع المطابقة",
            "name_en": "All matching locations",
        }

    if side.geography_type == "governorate":
        row = Governorate.objects.filter(code=side.geography_code).values("code", "name_ar", "name_en").first()
    elif side.geography_type == "protected_area":
        row = ProtectedArea.objects.filter(code=side.geography_code).values("code", "name_ar", "name_en").first()
    else:
        row = None

    if not row:
        return {
            "type": side.geography_type,
            "code": side.geography_code,
            "name_ar": side.geography_code,
            "name_en": side.geography_code,
        }
    return {"type": side.geography_type, **row}


def summarize_side(side, qs, identity_fields, aggregation, monthly_bucket_rows=None):
    selected_identity = list(identity_fields)
    # Deduplicate field names while retaining deterministic grouping order.
    selected_identity = list(dict.fromkeys(selected_identity))
    matched_monthly_rows = (
        monthly_bucket_rows
        if monthly_bucket_rows is not None
        else _bucket_rows(qs, ["year", "month", *selected_identity], aggregation)
    )
    matched_count = sum(row["row_count"] for row in matched_monthly_rows)
    excluded_count = 0
    monthly_rows = matched_monthly_rows
    if side.month == "all" and matched_monthly_rows:
        rows_by_series_year = defaultdict(list)
        for row in matched_monthly_rows:
            identity = tuple(row[field] for field in selected_identity)
            rows_by_series_year[(row["year"], identity)].append(row)
        complete_series_years = {
            key for key, rows in rows_by_series_year.items()
            if len(rows) == 12 and all(_month_has_complete_time_coverage(row, side) for row in rows)
        }
        monthly_rows = [
            row for row in matched_monthly_rows
            if (row["year"], tuple(row[field] for field in selected_identity)) in complete_series_years
        ]
    elif side.month != "all":
        monthly_rows = [
            row for row in matched_monthly_rows
            if _month_has_complete_time_coverage(row, side)
        ]
    excluded_count = matched_count - sum(row["row_count"] for row in monthly_rows)

    annual_rows = _annual_rows_from_monthly(monthly_rows, selected_identity, aggregation)

    # Aggregate time slots per location/model/member before combining them so
    # dense models or locations do not dominate the chart series.
    series = _annual_series_from_buckets(annual_rows, monthly_rows, side)

    annual_means = [point["average"] for point in series if point["average"] is not None]
    average = _mean_or_none(annual_means)
    if aggregation == "annual_total" and annual_means:
        minimum = min(annual_means)
        maximum = max(annual_means)
    else:
        minimum = min((row["minimum"] for row in monthly_rows), default=None)
        maximum = max((row["maximum"] for row in monthly_rows), default=None)

    summary = {
        "average": _round(average),
        "minimum": _round(minimum),
        "maximum": _round(maximum),
        "count": matched_count,
        "used_count": sum(row["row_count"] for row in monthly_rows),
        "excluded_count": excluded_count,
    }
    ensemble = _model_ensemble(annual_rows, side)
    if ensemble and ensemble["model_count"]:
        # Match the year-balanced annual series even when model coverage differs.
        ensemble["mean"] = summary["average"]

    warnings = []
    if side.source == "future":
        selected_member_count = len({row["ensemble_member"] for row in annual_rows})
        if ensemble:
            if ensemble["model_count"] > 1:
                warnings.append(
                    f"'{side.label}': the future value is an equal-weight mean of "
                    f"{ensemble['model_count']} models and {ensemble['member_count']} ensemble members."
                )
            if side.ensemble_member is None and ensemble["member_count"] > 1:
                warnings.append(f"'{side.label}': ensemble members are averaged within each model.")
        elif side.model_name and side.ensemble_member is None and selected_member_count > 1:
            warnings.append(f"'{side.label}': all {selected_member_count} ensemble members for {side.model_name} are averaged.")
        future_provenance = {
            (row["source"], row["data_quality"], row["method"])
            for row in monthly_rows
        }
        if len(future_provenance) > 1 and not (side.future_source or side.data_quality or side.method):
            warnings.append(
                f"'{side.label}': multiple future sources, methods, or quality classes are included. "
                "Add provenance filters to compare a single data stream."
            )
    else:
        combos = {(row["source"], row["data_mode"]) for row in monthly_rows}
        if len(combos) > 1:
            warnings.append(
                f"'{side.label}': historical records include multiple source/data-mode series. "
                "Select a source and data mode to compare a single series."
            )

    if matched_count == 0:
        warnings.append(f"'{side.label}': no records matched the selected filters and date range.")
    elif excluded_count:
        warnings.append(
            f"'{side.label}': {excluded_count} matched records were excluded because their location/model series-year did not have complete monthly and time-step coverage."
        )
        if not monthly_rows:
            warnings.append(f"'{side.label}': no complete series-years remain for the selected period.")
    if monthly_rows and summary["used_count"] < 12:
        warnings.append(
            f"'{side.label}': only {summary['used_count']} records were used; this is a small sample for a climate comparison."
        )
    elif monthly_rows and len(series) < 3:
        warnings.append(
            f"'{side.label}': only {len(series)} complete year(s) contribute to the comparison; interpret the period average cautiously."
        )

    geography = _geography_reference(side)
    result = {
        "label": side.label,
        "source": side.source,
        "geography": geography,
        # Kept for clients that still read the original governorate field.
        "governorate": geography if side.geography_type == "governorate" else None,
        "geography_type": side.geography_type,
        "geography_code": side.geography_code,
        "start_year": side.start_year,
        "end_year": side.end_year,
        "month": side.month,
        "scenario_family": side.scenario_family,
        "scenario": side.scenario,
        "model_name": side.model_name,
        "ensemble_member": side.ensemble_member,
        "temporal_resolution": side.temporal_resolution,
        "aggregation": aggregation,
        "data_source": side.data_source if side.source == "historical" else side.future_source,
        "data_mode": side.data_mode,
        "data_quality": side.data_quality,
        "method": side.method,
        "day": side.day,
        "hour": side.hour,
        **summary,
        "series": series,
        "climatology": _climatology_from_buckets(monthly_rows, side),
        "trend_per_decade": trend_per_decade(series, side.month),
    }
    if ensemble:
        result["ensemble"] = ensemble
    return result, warnings


def summarize_location_values(side, qs, identity_fields, aggregation):
    """Add per-location averages for the comparison map."""
    if side.geography_type not in ("governorate", "protected_area"):
        return []

    if side.source == "future":
        location_field = "geography_code"
        location_model = Governorate if side.geography_type == "governorate" else ProtectedArea
    elif side.geography_type == "protected_area":
        location_field = "protected_area__code"
        location_model = ProtectedArea
    else:
        location_field = "governorate__code"
        location_model = Governorate
    selected_identity = list(dict.fromkeys(identity_fields))
    rows = _bucket_rows(qs, ["year", "month", *selected_identity], aggregation)
    rows_by_location = defaultdict(list)
    for row in rows:
        code = row.get(location_field)
        if code:
            rows_by_location[code].append(row)

    names = {
        row["code"]: row
        for row in location_model.objects.filter(code__in=rows_by_location).values(
            "code", "name_ar", "name_en"
        )
    }
    values = []
    for code, location_rows in sorted(rows_by_location.items()):
        summary, _ = summarize_side(
            side,
            qs.none(),
            identity_fields,
            aggregation,
            monthly_bucket_rows=location_rows,
        )
        if summary["average"] is None:
            continue
        name = names.get(code, {})
        values.append({
            "code": code,
            "name_ar": name.get("name_ar") or code,
            "name_en": name.get("name_en") or code,
            "geography_type": side.geography_type,
            "average": summary["average"],
        })
    return values


def compare_to_baseline(base, other, allow_pct):
    base_average, other_average = base["average"], other["average"]
    difference = percentage = None
    if base_average is not None and other_average is not None:
        difference = round(other_average - base_average, 6)
        if allow_pct and base_average != 0:
            percentage = round(difference / abs(base_average) * 100, 2)

    difference_range = None
    ensemble = other.get("ensemble")
    if base_average is not None and ensemble and ensemble["model_count"] > 1:
        difference_range = {
            "min": round(ensemble["min"] - base_average, 6),
            "max": round(ensemble["max"] - base_average, 6),
        }

    climatology_difference = [
        round(other_value - base_value, 6) if other_value is not None and base_value is not None else None
        for base_value, other_value in zip(base["climatology"], other["climatology"])
    ]
    return {
        "difference": difference,
        "percentage_change": percentage,
        "difference_range": difference_range,
        "climatology_difference": climatology_difference,
    }


def run_comparison(payload):
    if not isinstance(payload, dict):
        raise ComparisonError("Request body must be a JSON object.")

    variable_code = payload.get("variable", "tmp")
    try:
        variable = ClimateVariable.objects.get(code=variable_code)
    except ClimateVariable.DoesNotExist:
        raise ComparisonError(f"Variable '{variable_code}' was not found.", status=404)

    aggregation = payload.get("aggregation", "average")
    if aggregation not in ("average", "annual_total"):
        raise ComparisonError("'aggregation' must be 'average' or 'annual_total'.")

    defaults = {
        "month": _parse_month(payload.get("month")),
        "governorate": _optional_text(payload.get("governorate")),
        "years": payload.get("years"),
    }
    sides = parse_sides(payload.get("sides"), defaults)
    allow_pct = percentage_allowed(variable)

    summaries, warnings = [], []
    for side in sides:
        qs, identity_fields = get_side_queryset(side, variable)
        summary, side_warnings = summarize_side(side, qs, identity_fields, aggregation)
        if side.geography_type in ("governorate", "protected_area"):
            summary["location_values"] = summarize_location_values(
                side, qs, identity_fields, aggregation
            )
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
        "aggregation": aggregation,
        "percentage_change_available": allow_pct,
        "baseline_index": 0,
        "sides": summaries,
    }
    if not allow_pct:
        response["notes"] = ["percentage_change is disabled for temperature; use difference (absolute)."]
    if aggregation == "annual_total":
        response.setdefault("notes", []).append(
            "Annual total sums each selected record within a year, then averages those yearly totals across the selected period. Use it for accumulated variables such as precipitation."
        )
        if len({side.month for side in sides}) > 1:
            response["notes"].append(
                "The sides use different month scopes. A selected-month total is a monthly total, while an all-months total is an annual total."
            )
        if not allow_pct:
            response["notes"].append("Annual totals are generally not meaningful for temperature; use average value for this variable.")
    resolutions = {
        side["temporal_resolution"] if side["source"] == "future" else "monthly"
        for side in summaries
    }
    if len(resolutions) > 1:
        response.setdefault("notes", []).append(
            "The sides use different time resolutions. Each side is summarized at its stored time step, so direct differences need extra care."
        )
    geography_types = {side.geography_type for side in sides}
    if len(geography_types) > 1:
        response.setdefault("notes", []).append(
            "The sides use different geography types; their spatial units may not be directly comparable."
        )
    historical_streams = {
        (side.data_source, side.data_mode)
        for side in sides
        if side.source == "historical"
    }
    if len(historical_streams) > 1:
        response.setdefault("notes", []).append(
            "Historical sides use different data sources or modes; differences may reflect source processing as well as climate."
        )
    if warnings:
        response["warnings"] = warnings
    return response


def comparison_options():
    """Return catalog-backed combinations and the available geography lists."""
    variables = {item.id: item.code for item in ClimateVariable.objects.all()}

    future_rows = FutureClimateAvailability.objects.values(
        "variable_id", "scenario_family", "scenario", "model_name", "ensemble_member",
        "temporal_resolution", "geography_type",
    ).annotate(row_count=Sum("row_count"))
    future_combinations = [
        {"variable": variables.get(row["variable_id"]), **{key: value for key, value in row.items() if key != "variable_id"}}
        for row in future_rows.order_by(
            "variable_id", "scenario_family", "scenario", "model_name", "ensemble_member",
            "temporal_resolution", "geography_type",
        )
    ]

    historical_rows = HistoricalClimateAvailability.objects.values(
        "dataset", "variable_id", "source", "data_mode",
    ).annotate(row_count=Sum("row_count"))
    historical_combinations = [
        {"variable": variables.get(row["variable_id"]), **{key: value for key, value in row.items() if key != "variable_id"}}
        for row in historical_rows.order_by("variable_id", "dataset", "source", "data_mode")
    ]

    future_geography_types = list(
        FutureClimateAvailability.objects.order_by()
        .values_list("geography_type", flat=True).distinct().order_by("geography_type")
    )
    historical_geographies = [
        {"geography_type": "governorate", "geography_code": row["code"], "name_ar": row["name_ar"], "name_en": row["name_en"]}
        for row in Governorate.objects.order_by("name_en").values("code", "name_ar", "name_en")
    ] + [
        {"geography_type": "protected_area", "geography_code": row["code"], "name_ar": row["name_ar"], "name_en": row["name_en"]}
        for row in ProtectedArea.objects.order_by("name_en").values("code", "name_ar", "name_en")
    ]

    return {
        "future_combinations": future_combinations,
        "historical_combinations": historical_combinations,
        "future_geography_types": future_geography_types,
        "historical_geographies": historical_geographies,
        "future_governorate_codes": [],
        "unmatched_future_codes": [],
        "governorates_without_future_data": [],
    }


def comparison_geographies(params):
    """Return locations that have records for the selected comparison side."""
    source = _optional_text(params.get("source"))
    if source not in ("historical", "future"):
        raise ComparisonError("'source' must be 'historical' or 'future'.")

    variable_code = _optional_text(params.get("variable"))
    if not variable_code:
        raise ComparisonError("'variable' is required.")
    try:
        variable = ClimateVariable.objects.get(code=variable_code)
    except ClimateVariable.DoesNotExist:
        raise ComparisonError(f"Variable '{variable_code}' was not found.", status=404)

    geography_type = _optional_text(params.get("geography_type"))
    if source == "historical" and geography_type not in HISTORICAL_GEOGRAPHIES:
        raise ComparisonError(
            f"Historical geography_type must be one of {sorted(HISTORICAL_GEOGRAPHIES)}."
        )

    start_year = end_year = None
    try:
        if params.get("start_year") not in (None, ""):
            start_year = int(params.get("start_year"))
        if params.get("end_year") not in (None, ""):
            end_year = int(params.get("end_year"))
    except (TypeError, ValueError):
        raise ComparisonError("'start_year' and 'end_year' must be integers.")
    if start_year is not None and end_year is not None and start_year > end_year:
        raise ComparisonError("'start_year' cannot be greater than 'end_year'.")

    month = _parse_month(params.get("month"))
    selected_geography_code = _optional_text(params.get("geography_code"))
    available_years = []
    available_months = []
    available_days = []
    available_hours = []
    if source == "historical":
        if geography_type == "protected_area":
            qs = ProtectedAreaClimateObservation.objects.filter(variable=variable)
            data_source = _optional_text(params.get("data_source"))
            data_mode = _optional_text(params.get("data_mode"))
            if data_source:
                qs = qs.filter(source=data_source)
            if data_mode:
                qs = qs.filter(data_mode=data_mode)
            year_qs = qs.filter(protected_area__code=selected_geography_code) if selected_geography_code else qs
            if month != "all":
                year_qs = year_qs.filter(month=int(month))
            available_years = list(year_qs.values_list("year", flat=True).distinct().order_by("year"))
            if start_year is not None:
                qs = qs.filter(year__gte=start_year)
            if end_year is not None:
                qs = qs.filter(year__lte=end_year)
            month_qs = qs.filter(protected_area__code=selected_geography_code) if selected_geography_code else qs
            available_months = list(month_qs.values_list("month", flat=True).distinct().order_by("month"))
            if month != "all":
                qs = qs.filter(month=int(month))
            rows = qs.values(
                "protected_area__code", "protected_area__name_ar", "protected_area__name_en"
            ).annotate(record_count=Count("id")).order_by("protected_area__name_en")
            geographies = [
                {
                    "geography_type": geography_type,
                    "geography_code": row["protected_area__code"],
                    "name_ar": row["protected_area__name_ar"],
                    "name_en": row["protected_area__name_en"],
                    "record_count": row["record_count"],
                }
                for row in rows
            ]
        else:
            qs = ClimateObservation.objects.filter(variable=variable)
            data_source = _optional_text(params.get("data_source"))
            data_mode = _optional_text(params.get("data_mode"))
            if data_source:
                qs = qs.filter(source=data_source)
            if data_mode:
                qs = qs.filter(data_mode=data_mode)
            year_qs = qs.filter(governorate__code=selected_geography_code) if selected_geography_code else qs
            if month != "all":
                year_qs = year_qs.filter(month=int(month))
            available_years = list(year_qs.values_list("year", flat=True).distinct().order_by("year"))
            if start_year is not None:
                qs = qs.filter(year__gte=start_year)
            if end_year is not None:
                qs = qs.filter(year__lte=end_year)
            month_qs = qs.filter(governorate__code=selected_geography_code) if selected_geography_code else qs
            available_months = list(month_qs.values_list("month", flat=True).distinct().order_by("month"))
            if month != "all":
                qs = qs.filter(month=int(month))
            rows = qs.values(
                "governorate__code", "governorate__name_ar", "governorate__name_en"
            ).annotate(record_count=Count("id")).order_by("governorate__name_en")
            geographies = [
                {
                    "geography_type": geography_type,
                    "geography_code": row["governorate__code"],
                    "name_ar": row["governorate__name_ar"],
                    "name_en": row["governorate__name_en"],
                    "record_count": row["record_count"],
                }
                for row in rows
            ]
    else:
        qs = FutureClimateObservation.objects.filter(variable=variable)
        filters = {
            "geography_type": geography_type,
            "scenario_family": _optional_text(params.get("scenario_family")),
            "scenario": _optional_text(params.get("scenario")),
            "model_name": _optional_text(params.get("model_name")),
            "ensemble_member": _optional_text(params.get("ensemble_member")),
            "temporal_resolution": _optional_text(params.get("temporal_resolution")),
            "source": _optional_text(params.get("future_source")),
            "data_quality": _optional_text(params.get("data_quality")),
            "method": _optional_text(params.get("method")),
        }
        for field, value in filters.items():
            if value:
                qs = qs.filter(**{field: value})
        time_filters = {}
        for field in ("day", "hour"):
            value = params.get(field)
            if value not in (None, ""):
                try:
                    time_filters[field] = int(value)
                except (TypeError, ValueError):
                    raise ComparisonError(f"'{field}' must be an integer.")

        year_qs = qs.filter(geography_code=selected_geography_code) if selected_geography_code else qs
        if month != "all":
            year_qs = year_qs.filter(month=int(month))
        for field, value in time_filters.items():
            year_qs = year_qs.filter(**{field: value})
        available_years = list(year_qs.values_list("year", flat=True).distinct().order_by("year"))
        if start_year is not None:
            qs = qs.filter(year__gte=start_year)
        if end_year is not None:
            qs = qs.filter(year__lte=end_year)

        option_qs = qs.filter(geography_code=selected_geography_code) if selected_geography_code else qs
        month_options_qs = option_qs
        for field, value in time_filters.items():
            month_options_qs = month_options_qs.filter(**{field: value})
        available_months = list(month_options_qs.values_list("month", flat=True).distinct().order_by("month"))
        if month != "all":
            option_qs = option_qs.filter(month=int(month))
        if "hour" in time_filters:
            option_qs = option_qs.filter(hour=time_filters["hour"])
        available_days = list(
            option_qs.exclude(day__isnull=True)
            .values_list("day", flat=True).distinct().order_by("day")
        )

        hour_options_qs = option_qs
        if "day" in time_filters:
            hour_options_qs = hour_options_qs.filter(day=time_filters["day"])
        available_hours = list(
            hour_options_qs.exclude(hour__isnull=True)
            .values_list("hour", flat=True).distinct().order_by("hour")
        )

        if month != "all":
            qs = qs.filter(month=int(month))
        for field, value in time_filters.items():
            qs = qs.filter(**{field: value})
        rows = qs.values(
            "geography_type", "geography_code", "geography_name_ar", "geography_name_en"
        ).annotate(record_count=Count("id")).order_by("geography_name_en", "geography_code")
        geographies = [
            {
                "geography_type": row["geography_type"],
                "geography_code": row["geography_code"],
                "name_ar": row["geography_name_ar"],
                "name_en": row["geography_name_en"],
                "record_count": row["record_count"],
            }
            for row in rows
        ]

    return {
        "geographies": geographies,
        "available_years": available_years,
        "available_months": available_months,
        "available_days": available_days,
        "available_hours": available_hours,
    }
