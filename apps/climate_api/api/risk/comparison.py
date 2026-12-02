"""Paired statistics for published risk raster layers."""
import math
import hashlib
import json

import numpy as np
import rasterio
from affine import Affine
from django.core.cache import cache
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.climate_api.api.risk.governorate_summaries import ensure_governorate_summaries
from apps.climate_api.models.risk import RiskGeotiffLayer, RiskGovernorateSummary
from apps.climate_api.utils.risk.risk_helpers import resolve_managed_raster_path
from apps.climate_api.api.risk.governorate_summaries import _get_classes


def _paired_raster_statistics(left, right):
    """Aggregate both rasters on a shared, coarsest-resolution EPSG:4326 grid.

    Only cells valid in both inputs contribute to either summary, avoiding
    comparisons over different extents or pixel locations.
    """
    paths = [resolve_managed_raster_path(layer.raster_file_path) for layer in (left, right)]
    if any(error or path is None for path, error in paths):
        raise FileNotFoundError("Raster file is missing or outside managed storage.")
    fingerprint = json.dumps([
        {"id": layer.pk, "updated": layer.updated_at.isoformat() if layer.updated_at else "",
         "path": layer.raster_file_path, "scale": layer.value_scale, "nodata": layer.nodata_value,
         "classes": layer.classification_json}
        for layer in (left, right)
    ], sort_keys=True, default=str).encode("utf-8")
    pair_key = "risk-comparison-pair:" + hashlib.sha256(fingerprint).hexdigest()
    cached = cache.get(pair_key)
    if cached is not None:
        return cached

    with rasterio.open(paths[0][0]) as source_left, rasterio.open(paths[1][0]) as source_right:
        if source_left.crs is None or source_right.crs is None:
            raise ValueError("Both rasters must have a coordinate reference system.")
        if source_left.crs.to_epsg() != 4326 or source_right.crs.to_epsg() != 4326:
            raise ValueError("Risk comparison requires WGS84 / EPSG:4326 rasters.")
        west = max(source_left.bounds.left, source_right.bounds.left)
        south = max(source_left.bounds.bottom, source_right.bounds.bottom)
        east = min(source_left.bounds.right, source_right.bounds.right)
        north = min(source_left.bounds.top, source_right.bounds.top)
        if west >= east or south >= north:
            raise ValueError("The selected rasters do not overlap geographically.")
        resolution_x = max(abs(source_left.res[0]), abs(source_right.res[0]))
        resolution_y = max(abs(source_left.res[1]), abs(source_right.res[1]))
        width = max(1, math.floor((east - west) / resolution_x))
        height = max(1, math.floor((north - south) / resolution_y))
        transform = Affine(resolution_x, 0, west, 0, -resolution_y, north)
        classes_by_layer = [_get_classes(layer) for layer in (left, right)]
        resampling_by_layer = [
            Resampling.nearest if classes and all(band["min"] == band["max"] for band in classes)
            else Resampling.average
            for classes in classes_by_layer
        ]
        if source_left.count < 1 or source_right.count < 1:
            raise ValueError("Both risk rasters must contain at least one band.")
        left_vrt = WarpedVRT(source_left, crs="EPSG:4326", transform=transform,
                             width=width, height=height, resampling=resampling_by_layer[0],
                             src_nodata=source_left.nodata, nodata=np.nan, dtype="float32")
        right_vrt = WarpedVRT(source_right, crs="EPSG:4326", transform=transform,
                              width=width, height=height, resampling=resampling_by_layer[1],
                              src_nodata=source_right.nodata, nodata=np.nan, dtype="float32")
        states = [{"count": 0, "mean": 0.0, "m2": 0.0, "minimum": None, "maximum": None,
                   "classes": classes, "class_counts": None}
                  for layer, classes in zip((left, right), classes_by_layer)]
        for row in range(0, height, 512):
            for col in range(0, width, 512):
                window = Window(col, row, min(512, width - col), min(512, height - row))
                arrays = [left_vrt.read(1, window=window, masked=True), right_vrt.read(1, window=window, masked=True)]
                valid = np.ones(arrays[0].shape, dtype=bool)
                values_by_layer = []
                for array, layer in zip(arrays, (left, right)):
                    values = np.asarray(array.filled(np.nan), dtype="float64")
                    mask = np.ma.getmaskarray(array) | ~np.isfinite(values)
                    if layer.nodata_value is not None and math.isfinite(float(layer.nodata_value)):
                        mask |= values == float(layer.nodata_value)
                    valid &= ~mask
                    values_by_layer.append(values * float(layer.value_scale or 1.0))
                for state, values in zip(states, values_by_layer):
                    valid_values = values[valid]
                    if valid_values.size == 0:
                        continue
                    n = int(valid_values.size)
                    block_mean = float(valid_values.mean())
                    total = state["count"] + n
                    delta = block_mean - state["mean"]
                    state["m2"] += float(((valid_values - block_mean) ** 2).sum()) + delta**2 * state["count"] * n / total
                    state["mean"] += delta * n / total
                    state["count"] = total
                    lo, hi = float(valid_values.min()), float(valid_values.max())
                    state["minimum"] = lo if state["minimum"] is None else min(state["minimum"], lo)
                    state["maximum"] = hi if state["maximum"] is None else max(state["maximum"], hi)
                    if state["class_counts"] is None:
                        state["class_counts"] = [0] * len(state["classes"])
                    if state["classes"] and all(band["min"] == band["max"] for band in state["classes"]):
                        centers = np.asarray([band["min"] for band in state["classes"]], dtype="float64")
                        order = np.argsort(centers)
                        ordered = centers[order]
                        mids = (ordered[:-1] + ordered[1:]) / 2
                        nearest = np.digitize(valid_values, mids)
                        gaps = np.diff(ordered)
                        tolerance = float(gaps[gaps > 0].min() / 2) if np.any(gaps > 0) else 0.5
                        matches = np.abs(valid_values - ordered[nearest]) <= tolerance
                        for position, amount in enumerate(np.bincount(nearest[matches], minlength=len(state["classes"]))):
                            state["class_counts"][int(order[position])] += int(amount)
                    else:
                        for index, band in enumerate(state["classes"]):
                            upper = valid_values <= band["max"] if index == len(state["classes"]) - 1 else valid_values < band["max"]
                            state["class_counts"][index] += int(np.count_nonzero((valid_values >= band["min"]) & upper))
        results = []
        for state in states:
            if not state["count"]:
                raise ValueError("The selected rasters have no shared valid pixels.")
            results.append({"valid_pixel_count": state["count"], "minimum": state["minimum"],
                            "maximum": state["maximum"], "mean": state["mean"],
                            "standard_deviation": math.sqrt(state["m2"] / state["count"]),
                            "class_distribution": [
                                {**band, "count": amount, "percent": round(amount / state["count"] * 100, 2)}
                                for band, amount in zip(state["classes"], state["class_counts"] or [])
                            ]})
        left_vrt.close()
        right_vrt.close()
        result = {"statistics": results, "common_grid": {"crs": "EPSG:4326", "width": width,
                  "height": height, "pixel_size_x": resolution_x, "pixel_size_y": resolution_y,
                  "bounds": [west, north - height * resolution_y,
                             west + width * resolution_x, north],
                  "resampling": [method.name for method in resampling_by_layer]}}
    cache.set(pair_key, result, 3600)
    return result


@api_view(["POST"])
def compare_risk_layers(request):
    ids = request.data.get("layer_ids")
    if not isinstance(ids, list) or len(ids) != 2:
        return Response({"error": "layer_ids must contain exactly two layer IDs."}, status=400)
    try:
        if any(isinstance(value, float) and not value.is_integer() for value in ids):
            raise ValueError("IDs must be integers")
        layer_ids = [int(value) for value in ids if not isinstance(value, bool)]
    except (TypeError, ValueError, OverflowError):
        layer_ids = []
    if len(layer_ids) != 2 or any(value < 1 for value in layer_ids) or layer_ids[0] == layer_ids[1]:
        return Response({"error": "layer_ids must contain two distinct positive integers."}, status=400)
    layers = list(RiskGeotiffLayer.objects.filter(pk__in=layer_ids, is_active=True))
    by_id = {layer.pk: layer for layer in layers}
    if len(by_id) != 2:
        return Response({"error": "One or both selected risk datasets are unavailable."}, status=404)
    try:
        paired = _paired_raster_statistics(by_id[layer_ids[0]], by_id[layer_ids[1]])
        results = []
        for index, layer_id in enumerate(layer_ids):
            layer = by_id[layer_id]
            stats = paired["statistics"][index]
            ensure_governorate_summaries(layer)
            rows = list(RiskGovernorateSummary.objects.filter(layer=layer).order_by("governorate_name_en"))
            stats["governorates"] = [{"code": row.governorate_code, "name_en": row.governorate_name_en,
                                      "name_ar": row.governorate_name_ar, "mean": row.mean_value,
                                      "valid_pixel_count": row.pixel_count} for row in rows]
            results.append({"layer_id": layer.pk, "statistics": stats})
        first, second = (result["statistics"]["mean"] for result in results)
        difference = second - first
        left, right = (by_id[layer_id] for layer_id in layer_ids)
        left_metadata = left.metadata_json if isinstance(left.metadata_json, dict) else {}
        right_metadata = right.metadata_json if isinstance(right.metadata_json, dict) else {}
        left_unit = str(left_metadata.get("unit") or left_metadata.get("units") or "").strip().casefold()
        right_unit = str(right_metadata.get("unit") or right_metadata.get("units") or "").strip().casefold()
        comparable = (left.sector_code, left.subsector_code, left.hazard_code) == (
            right.sector_code, right.subsector_code, right.hazard_code
        ) and (not left_unit or not right_unit or left_unit == right_unit)
        return Response({"layers": results, "common_grid": paired["common_grid"], "mean_difference": difference,
                         "mean_percentage_change": difference / abs(first) * 100 if first else None,
                         "same_risk_metric": comparable})
    except FileNotFoundError as exc:
        return Response({"error": str(exc)}, status=404)
    except (ValueError, OSError, rasterio.errors.RasterioError) as exc:
        return Response({"error": str(exc)}, status=422)
