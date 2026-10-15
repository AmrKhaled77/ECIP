"""Risk layer catalog — list and retrieve GeoTIFF layers."""

from django.db.models.aggregates import Count
from django.http import HttpResponse, JsonResponse
from rest_framework.decorators import api_view

from apps.climate_api.models.risk import RiskGeotiffLayer
from apps.climate_api.utils.risk.risk_helpers import _resolve_managed_raster_path, auth_user, catalog_layer_to_dict, layer_to_dict
from config import settings


@api_view(["GET"])
def risk_raster_layers(request):
    filter_params = (
        ("sector", "sector_code"),
        ("subsector", "subsector_code"),
        ("hazard", "hazard_code"),
        ("scenario", "scenario"),
        ("year", "year"),
    )
    filters = {}
    for param, field in filter_params:
        value = request.GET.get(param)
        if value is None:
            continue

        normalized = value.replace("+", " ").strip()
        if not normalized:
            continue
        if field == "year":
            try:
                normalized = int(normalized)
            except ValueError:
                return JsonResponse(
                    {"ok": False, "error": "year must be an integer"},
                    status=400,
                    json_dumps_params={"ensure_ascii": False},
                )
        filters[field] = normalized

    try:
        limit = int(request.GET.get("limit", 100))
    except ValueError:
        return JsonResponse(
            {"ok": False, "error": "limit must be an integer between 1 and 500"},
            status=400,
            json_dumps_params={"ensure_ascii": False},
        )
    if not 1 <= limit <= 500:
        return JsonResponse(
            {"ok": False, "error": "limit must be between 1 and 500"},
            status=400,
            json_dumps_params={"ensure_ascii": False},
        )

    qs = (
        RiskGeotiffLayer.objects.filter(is_active=True, **filters)
        .defer("transform_json", "created_at")
    )
    count = qs.count()
    rows = [layer_to_dict(layer, request=request) for layer in qs[:limit]]

    return JsonResponse(
        {"ok": True, "count": count, "layers": rows},
        json_dumps_params={"ensure_ascii": False},
    )

@api_view(["GET"])
def risk_raster_layer_detail(request, layer_id):
    try:
        layer = RiskGeotiffLayer.objects.get(id=layer_id)
    except RiskGeotiffLayer.DoesNotExist:
        return JsonResponse({"ok": False, "error": "Layer not found."}, status=404)

    return JsonResponse({"ok": True, "layer": layer_to_dict(layer, request=request)}, json_dumps_params={"ensure_ascii": False})

@api_view(["GET"])
def risk_raster_preview_png(request, layer_id):
    try:
        layer = RiskGeotiffLayer.objects.get(id=layer_id)
    except RiskGeotiffLayer.DoesNotExist:
        return JsonResponse({"ok": False, "error": "Layer not found."}, status=404)

    raster_path, path_error = _resolve_managed_raster_path(layer.raster_file_path)
    if path_error:
        return JsonResponse({
            "ok": False,
            "error": "Raster file not found.",
            "layer_id": layer.id,
        }, status=404)

    try:
        import io
        import numpy as np
        import rasterio
        from rasterio.enums import Resampling
        from PIL import Image  
    except Exception:
        return JsonResponse({
            "ok": False,
            "error": "Raster preview dependencies are missing.",
        }, status=500)

    try:
        with rasterio.open(raster_path) as src:
            max_side = 1800
            scale = min(1.0, max_side / max(src.width, src.height))
            out_width = max(1, int(round(src.width * scale)))
            out_height = max(1, int(round(src.height * scale)))

            arr = src.read(
                1,
                out_shape=(out_height, out_width),
                masked=True,
                resampling=Resampling.nearest,
            ).astype("float64")

        arr = arr * float(layer.value_scale or 1.0)
        mask = np.ma.getmaskarray(arr) | ~np.isfinite(arr.filled(np.nan))
        valid = arr.compressed()

        if valid.size == 0:
            return JsonResponse({
                "ok": False,
                "error": "Raster contains no valid values.",
                "layer_id": layer.id,
            }, status=400)

        vmin = layer.scaled_min
        vmax = layer.scaled_max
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
        return JsonResponse({
            "ok": False,
            "error": "Could not build risk raster preview.",
            "layer_id": layer.id,
        }, status=500)
#under review
@api_view(["GET"])
def risk_raster_catalog(request):
    ok, error = auth_user(request)
    if not ok:
        return error


    qs = RiskGeotiffLayer.objects.annotate(
        governorate_summary_count=Count("governorate_summaries")
    ).order_by("-updated_at", "-id")

    filters = {
        "sector_code": request.GET.get("sector"),
        "subsector_code": request.GET.get("subsector"),
        "hazard_code": request.GET.get("hazard"),
        "scenario": request.GET.get("scenario"),
        "year": request.GET.get("year"),
        "is_active": request.GET.get("is_active"),
    }

    for field, value in filters.items():
        normalized =  str(value).replace("+", " ").strip()
        if normalized is None:
            continue
        if field == "is_active":
            normalized_bool = normalized.lower()
            if normalized_bool in {"true", "1", "yes"}:
                qs = qs.filter(is_active=True)
            elif normalized_bool in {"false", "0", "no"}:
                qs = qs.filter(is_active=False)
            continue
        qs = qs.filter(**{field: normalized})

    limit = min(int(request.GET.get("limit", 500)), 1000)
    rows = [catalog_layer_to_dict(layer) for layer in qs[:limit]]

    return JsonResponse(
        {
            "ok": True,
            "count": qs.count(),
            "layers": rows,
            "db_engine": settings.DATABASES['default']['ENGINE'].split('.')[-1],
            "db_name": settings.DATABASES['default']['NAME'],
        },
        json_dumps_params={"ensure_ascii": False},
    )

