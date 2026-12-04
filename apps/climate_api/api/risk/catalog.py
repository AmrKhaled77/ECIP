"""Risk layer catalog — list and retrieve GeoTIFF layers."""

import logging

from django.conf import settings
from django.db.models import Count
from django.http import HttpResponse, JsonResponse
from rest_framework.decorators import api_view

from apps.climate_api.models.markaz import Markaz
from apps.climate_api.models.risk import RiskGeotiffLayer, RiskMarkazSummary, SectorRiskCategory
from apps.climate_api.utils.helpers import auth_user, json_error
from apps.climate_api.utils.risk.risk_helpers import (
    resolve_managed_raster_path,
    catalog_layer_to_dict,
    layer_to_dict,
    list_layers_payload,
)
from apps.climate_api.utils.risk.risk_validation import (
    parse_layer_filters,
    parse_limit
)
from rest_framework.decorators import api_view
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status

from .governorate_summaries import ensure_governorate_summaries
from .markaz_summaries import ensure_markaz_summaries
from ...models.risk import RiskGeotiffLayer, RiskGovernorateSummary


logger = logging.getLogger(__name__)



LAYER_FILTERS = (
    ("sector", "sector_code"),
    ("subsector", "subsector_code"),
    ("hazard", "hazard_code"),
    ("scenario", "scenario"),
    ("year", "year"),
)
ACTIVE_FILTER_VALUES = {
    "true": True,
    "1": True,
    "yes": True,
    "false": False,
    "0": False,
    "no": False,
}


TRUTHY = {"1", "true", "yes", "on", "y"}


def parse_bool(value, default=False):
    """Accepts 1/true/yes/on/y (case-insensitive); anything else is False."""
    if value is None:
        return default
    return str(value).strip().lower() in TRUTHY



@api_view(["GET"])
def risk_raster_layers(request):
    try:
        filters = parse_layer_filters(request)
        limit = parse_limit(request, default=100, maximum=500)
    except ValueError as exc:
        return json_error(str(exc))

    include_inactive = parse_bool(request.query_params.get("include_inactive"))

    qs = RiskGeotiffLayer.objects.filter(**filters).defer("transform_json", "created_at")

    # Default: active layers only. Skip this if the caller asked for
    # inactive layers or already filtered on is_active explicitly.
    if not include_inactive and "is_active" not in filters:
        qs = qs.filter(is_active=True)

    return JsonResponse(
        list_layers_payload(
            qs,
            limit,
            lambda layer: layer_to_dict(layer, request=request),
        ),
        json_dumps_params={"ensure_ascii": False},
    )
@api_view(["GET"])
def risk_raster_layer_detail(request, layer_id):
    try:
        layer = RiskGeotiffLayer.objects.get(id=layer_id)
    except RiskGeotiffLayer.DoesNotExist:
        return json_error("Layer not found.", status=404)

    return JsonResponse(
        {"ok": True, "layer": layer_to_dict(layer, request=request)},
        json_dumps_params={"ensure_ascii": False},
    )


@api_view(["GET"])
def risk_raster_preview_png(request, layer_id):
    try:
        layer = RiskGeotiffLayer.objects.get(id=layer_id)
    except RiskGeotiffLayer.DoesNotExist:
        return json_error("Layer not found not match id {0}.".format(layer_id), status=404)

    raster_path, path_error = resolve_managed_raster_path(layer.raster_file_path)
    if path_error:
        return json_error("Raster file not found. wrong path: {0}".format(layer.raster_file_path), status=404, layer_id=layer.id)

    try:
        import io
        import numpy as np
        import rasterio
        from rasterio.enums import Resampling
        from PIL import Image
    except Exception:
        return json_error("Raster preview dependencies are missing.", status=500)

    try:
        with rasterio.open(raster_path) as src:
            max_side = 4096 if request.query_params.get("pixel_detail") == "true" else 1800
            scale = min(1.0, max_side / max(src.width, src.height))
            out_width = max(1, int(round(src.width * scale)))
            out_height = max(1, int(round(src.height * scale)))

            raw_arr = src.read(
                1,
                out_shape=(out_height, out_width),
                masked=True,
                resampling=Resampling.nearest,
            ).astype("float64")

        raw_values = np.asarray(raw_arr.filled(np.nan), dtype="float64")
        mask = np.ma.getmaskarray(raw_arr) | ~np.isfinite(raw_values)
        if layer.nodata_value is not None and np.isfinite(float(layer.nodata_value)):
            mask |= raw_values == float(layer.nodata_value)
        arr = np.ma.array(raw_values * float(layer.value_scale or 1.0), mask=mask)
        valid = arr.compressed()

        if valid.size == 0:
            return json_error(
                "Raster contains no valid values.", status=400, layer_id=layer.id
            )

        try:
            vmin = float(request.query_params.get("vmin", layer.scaled_min)) if request.query_params.get("vmin", layer.scaled_min) is not None else None
            vmax = float(request.query_params.get("vmax", layer.scaled_max)) if request.query_params.get("vmax", layer.scaled_max) is not None else None
        except (TypeError, ValueError):
            return json_error("vmin and vmax must be valid numbers.", status=400, layer_id=layer.id)
        if ((vmin is not None and not np.isfinite(vmin))
                or (vmax is not None and not np.isfinite(vmax))
                or (vmin is not None and vmax is not None and vmax <= vmin
                    and ("vmin" in request.query_params or "vmax" in request.query_params))):
            return json_error("vmin and vmax must be finite and vmax must exceed vmin.", status=400, layer_id=layer.id)
        if vmin is None:
            vmin = float(valid.min())
        if vmax is None:
            vmax = float(valid.max())

        vmin = float(vmin)
        vmax = float(vmax)
        if vmax <= vmin:
            vmax = vmin + 1.0

        default_colors = ["#22c55e", "#84cc16", "#facc15", "#f97316", "#dc2626"]
        classes = layer.classification_json if isinstance(layer.classification_json, list) else []

        colors = []
        for i in range(5):
            raw = classes[i].get("color") if i < len(classes) and isinstance(classes[i], dict) else None
            raw = str(raw or default_colors[i]).strip().lstrip("#")
            if len(raw) != 6:
                raw = default_colors[i].lstrip("#")
            colors.append([
                int(raw[0:2], 16),
                int(raw[2:4], 16),
                int(raw[4:6], 16),
                210,
            ])

        values = arr.filled(vmin)
        idx = np.floor(((values - vmin) / (vmax - vmin)) * 5.0).astype(np.int16)
        idx = np.clip(idx, 0, 4)

        palette = np.asarray(colors, dtype=np.uint8)
        rgba = palette[idx]
        rgba[mask] = [0, 0, 0, 0]

        image = Image.fromarray(rgba, mode="RGBA")
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=True)

        response = HttpResponse(buffer.getvalue(), content_type="image/png")
        response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response["Pragma"] = "no-cache"
        response["X-ECIP-Risk-Layer"] = str(layer.id)
        return response

    except Exception:
        logger.exception(
            "Could not build risk raster preview for layer %s.", layer.id
        )
        return json_error(
            "Could not build risk raster preview.", status=500, layer_id=layer.id
        )


@api_view(["GET"])
def risk_available_years(request ,sector_code=None):
    """List all years for which at least one active layer exists."""
    qs = RiskGeotiffLayer.objects.filter(is_active=True)
    if sector_code:
        qs = qs.filter(subsector_code=sector_code)

    years = (
        qs.values_list("year" , flat=True)
        .distinct()
        .order_by("year")
    )
    return JsonResponse(
        {"ok": True, "years": list(years)},
        json_dumps_params={"ensure_ascii": False},
    )

@api_view(["GET"])
def risk_governorate_summaries(request, layer_id):
    layer = RiskGeotiffLayer.objects.filter(pk=layer_id).first()

    if not layer:
        return Response(
            {"error": "Risk layer not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    try:
        result = ensure_governorate_summaries(layer)

        summaries = RiskGovernorateSummary.objects.filter(
            layer=layer
        ).order_by("governorate_name_en")

        data = [
            {
                "governorate_code": row.governorate_code,
                "governorate_name_en": row.governorate_name_en,
                "governorate_name_ar": row.governorate_name_ar,
                "pixel_count": row.pixel_count,
                "min_value": row.min_value,
                "max_value": row.max_value,
                "mean_value": row.mean_value,
                "median_value": row.median_value,
                "std_value": row.std_value,
                "risk_class": row.risk_class,
                "risk_label_en": row.risk_label_en,
                "risk_label_ar": row.risk_label_ar,
                "risk_color": row.risk_color,
                "class_distribution": (
                    row.metadata_json or {}
                ).get("class_distribution", []),
            }
            for row in summaries
        ]

        return Response({
            "layer_id": layer.id,
            "count": len(data),
            "cached": result.get("cached", False),
            "results": data,
        })

    except Exception as exc:
        return Response(
            {"error": str(exc)},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


@api_view(["GET"])
def risk_markaz_summaries(request, layer_id):
    """Return cached mean risk pixel values and classes for a governorate's Markaz."""
    layer = RiskGeotiffLayer.objects.filter(pk=layer_id).first()
    if not layer:
        return Response({"error": "Risk layer not found."}, status=status.HTTP_404_NOT_FOUND)

    governorate_code = (request.query_params.get("governorate") or "").strip()
    if not governorate_code:
        return Response({"error": "The governorate query parameter is required."}, status=status.HTTP_400_BAD_REQUEST)

    markaze = Markaz.objects.filter(governorate__code__iexact=governorate_code)
    if not markaze.exists():
        return Response({"error": "No Markaz found for this governorate."}, status=status.HTTP_404_NOT_FOUND)

    try:
        result = ensure_markaz_summaries(layer, governorate_code)
        summaries = RiskMarkazSummary.objects.filter(
            layer_id=layer.pk,
            governorate_code__iexact=governorate_code,
        ).order_by("markaz_name_en", "markaz_code")
        rows = [
            {
                "markaz_code": row.markaz_code,
                "markaz_name_en": row.markaz_name_en,
                "markaz_name_ar": row.markaz_name_ar,
                "governorate_code": row.governorate_code,
                "pixel_count": row.pixel_count,
                "mean_value": row.mean_value,
                "risk_class": row.risk_class,
                "risk_label_en": row.risk_label_en,
                "risk_label_ar": row.risk_label_ar,
                "risk_color": row.risk_color,
            }
            for row in summaries
        ]
        return Response({
            "layer_id": layer.pk,
            "governorate_code": governorate_code,
            "count": len(rows),
            "cached": result["cached"],
            "results": rows,
        })
    except FileNotFoundError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_404_NOT_FOUND)
    except Exception as exc:
        return Response({"error": str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(["GET"])
def risk_available_scenarios(request):
    """List scenarios available for a year, sector, and subsector."""
    for parameter, aliases in (
        ("year", ("year",)),
        ("sector", ("sector_id", "sector")),
        ("subsector", ("subsector_id", "subsector")),
    ):
        if not any(request.query_params.get(alias, "").strip() for alias in aliases):
            return json_error(f"{parameter} is required.")

    try:
        filters = parse_layer_filters(request)
    except ValueError as exc:
        return json_error(str(exc))

    year = filters.get("year")
    if year is None or year < 1901 or year > 2100:
        return json_error("year must be an integer between 1901 and 2100.")

    scenarios = list(
        RiskGeotiffLayer.objects.filter(is_active=True, **filters)
        .values_list("scenario", flat=True)
        .distinct()
        .order_by("scenario")
    )
    return JsonResponse(
        {
            "ok": True,
            "year": year,
            "scenarios": scenarios,
        },
        json_dumps_params={"ensure_ascii": False},
    )
 
