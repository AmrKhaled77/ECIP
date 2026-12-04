"""Published risk layers with local coverage for one governorate and year."""

import json
import logging
import math
from collections import defaultdict

import rasterio
from rasterio.features import bounds

from django.http import JsonResponse
from django.urls import reverse
from rest_framework.decorators import api_view

from apps.climate_api.models.climate import Governorate
from apps.climate_api.models.markaz import Markaz
from apps.climate_api.models.risk import RiskGeotiffLayer, RiskGovernorateSummary, RiskMarkazSummary
from apps.climate_api.utils.helpers import json_error
from apps.climate_api.utils.risk.risk_helpers import layer_to_dict, resolve_managed_raster_path
from apps.climate_api.utils.risk.risk_validation import parse_layer_filters, parse_year

from .governorate_summaries import (
    SUMMARY_GENERATOR_VERSION,
    _find_geojson,
    _get_classes,
    _governorate_identity,
    governorate_raster_statistics,
)
from .markaz_summaries import read_markaz_statistics

logger = logging.getLogger(__name__)

RISK_FIELDS = ("pixel_count", "mean_value", "risk_class", "risk_label_ar", "risk_label_en", "risk_color")
GOVERNORATE_FIELDS = (*RISK_FIELDS, "min_value", "max_value", "median_value", "std_value")
MARKAZ_FIELDS = (*RISK_FIELDS, "markaz_code", "markaz_name_en", "markaz_name_ar", "governorate_code")


def _json_values(value):
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _json_values(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_values(item) for item in value]
    return value


def _read_governorate_statistics(layer, geometry):
    path, path_error = resolve_managed_raster_path(layer.raster_file_path)
    if path_error:
        return None

    try:
        with rasterio.open(path) as src:
            if src.crs is None or src.crs.to_epsg() != 4326:
                raise ValueError(f"Expected a WGS84 / EPSG:4326 raster. Found: {src.crs}")
            return governorate_raster_statistics(src, geometry, layer, _get_classes(layer))
    except (OSError, ValueError, rasterio.errors.RasterioError):
        logger.warning("Could not read coverage for risk layer %s", layer.pk, exc_info=True)
        return None


def _read_profile_markaz(layer, boundaries, cached, governorate_code):
    missing = [(markaz, geometry) for markaz, geometry in boundaries if markaz.code not in cached]
    if missing:
        path, path_error = resolve_managed_raster_path(layer.raster_file_path)
        if not path_error:
            try:
                for markaz, stats in read_markaz_statistics(layer, missing, path):
                    cached[markaz.code] = {
                        "markaz_code": markaz.code,
                        "markaz_name_en": markaz.name_en,
                        "markaz_name_ar": markaz.name_ar,
                        "governorate_code": governorate_code,
                        **stats,
                    }
            except (OSError, ValueError, rasterio.errors.RasterioError):
                logger.warning("Could not read Markaz coverage for risk layer %s", layer.pk, exc_info=True)
    return sorted(cached.values(), key=lambda row: (row["markaz_name_en"], row["markaz_code"]))


def _restore_preview_bounds(layer, raster):
    coordinates = raster["bounds"]
    if (isinstance(coordinates, list) and len(coordinates) == 4
            and all(isinstance(value, (int, float)) and math.isfinite(value) for value in coordinates)
            and coordinates[0] < coordinates[2] and coordinates[1] < coordinates[3]):
        return
    raster["leaflet_bounds"] = None
    path, error = resolve_managed_raster_path(layer.raster_file_path)
    if error:
        return
    try:
        with rasterio.open(path) as source:
            if source.crs and source.crs.to_epsg() == 4326:
                west, south, east, north = source.bounds
                raster["bounds"] = [west, south, east, north]
                raster["leaflet_bounds"] = [[south, west], [north, east]]
    except (OSError, rasterio.errors.RasterioError):
        logger.warning("Could not read raster bounds for layer %s", layer.pk, exc_info=True)


def _covered_layers(layers, code, geometry, *, first_per_year=False):
    cached = {
        summary.layer_id: summary for summary in RiskGovernorateSummary.objects.filter(
            layer__in=layers, governorate_code__iexact=code,
        ).order_by("updated_at", "pk")
    }
    covered_years = set()
    for layer in layers:
        if first_per_year and layer.year in covered_years:
            continue
        summary = cached.get(layer.pk)
        summary_is_current = summary is not None and (layer.updated_at is None or summary.updated_at >= layer.updated_at)
        stats = None
        if not summary_is_current or (summary.metadata_json or {}).get("generator_version") != SUMMARY_GENERATOR_VERSION:
            stats = _read_governorate_statistics(layer, geometry)
        if stats is None and summary_is_current:
            stats = {field: getattr(summary, field) for field in GOVERNORATE_FIELDS}
            stats["class_distribution"] = (summary.metadata_json or {}).get("class_distribution", [])
        if stats is None:
            yield layer, None
        elif stats["pixel_count"]:
            covered_years.add(layer.year)
            yield layer, stats


@api_view(["GET"])
def governorate_risk_profile(request, available_years=False):
    code = request.query_params.get("governorate", "").strip().lower()
    if available_years and not code:
        years = RiskGeotiffLayer.objects.filter(is_active=True).order_by("year").values_list("year", flat=True).distinct()
        return JsonResponse({"ok": True, "years": list(years)})
    if not code:
        return json_error("governorate is required.")

    try:
        filters = parse_layer_filters(request)
    except ValueError as exc:
        return json_error(str(exc))
    year = parse_year(filters.get("year"))
    if not available_years and year is None:
        return json_error("year is required and must be an integer between 1901 and 2100.")

    governorates = {row.code.lower(): row for row in Governorate.objects.exclude(code__iexact="all_egypt")}
    governorate = governorates.get(code)
    if governorate is None:
        return json_error("Governorate not found.", status=404)

    try:
        with _find_geojson().open(encoding="utf-8-sig") as file:
            features = json.load(file).get("features", [])
    except (OSError, ValueError):
        logger.exception("Could not load governorate boundaries")
        return json_error("Governorate boundaries are unavailable.", status=503)

    geometry = next((
        feature["geometry"] for feature in features
        if feature.get("geometry") and _governorate_identity(feature, governorates)[0].lower() == code
    ), None)
    if geometry is None:
        return json_error("Governorate boundary not found.", status=404)

    if available_years:
        layers = RiskGeotiffLayer.objects.filter(is_active=True, **filters).order_by("year", "pk")
        years = [layer.year for layer, stats in _covered_layers(layers, code, geometry, first_per_year=True) if stats is not None]
        return JsonResponse({"ok": True, "years": years})

    layers = RiskGeotiffLayer.objects.filter(is_active=True, **filters).order_by(
        "sector_name_en", "subsector_name_en", "hazard_name_en", "scenario", "pk",
    )
    risks = []
    matching_layers = {}
    unavailable_layer_count = 0
    for layer, stats in _covered_layers(layers, code, geometry):
        if stats is None:
            unavailable_layer_count += 1
            continue
        raster = layer_to_dict(layer, request=request)
        _restore_preview_bounds(layer, raster)
        raster.pop("raster_path", None)
        raster.pop("metadata", None)
        raster["preview_url"] = request.build_absolute_uri(reverse("risk-raster-preview", args=[layer.pk]))
        raster["geotiff_url"] = request.build_absolute_uri(
            reverse("export-risk-layer-download", args=[layer.pk]),
        ) if raster["raster_file_exists"] else None

        risks.append({
            "layer": raster,
            "summary": {
                "governorate_code": governorate.code,
                "governorate_name_en": governorate.name_en,
                "governorate_name_ar": governorate.name_ar,
                **stats,
            },
        })
        matching_layers[layer.pk] = layer

    markaz_by_layer = defaultdict(dict)
    for row in RiskMarkazSummary.objects.filter(
        layer_id__in=matching_layers, governorate_code__iexact=code,
    ):
        updated_at = matching_layers[row.layer_id].updated_at
        if updated_at is None or row.updated_at >= updated_at:
            markaz_by_layer[row.layer_id][row.markaz_code] = {field: getattr(row, field) for field in MARKAZ_FIELDS}

    if risks:
        boundaries = [
            (markaz, json.loads(markaz.geom.geojson))
            for markaz in Markaz.objects.filter(governorate=governorate)
        ]
        for risk in risks:
            layer_id = risk["layer"]["id"]
            risk["markaz_summaries"] = _read_profile_markaz(
                matching_layers[layer_id], boundaries, markaz_by_layer[layer_id], governorate.code,
            )

    return JsonResponse(_json_values({
        "ok": True,
        "governorate": {
            "code": governorate.code,
            "name_en": governorate.name_en,
            "name_ar": governorate.name_ar,
            "name_fr": governorate.name_fr,
            "geometry": geometry,
            "bounds": bounds(geometry),
        },
        "year": year,
        "count": len(risks),
        "unavailable_layer_count": unavailable_layer_count,
        "risks": risks,
    }), json_dumps_params={"ensure_ascii": False, "allow_nan": False})
