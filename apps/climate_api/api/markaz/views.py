"""
Read-only JSON API for markaz-level climate data.

Plain Django views (they work the same whether the project uses DRF) and the same
conventions as the rest of the API: GET only, errors as {"error": "..."}.
"""
import json
from django.apps import apps
from django.contrib.gis.db.models import MultiPolygonField
from django.contrib.gis.db.models.functions import AsGeoJSON
from django.contrib.gis.geos import Point
from django.db.models import Avg, Count, Func, Max, Value
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from apps.climate_api.models.markaz import Markaz, MarkazFutureClimateObservation, MarkazClimateObservation
from .conf import VARIABLE_MODEL

class SimplifyPreserveTopology(Func):
    """PostGIS ST_SimplifyPreserveTopology — smaller geometries for maps."""
    function = "ST_SimplifyPreserveTopology"

    def __init__(self, geom, tolerance):
        super().__init__(geom, Value(float(tolerance)), output_field=MultiPolygonField(srid=4326))

class BadRequest(Exception):
    pass

def _error(message, status=400):
    return JsonResponse({"error": message}, status=status)

def _int(request, name, default=None):
    raw = request.GET.get(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except ValueError:
        raise BadRequest(f"'{name}' must be an integer") from None

def _float(request, name, default=None):
    raw = request.GET.get(name)
    if raw in (None, ""):
        return default
    try:
        return float(raw)
    except ValueError:
        raise BadRequest(f"'{name}' must be a number") from None

def _variable(code):
    Variable = apps.get_model(VARIABLE_MODEL)
    variable = Variable.objects.filter(code__iexact=code).first()
    if variable is None:
        raise BadRequest(f"Unknown variable '{code}'")
    return variable

def api(view):
    """GET only + turn BadRequest into a 400."""

    @require_GET
    def wrapper(request, *a, **kw):
        try:
            return view(request, *a, **kw)
        except BadRequest as exc:
            return _error(str(exc))

    wrapper.__name__ = view.__name__
    return wrapper

def _markaz_base(m):
    return {
        "code": m.code,
        "name_ar": m.name_ar,
        "name_en": m.name_en or m.name_ar,  # falls back like the other endpoints
        "governorate": m.governorate.code,
        "lat": m.centroid.y,
        "lon": m.centroid.x,
    }

def _markaz_queryset(request):
    qs = Markaz.objects.select_related("governorate")
    if request.GET.get("governorate"):
        qs = qs.filter(governorate__code__in=request.GET["governorate"].split(","))
    return qs

def _latest_period(qs):
    """(year, month) of the most recent data in a queryset, or (None, None)."""
    latest = qs.order_by("-year", "-month").values_list("year", "month").first()
    return latest or (None, None)

def _primary_source(qs, fields):
    """If rows come from several sources/modes, keep the biggest one so each markaz appears once."""
    combos = list(qs.values(*fields).annotate(n=Count("id")).order_by("-n"))
    if len(combos) > 1:
        top = {f: combos[0][f] for f in fields}
        qs = qs.filter(**top)
    return qs

# --------------------------------------------------------------------------- markaz

@api
def markaz_list(request):
    """GET /markaz/?governorate=cairo"""
    return JsonResponse(
        [
            {**_markaz_base(m), "governorate_name_ar": m.governorate.name_ar, "area_km2": m.area_km2}
            for m in _markaz_queryset(request)
        ],
        safe=False,
    )


@api
def markaz_geojson(request):
    """GET /markaz/geojson/?governorate=cairo&simplify=0.001  (tolerance in degrees; ~0.001 = 100 m)"""
    tolerance = _float(request, "simplify", 0.001)
    qs = _markaz_queryset(request).annotate(gj=AsGeoJSON(SimplifyPreserveTopology("geom", tolerance), precision=4))
    features = [
        {
            "type": "Feature",
            "properties": {**_markaz_base(m), "area_km2": m.area_km2},
            "geometry": json.loads(m.gj),
        }
        for m in qs
    ]
    return JsonResponse({"type": "FeatureCollection", "features": features})


@api
def markaz_lookup(request):
    """GET /markaz/lookup/?lat=29.96&lon=31.25[&year=2024&month=7]
    Which markaz contains this point, and its climate values (latest month unless given)."""
    lat, lon = _float(request, "lat"), _float(request, "lon")
    if lat is None or lon is None:
        raise BadRequest("'lat' and 'lon' are required")
    m = Markaz.objects.select_related("governorate").filter(geom__contains=Point(lon, lat, srid=4326)).first()
    if m is None:
        return _error("No markaz contains this point", 404)

    obs = MarkazClimateObservation.objects.filter(markaz=m)
    year, month = _int(request, "year"), _int(request, "month")
    if year is None or month is None:
        year, month = _latest_period(obs)
    climate = []
    if year is not None:
        for o in _primary_source(obs.filter(year=year, month=month), ["source", "data_mode"]).select_related(
                "variable"):
            climate.append({
                "variable": o.variable.code, "name_ar": o.variable.name_ar, "name_en": o.variable.name_en,
                "value": o.value, "unit": o.variable.unit, "year": o.year, "month": o.month,
                "method": o.method, "cells": o.cells, "coverage": o.coverage,
            })
    return JsonResponse(
        {"markaz": {**_markaz_base(m), "governorate_name_ar": m.governorate.name_ar, "area_km2": m.area_km2},
         "climate": climate})


# --------------------------------------------------------------------------- climate


@api
def markaz_climate_map(request):
    """GET /markaz-climate-map/?variable=pre&year=2024&month=7&governorate=cairo
    One value per markaz (historical). Year/month default to the latest available."""
    variable = _variable(request.GET.get("variable", "tmp"))
    qs = MarkazClimateObservation.objects.filter(variable=variable)
    if request.GET.get("source"):
        qs = qs.filter(source=request.GET["source"])
    year, month = _int(request, "year"), _int(request, "month")
    if year is None or month is None:
        ly, lm = _latest_period(qs)
        year, month = year or ly, month or lm
    if year is None:
        return JsonResponse([], safe=False)

    qs = _primary_source(qs.filter(year=year, month=month), ["source", "data_mode"])
    if request.GET.get("governorate"):
        qs = qs.filter(markaz__governorate__code__in=request.GET["governorate"].split(","))
    qs = qs.select_related("markaz__governorate")
    return JsonResponse(
        [
            {**_markaz_base(o.markaz), "variable": variable.code, "value": o.value, "unit": variable.unit,
             "year": o.year, "month": o.month, "source": o.source, "method": o.method, "cells": o.cells,
             "coverage": o.coverage}
            for o in qs
        ],
        safe=False,
    )


@api
def markaz_future_climate_map(request):
    """GET /markaz-future-climate-map/?variable=pre&scenario=SSP2-4.5&year=2050&month=7[&model_name=...]
    One value per markaz. Without model_name the models are averaged (ensemble mean)."""
    variable = _variable(request.GET.get("variable", "tmp"))
    qs = MarkazFutureClimateObservation.objects.filter(variable=variable)
    scenario = request.GET.get("scenario") or qs.order_by("scenario").values_list("scenario", flat=True).first()
    if scenario is None:
        return JsonResponse([], safe=False)
    qs = qs.filter(scenario=scenario)
    if request.GET.get("model_name"):
        qs = qs.filter(model_name=request.GET["model_name"])

    year, month = _int(request, "year"), _int(request, "month")
    if year is None:
        year = qs.order_by("year").values_list("year", flat=True).first()
    if month is None:
        month = qs.filter(year=year).order_by("month").values_list("month", flat=True).first()
    qs = qs.filter(year=year, month=month)
    if request.GET.get("governorate"):
        qs = qs.filter(markaz__governorate__code__in=request.GET["governorate"].split(","))

    rows = list(
        qs.values("markaz_id").annotate(
            value=Avg("value"), cells=Max("cells"), coverage=Avg("coverage"),
            models=Count("model_name", distinct=True), family=Max("scenario_family"),
        )
    )
    markaz = Markaz.objects.select_related("governorate").in_bulk([r["markaz_id"] for r in rows])
    return JsonResponse(
        [
            {**_markaz_base(markaz[r["markaz_id"]]), "variable": variable.code, "value": r["value"],
             "unit": variable.unit,
             "scenario_family": r["family"], "scenario": scenario, "year": year, "month": month,
             "model_count": r["models"], "cells": r["cells"], "coverage": round(r["coverage"], 4)}
            for r in rows
        ],
        safe=False,
    )


@api
def markaz_climate_period_map(request):
    """Return one mean monthly climate value per markaz over an inclusive year range.

    GET /markaz-climate-period-map/?dataset=historical&variable=tmp&year_from=1991&year_to=2020&governorate=cairo
    For future data, include scenario=SSP2-4.5. Model values are averaged within
    each markaz/month before the monthly means are averaged across the period.
    """
    dataset = request.GET.get("dataset", "").strip().lower()
    if dataset not in {"historical", "future"}:
        raise BadRequest("'dataset' must be 'historical' or 'future'")

    variable_code = request.GET.get("variable", "").strip()
    if not variable_code:
        raise BadRequest("'variable' is required")
    variable = _variable(variable_code)
    year_from, year_to = _int(request, "year_from"), _int(request, "year_to")
    if year_from is None or year_to is None:
        raise BadRequest("'year_from' and 'year_to' are required")
    if year_from > year_to:
        raise BadRequest("'year_from' cannot be greater than 'year_to'")

    governorate = request.GET.get("governorate", "").strip()
    governorate_codes = [code for code in governorate.split(",") if code]

    if dataset == "historical":
        qs = MarkazClimateObservation.objects.filter(
            variable=variable, year__gte=year_from, year__lte=year_to,
        )
        if governorate_codes:
            qs = qs.filter(markaz__governorate__code__in=governorate_codes)
        qs = _primary_source(qs, ["source", "data_mode"])
        rows = list(qs.values("markaz_id").annotate(
            value=Avg("value"), coverage=Avg("coverage"), month_count=Count("id"),
            cells=Max("cells"),
        ))
        scenario = None
    else:
        scenario = request.GET.get("scenario", "").strip()
        if not scenario:
            raise BadRequest("'scenario' is required for future data")
        qs = MarkazFutureClimateObservation.objects.filter(
            variable=variable, scenario=scenario, year__gte=year_from, year__lte=year_to,
        )
        if governorate_codes:
            qs = qs.filter(markaz__governorate__code__in=governorate_codes)
        # Average ensemble members within each model first, then give each
        # model equal weight within a month and each available month equal
        # weight within the requested range.
        model_month_rows = qs.values("markaz_id", "year", "month", "model_name").annotate(
            value=Avg("value"), coverage=Avg("coverage"), cells=Max("cells"),
        ).order_by().iterator(chunk_size=5000)
        monthly = {}
        for row in model_month_rows:
            key = (row["markaz_id"], row["year"], row["month"])
            item = monthly.setdefault(key, {
                "value_sum": 0.0, "coverage_sum": 0.0, "model_count": 0, "cells": 0,
            })
            item["value_sum"] += row["value"]
            item["coverage_sum"] += row["coverage"]
            item["model_count"] += 1
            item["cells"] = max(item["cells"], row["cells"])

        accumulated = {}
        for (markaz_id, _year, _month), month in monthly.items():
            item = accumulated.setdefault(markaz_id, {
                "value_sum": 0.0, "coverage_sum": 0.0, "month_count": 0,
                "cells": 0, "model_count": 0,
            })
            item["value_sum"] += month["value_sum"] / month["model_count"]
            item["coverage_sum"] += month["coverage_sum"] / month["model_count"]
            item["month_count"] += 1
            item["cells"] = max(item["cells"], month["cells"])
            item["model_count"] = max(item["model_count"], month["model_count"])
        rows = [
            {"markaz_id": markaz_id, "value": item["value_sum"] / item["month_count"],
             "coverage": item["coverage_sum"] / item["month_count"], "month_count": item["month_count"],
             "cells": item["cells"], "model_count": item["model_count"]}
            for markaz_id, item in accumulated.items()
        ]

    markaz_by_id = Markaz.objects.select_related("governorate").in_bulk(
        [row["markaz_id"] for row in rows]
    )
    return JsonResponse([
        {
            **_markaz_base(markaz_by_id[row["markaz_id"]]),
            "variable": variable.code,
            "value": row["value"],
            "unit": variable.unit,
            "year_from": year_from,
            "year_to": year_to,
            "dataset": dataset,
            "scenario": scenario,
            "month_count": row["month_count"],
            "cells": row["cells"],
            "coverage": round(row["coverage"], 4),
            **({"model_count": row["model_count"]} if dataset == "future" else {}),
        }
        for row in rows
    ], safe=False)


@api
def markaz_climate_series(request):
    """GET /markaz-climate/?markaz=cairo-maadi&variable=pre[&year_from=2000&year_to=2024&month=7]
    The time series of one variable for one markaz."""
    code, var_code = request.GET.get("markaz"), request.GET.get("variable")
    if not code or not var_code:
        raise BadRequest("'markaz' and 'variable' are required")
    m = Markaz.objects.select_related("governorate").filter(code=code).first()
    if m is None:
        return _error(f"Unknown markaz '{code}'", 404)
    variable = _variable(var_code)

    qs = MarkazClimateObservation.objects.filter(markaz=m, variable=variable)
    if (y := _int(request, "year_from")) is not None:
        qs = qs.filter(year__gte=y)
    if (y := _int(request, "year_to")) is not None:
        qs = qs.filter(year__lte=y)
    if (mo := _int(request, "month")) is not None:
        qs = qs.filter(month=mo)
    qs = _primary_source(qs, ["source", "data_mode"]).order_by("year", "month")
    return JsonResponse({
        "markaz": _markaz_base(m), "variable": variable.code, "unit": variable.unit,
        "series": [{"year": o.year, "month": o.month, "value": o.value, "cells": o.cells, "coverage": o.coverage} for o
                   in qs],
    })
