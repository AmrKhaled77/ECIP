"""Catalog-backed, selection-validated options for the Interactive Climate Map."""

from apps.climate_api.models import (
    ClimateVariable,
    FutureClimateAvailability,
    FutureClimateObservation,
    HistoricalClimateAvailability,
)


FUTURE_FIELDS = (
    ("scenario_family", "scenario_families", "scenario_family", str),
    ("scenario", "scenarios", "scenario", str),
    ("model_name", "models", "model_name", str),
    ("ensemble_member", "ensemble_members", "ensemble_member", str),
    ("temporal_resolution", "temporal_resolutions", "temporal_resolution", str),
    ("year", "years", "year", int),
    ("month", "months", "month", int),
    ("day", "days", None, int),
    ("hour", "hours", None, int),
)

HISTORICAL_FIELDS = (
    ("year", "years", "year", int),
    ("month", "months", "month", int),
)


class CascadeSelectionError(Exception):
    def __init__(self, code, field, message, **details):
        self.payload = {"code": code, "field": field, "message": message, **details}
        super().__init__(message)


def _int_selection(params, field):
    value = params.get(field)
    if value is None or value == "":
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise CascadeSelectionError(
            "invalid_selection", field, f"{field} must be an integer.", value=value
        )
    if str(parsed) != str(value).strip():
        raise CascadeSelectionError(
            "invalid_selection", field, f"{field} must be an integer.", value=value
        )
    return parsed


def _day_options(queryset):
    masks = queryset.exclude(days_mask__isnull=True).values_list("days_mask", flat=True)
    return sorted({day for mask in masks if mask is not None
                   for day in range(1, 32) if int(mask) & (1 << (day - 1))})


def _distinct_options(queryset, field):
    return list(queryset.values_list(field, flat=True).distinct().order_by(field))


def _variable_options(catalog, heat_only=False):
    variable_ids = list(catalog.values_list("variable_id", flat=True).distinct())
    variables = ClimateVariable.objects.filter(id__in=variable_ids)
    if heat_only:
        variables = variables.filter(code="tmx")
    return list(variables.order_by("code"))


def _selection_error(field, value, allowed):
    raise CascadeSelectionError(
        "invalid_selection", field,
        f"{field} is not available for the preceding selections.",
        value=value, allowed_values=allowed,
    )


def _future_hour_options(selected):
    filters = {
        "variable__code": selected["variable"],
        "scenario": selected["scenario"],
        "temporal_resolution": "hourly",
        "year": selected["year"],
        "month": selected["month"],
        "day": selected["day"],
    }
    for field in ("scenario_family", "model_name", "ensemble_member"):
        if field in selected:
            filters[field] = selected[field]
    if "geography_type" in selected:
        filters["geography_type"] = selected["geography_type"]
    return list(
        FutureClimateObservation.objects.filter(**filters)
        .exclude(hour__isnull=True)
        .values_list("hour", flat=True)
        .distinct()
        .order_by("hour")
    )


def _future_cascade(params, heat_only=False):
    catalog = FutureClimateAvailability.objects.all()
    geography_type = params.get("geography_type")
    if geography_type:
        catalog = catalog.filter(geography_type=geography_type)
    if heat_only:
        catalog = catalog.filter(temporal_resolution="daily")
    include_all_families = str(params.get("include_all_families", "")).lower() in ("1", "true", "yes")

    variables = _variable_options(catalog, heat_only=heat_only)
    variables_by_code = {item.code: item for item in variables}
    options = {
        "variables": [{
            "id": item.id, "code": item.code, "name_ar": item.name_ar,
            "name_en": item.name_en, "name_fr": item.name_fr or item.name_en,
            "unit": item.unit,
        } for item in variables],
        "scenario_families": [], "scenarios": [], "models": [],
        "ensemble_members": [], "temporal_resolutions": [], "years": [],
        "months": [], "days": [], "hours": [],
    }
    selected = {"geography_type": geography_type} if geography_type else {}
    raw_variable = params.get("variable")
    if heat_only and raw_variable in (None, ""):
        raw_variable = "tmx"
    elif raw_variable in (None, "") and len(variables) == 1:
        raw_variable = variables[0].code
    if raw_variable not in (None, ""):
        variable = variables_by_code.get(raw_variable)
        if variable is None:
            _selection_error("variable", raw_variable, sorted(variables_by_code))
        selected["variable"] = variable.code
        catalog = catalog.filter(variable_id=variable.id)
    if heat_only and "variable" in selected:
        selected["temporal_resolution"] = "daily"

    raw = {field: params.get(field) for field, _, _, _ in FUTURE_FIELDS}
    supplied = {}
    for field, _, _, converter in FUTURE_FIELDS:
        value = raw[field]
        if value not in (None, ""):
            supplied[field] = _int_selection(params, field) if converter is int else str(value)

    if heat_only:
        if raw_variable not in (None, "tmx"):
            _selection_error("variable", raw_variable, ["tmx"] if variables else [])
        if "temporal_resolution" in supplied and supplied["temporal_resolution"] != "daily":
            _selection_error("temporal_resolution", supplied["temporal_resolution"], ["daily"])
        supplied.pop("temporal_resolution", None)

    for field, option_key, db_field, _ in FUTURE_FIELDS:
        prerequisites = {
            "scenario_family": ("variable",),
            "scenario": ("variable",),
            "model_name": ("variable", "scenario"),
            "ensemble_member": ("variable", "scenario"),
            "temporal_resolution": ("variable", "scenario"),
            "year": ("variable", "scenario", "temporal_resolution"),
            "month": ("variable", "scenario", "temporal_resolution", "year"),
            "day": ("variable", "scenario", "temporal_resolution", "year", "month"),
            "hour": ("variable", "scenario", "temporal_resolution", "year", "month", "day"),
        }[field]

        required = [name for name in prerequisites if name not in selected]
        if field == "scenario" and "variable" in selected and "scenario_family" not in selected:
            families = _distinct_options(catalog, "scenario_family")
            if len(families) > 1 and not include_all_families:
                required = ["scenario_family"]
        if supplied.get("temporal_resolution") == "daily" and field == "hour":
            required = prerequisites
        elif supplied.get("temporal_resolution") != "hourly" and field == "hour":
            required = ["temporal_resolution"]

        if field == "scenario_family":
            values = _distinct_options(catalog, db_field) if "variable" in selected else []
        elif field == "scenario":
            values = _distinct_options(catalog, db_field) if not required else []
        elif field == "day":
            values = _day_options(catalog) if not required and selected.get("temporal_resolution") in ("daily", "hourly") else []
        elif field == "hour":
            values = _future_hour_options(selected) if not required and selected.get("temporal_resolution") == "hourly" else []
        else:
            values = _distinct_options(catalog, db_field) if not required else []

        if heat_only and field == "temporal_resolution":
            values = ["daily"] if values or "variable" not in selected else []
        if heat_only and field in ("day", "hour"):
            values = []

        options[option_key] = values
        if field not in supplied:
            if not required and len(values) == 1 and field not in ("model_name", "ensemble_member"):
                selected[field] = values[0]
                if db_field is not None:
                    catalog = catalog.filter(**{db_field: values[0]})
            continue
        if required:
            raise CascadeSelectionError(
                "missing_prerequisite", field,
                f"Select {', '.join(required)} before selecting {field}.",
                required=required,
            )
        value = supplied[field]
        if value not in values:
            _selection_error(field, value, values)
        selected[field] = value
        if db_field is not None:
            catalog = catalog.filter(**{db_field: value})

    if heat_only:
        selected["temporal_resolution"] = "daily"
        options["days"] = []
        options["hours"] = []

    return {"selected": selected, "options": options}


def _historical_cascade(params):
    catalog = HistoricalClimateAvailability.objects.filter(
        dataset__in=(
            HistoricalClimateAvailability.DATASET_GOVERNORATE,
            HistoricalClimateAvailability.DATASET_PROTECTED_AREA,
        )
    )
    geography_type = params.get("geography_type")
    if geography_type:
        if geography_type not in (
            HistoricalClimateAvailability.DATASET_GOVERNORATE,
            HistoricalClimateAvailability.DATASET_PROTECTED_AREA,
        ):
            _selection_error("geography_type", geography_type, [
                HistoricalClimateAvailability.DATASET_GOVERNORATE,
                HistoricalClimateAvailability.DATASET_PROTECTED_AREA,
            ])
        catalog = catalog.filter(dataset=geography_type)
    variables = _variable_options(catalog)
    variables_by_code = {item.code: item for item in variables}
    options = {
        "variables": [{
            "id": item.id, "code": item.code, "name_ar": item.name_ar,
            "name_en": item.name_en, "name_fr": item.name_fr or item.name_en,
            "unit": item.unit,
        } for item in variables],
        "scenario_families": [], "scenarios": [], "models": [],
        "ensemble_members": [], "temporal_resolutions": [], "years": [],
        "months": [], "days": [], "hours": [],
    }
    selected = {}
    raw_variable = params.get("variable")
    if raw_variable in (None, "") and len(variables) == 1:
        raw_variable = variables[0].code
    if raw_variable not in (None, ""):
        variable = variables_by_code.get(raw_variable)
        if variable is None:
            _selection_error("variable", raw_variable, sorted(variables_by_code))
        selected["variable"] = variable.code
        catalog = catalog.filter(variable_id=variable.id)

    for field, option_key, db_field, converter in HISTORICAL_FIELDS:
        prerequisites = ("variable",) if field == "year" else ("variable", "year")
        required = [name for name in prerequisites if name not in selected]
        values = _distinct_options(catalog, db_field) if not required else []
        options[option_key] = values
        raw_value = params.get(field)
        if raw_value in (None, ""):
            if not required and len(values) == 1:
                selected[field] = values[0]
                catalog = catalog.filter(**{db_field: values[0]})
            continue
        value = _int_selection(params, field) if converter is int else str(raw_value)
        if required:
            raise CascadeSelectionError(
                "missing_prerequisite", field,
                f"Select {', '.join(required)} before selecting {field}.",
                required=required,
            )
        if value not in values:
            _selection_error(field, value, values)
        selected[field] = value
        catalog = catalog.filter(**{db_field: value})

    return {"selected": selected, "options": options}


def climate_cascade_options(params, data_type=None):
    """Return catalog-backed options for historical, future, or heat map filters."""
    requested_type = data_type or params.get("data_type") or "future"
    if requested_type == "historical":
        return _historical_cascade(params)
    if requested_type == "future":
        return _future_cascade(params)
    if requested_type == "heat":
        return _future_cascade(params, heat_only=True)
    raise CascadeSelectionError(
        "invalid_selection", "data_type", "data_type must be historical, future, or heat.",
        value=requested_type, allowed_values=["historical", "future", "heat"],
    )
