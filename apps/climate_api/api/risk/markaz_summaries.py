"""Per-Markaz means for risk GeoTIFF layers, cached by layer and Markaz."""

import json

import numpy as np
import rasterio
from rasterio.errors import WindowError
from rasterio.mask import mask

from apps.climate_api.api.risk.governorate_summaries import (
    _class_for_value,
    _extract_valid_values,
    _get_classes,
)
from apps.climate_api.models.markaz import Markaz
from apps.climate_api.models.risk import RiskMarkazSummary
from apps.climate_api.utils.risk.risk_helpers import resolve_managed_raster_path


NO_DATA = {
    "pixel_count": 0,
    "mean_value": None,
    "risk_class": None,
    "risk_label_ar": "لا توجد بيانات",
    "risk_label_en": "No Data",
    "risk_color": "#94a3b8",
}


def _cached_summaries_are_fresh(layer, governorate_code, expected_count):
    summaries = RiskMarkazSummary.objects.filter(
        layer_id=layer.pk,
        governorate_code__iexact=governorate_code,
    )
    oldest = summaries.order_by("updated_at").first()
    return (
        expected_count > 0
        and summaries.count() == expected_count
        and oldest is not None
        and (layer.updated_at is None or oldest.updated_at >= layer.updated_at)
    )


def read_markaz_statistics(layer, boundaries, raster_path):
    """Yield district statistics from the raster without persisting them."""
    classes = _get_classes(layer)
    configured_classes = layer.classification_json if isinstance(layer.classification_json, list) else []
    for index, configured in enumerate(configured_classes[:len(classes)]):
        color = configured.get("color") if isinstance(configured, dict) else None
        if isinstance(color, str) and color.strip():
            classes[index]["color"] = color.strip()
    scale = float(layer.value_scale or 1)

    with rasterio.open(raster_path) as src:
        if src.crs is None or src.crs.to_epsg() != 4326:
            raise ValueError(f"Expected a WGS84 / EPSG:4326 raster. Found: {src.crs}")

        for markaz, geometry in boundaries:
            try:
                clipped, _ = mask(src, [geometry], crop=True, filled=False, indexes=1, all_touched=False)
            except (ValueError, WindowError):
                yield markaz, dict(NO_DATA)
                continue

            values = _extract_valid_values(clipped, scale, (src.nodata, layer.nodata_value))
            if not values.size:
                yield markaz, dict(NO_DATA)
                continue

            mean_value = float(np.mean(values))
            risk = _class_for_value(mean_value, classes)
            yield markaz, {
                "pixel_count": int(values.size),
                "mean_value": mean_value,
                "risk_class": risk["class"],
                "risk_label_ar": risk["label_ar"],
                "risk_label_en": risk["label_en"],
                "risk_color": risk["color"],
            }


def ensure_markaz_summaries(layer, governorate_code):
    """Compute and persist average scaled pixels for the governorate's Markaz."""
    markaze = list(
        Markaz.objects.filter(governorate__code__iexact=governorate_code).order_by("code")
    )
    if not markaze:
        return {"cached": True, "count": 0}

    if _cached_summaries_are_fresh(layer, governorate_code, len(markaze)):
        return {"cached": True, "count": len(markaze)}

    raster_path, path_error = resolve_managed_raster_path(layer.raster_file_path)
    if path_error or raster_path is None:
        raise FileNotFoundError("Risk raster file is missing or is outside managed uploads.")

    boundaries = ((markaz, json.loads(markaz.geom.geojson)) for markaz in markaze)
    for markaz, stats in read_markaz_statistics(layer, boundaries, raster_path):
        RiskMarkazSummary.objects.update_or_create(
            layer_id=layer.pk,
            markaz_code=markaz.code,
            defaults={
                "markaz_name_ar": markaz.name_ar,
                "markaz_name_en": markaz.name_en,
                "governorate_code": governorate_code,
                **stats,
            },
        )

    RiskMarkazSummary.objects.filter(
        layer_id=layer.pk,
        governorate_code__iexact=governorate_code,
    ).exclude(markaz_code__in=[markaz.code for markaz in markaze]).delete()

    return {"cached": False, "count": len(markaze)}
