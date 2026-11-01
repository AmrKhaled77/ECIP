import json
import re
from pathlib import Path

import numpy as np
import rasterio
from rasterio.mask import mask
from rasterio.errors import WindowError

from django.conf import settings
from django.utils import timezone

from ...models.climate import Governorate
from ...models.risk import RiskGovernorateSummary


EN_LABELS = [
    "Very Low Risk",
    "Low Risk",
    "Moderate",
    "High Risk",
    "Very High Risk",
]

AR_LABELS = [
    "قليل الخطورة جدًا",
    "قليل الخطورة",
    "متوسط",
    "خطر",
    "شديد الخطورة",
]

COLORS = ["#22c55e", "#84cc16", "#facc15", "#f97316", "#dc2626"]

NAME_TO_CODE = {
    "red sea": "red_sea",
    "new valley": "new_valley",
    "south sinai": "south_sinai",
    "north sinai": "north_sinai",
    "beni suef": "beni_suef",
    "port said": "port_said",
    "kafr el sheikh": "kafr_el_sheikh",
    "qalyubia": "qalyubia",
    "alexandria": "alexandria",
    "dakahlia": "dakahlia",
    "beheira": "beheira",
    "fayoum": "fayoum",
    "gharbia": "gharbia",
    "ismailia": "ismailia",
    "monufia": "monufia",
    "minya": "minya",
    "suez": "suez",
    "aswan": "aswan",
    "assiut": "assiut",
    "cairo": "cairo",
    "giza": "giza",
    "damietta": "damietta",
    "sharqia": "sharqia",
    "matrouh": "matrouh",
    "luxor": "luxor",
    "qena": "qena",
    "sohag": "sohag",
}


def _normalize(value):
    value = str(value or "").strip().lower()
    value = value.replace("governorate", "").replace("محافظة", "")
    value = value.replace("-", " ").replace("_", " ")
    return re.sub(r"\s+", " ", value).strip()


def _project_roots():
    base = Path(settings.BASE_DIR)
    return [base, base.parent]


def _find_geojson():
    filenames = [
        "egypt_governorates.geojson",
        "egypt_governorates.json",
        "governorates.geojson",
        "governorates.json",
        "egypt_admin1.geojson",
    ]

    for root in _project_roots():
        for folder in ("public/data", "data"):
            for filename in filenames:
                path = root / folder / filename
                if path.exists():
                    return path

    raise FileNotFoundError(
        "Governorates GeoJSON not found. Expected it under public/data."
    )


def _resolve_raster(layer):
    raw_path = str(layer.raster_file_path or "").strip()

    if not raw_path:
        raise FileNotFoundError(f"Layer {layer.pk} has no raster_file_path.")

    path = Path(raw_path)

    if not path.is_absolute():
        path = Path(settings.BASE_DIR) / path

    if not path.exists():
        raise FileNotFoundError(f"Raster file not found: {path}")

    return path.resolve()



def _governorate_identity(feature):
    props = feature.get("properties") or {}

    name_ar = (
        props.get("name_ar")
        or props.get("NAME_AR")
        or props.get("ADM1_AR")
        or props.get("admin1Na_1")
        or ""
    )

    name_en = (
        props.get("name_en")
        or props.get("NAME_EN")
        or props.get("NAME_1")
        or props.get("admin1Name")
        or props.get("name")
        or props.get("NAME")
        or ""
    )

    direct_code = (
        props.get("governorate_code")
        or props.get("gov_code")
        or props.get("code")
        or props.get("CODE")
        or props.get("admin1Pcod")
        or ""
    )

    governorates = Governorate.objects.exclude(code="all_egypt")

    # Match by English or Arabic name first.
    candidates = [name_en, name_ar]

    for candidate in candidates:
        normalized = _normalize(candidate)
        if not normalized:
            continue

        possible_code = NAME_TO_CODE.get(
            normalized,
            normalized.replace(" ", "_"),
        )

        gov = governorates.filter(code__iexact=possible_code).first()
        if gov:
            return gov.code, gov.name_ar, gov.name_en

        for gov in governorates:
            if normalized in {
                _normalize(gov.name_en),
                _normalize(gov.name_ar),
            }:
                return gov.code, gov.name_ar, gov.name_en

    # Fallback: use the administrative code if needed.
    if direct_code:
        normalized_code = _normalize(direct_code)
        possible_code = NAME_TO_CODE.get(
            normalized_code,
            normalized_code.replace(" ", "_"),
        )

        gov = governorates.filter(code__iexact=possible_code).first()
        if gov:
            return gov.code, gov.name_ar, gov.name_en

    fallback_name = name_en or name_ar

    fallback_code = (
        NAME_TO_CODE.get(_normalize(fallback_name))
        or re.sub(
            r"[^a-z0-9]+",
            "_",
            _normalize(fallback_name)
        ).strip("_")
    )

    if not fallback_code:
        raise ValueError(
            "Could not identify a governorate in the GeoJSON."
        )

    return fallback_code, name_ar or fallback_name, name_en or fallback_name


def _get_classes(layer):
    existing = layer.classification_json

    if isinstance(existing, list) and len(existing) == 5:
        try:
            return [
                {
                    "class": index + 1,
                    "min": float(item["min"]),
                    "max": float(item["max"]),
                    "label_ar": AR_LABELS[index],
                    "label_en": EN_LABELS[index],
                    "color": COLORS[index],
                }
                for index, item in enumerate(existing)
            ]
        except (KeyError, TypeError, ValueError):
            pass

    minimum = layer.scaled_min
    maximum = layer.scaled_max

    if minimum is None or maximum is None:
        scale = float(layer.value_scale or 1)
        minimum = float(layer.raw_min or 0) * scale
        maximum = float(layer.raw_max or 1) * scale

    minimum = float(minimum)
    maximum = float(maximum)

    if minimum == maximum:
        maximum = minimum + 1

    step = (maximum - minimum) / 5

    return [
        {
            "class": i + 1,
            "min": minimum + step * i,
            "max": minimum + step * (i + 1),
            "label_ar": AR_LABELS[i],
            "label_en": EN_LABELS[i],
            "color": COLORS[i],
        }
        for i in range(5)
    ]


def _class_for_value(value, classes):
    for index, item in enumerate(classes):
        minimum = item["min"]
        maximum = item["max"]

        if minimum <= value < maximum:
            return item

        if index == len(classes) - 1 and value == maximum:
            return item

    return classes[0] if value < classes[0]["min"] else classes[-1]


def _class_distribution(values, classes):
    total = len(values)
    result = []

    for index, item in enumerate(classes):
        minimum = item["min"]
        maximum = item["max"]

        if index == len(classes) - 1:
            count = int(np.count_nonzero(
                (values >= minimum) & (values <= maximum)
            ))
        else:
            count = int(np.count_nonzero(
                (values >= minimum) & (values < maximum)
            ))

        result.append({
            **item,
            "count": count,
            "percent": round(count / total * 100, 2) if total else 0,
        })

    return result


def generate_governorate_summaries(layer):
    raster_path = _resolve_raster(layer)
    geojson_path = _find_geojson()

    with geojson_path.open("r", encoding="utf-8-sig") as file:
        geojson = json.load(file)

    features = geojson.get("features", [])
    if not features:
        raise ValueError("Governorates GeoJSON contains no features.")

    classes = _get_classes(layer)
    scale = float(layer.value_scale or 1)
    seen_codes = []

    with rasterio.open(raster_path) as src:
        if src.crs is None or src.crs.to_epsg() != 4326:
            raise ValueError(
                f"Expected a WGS84 / EPSG:4326 raster. Found: {src.crs}"
            )

        for feature in features:
            geometry = feature.get("geometry")
            if not geometry:
                continue

            code, name_ar, name_en = _governorate_identity(feature)
            seen_codes.append(code)

            try:
                clipped, _ = mask(
                    src,
                    [geometry],
                    crop=True,
                    filled=False,
                    indexes=1,
                    all_touched=False,
                )

                values = np.ma.asarray(clipped).compressed().astype("float64")
                values = values[np.isfinite(values)] * scale

            except (ValueError, WindowError):
                values = np.array([], dtype="float64")

            if values.size:
                mean_value = float(np.mean(values))
                risk = _class_for_value(mean_value, classes)

                stats = {
                    "pixel_count": int(values.size),
                    "min_value": float(np.min(values)),
                    "max_value": float(np.max(values)),
                    "mean_value": mean_value,
                    "median_value": float(np.median(values)),
                    "std_value": float(np.std(values)),
                    "risk_class": risk["class"],
                    "risk_label_ar": risk["label_ar"],
                    "risk_label_en": risk["label_en"],
                    "risk_color": risk["color"],
                }
            else:
                stats = {
                    "pixel_count": 0,
                    "min_value": None,
                    "max_value": None,
                    "mean_value": None,
                    "median_value": None,
                    "std_value": None,
                    "risk_class": None,
                    "risk_label_ar": "لا توجد بيانات",
                    "risk_label_en": "No Data",
                    "risk_color": "#94a3b8",
                }

            RiskGovernorateSummary.objects.update_or_create(
                layer=layer,
                governorate_code=code,
                defaults={
                    "governorate_name_ar": name_ar,
                    "governorate_name_en": name_en,
                    **stats,
                    "metadata_json": {
                        "class_distribution": _class_distribution(
                            values, classes
                        ),
                        "generated_at": timezone.now().isoformat(),
                    },
                },
            )

    RiskGovernorateSummary.objects.filter(layer=layer).exclude(
        governorate_code__in=seen_codes
    ).delete()

    return {
        "ok": True,
        "layer_id": layer.pk,
        "governorates": len(seen_codes),
        "generated_at": timezone.now().isoformat(),
    }


def ensure_governorate_summaries(layer, force=False):
    summaries = RiskGovernorateSummary.objects.filter(layer=layer)
    latest = summaries.order_by("-updated_at").first()

    stale = (
        latest is None
        or (
            layer.updated_at
            and latest.updated_at
            and latest.updated_at < layer.updated_at
        )
    )

    if force or stale:
        return generate_governorate_summaries(layer)

    return {
        "ok": True,
        "layer_id": layer.pk,
        "governorates": summaries.count(),
        "cached": True,
    }