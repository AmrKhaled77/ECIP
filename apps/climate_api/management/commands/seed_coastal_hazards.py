#python manage.py seed_coastal_hazards --root "C:\Users\user\coding\Collage courses\graduation project\Final_Data_To Be Uploaded\costal" 

"""
Seed coastal hazard GeoTIFFs into the existing coastal risk categories.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import uuid
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone


STORAGE_SUBDIR = "uploads/risk_rasters/pre_loaded"
SUBSECTORS = {
    "red_sea": {
        "code": "red_sea",
        "name_en": "Red Sea",
        "name_ar": "البحر الأحمر",
    },
    "agriculture_damage": {
        "code": "mediterranean_agriculture_damage",
        "name_en": "Agriculture Damage",
        "name_ar": "أضرار الزراعة",
        "name_fr": "Dommages agricoles",
    },
    "flood_damage": {
        "code": "mediterranean_flood_damage",
        "name_en": "Flood Damage",
        "name_ar": "أضرار الفيضانات",
        "name_fr": "Dommages dus aux inondations",
    },
    "urban_damage": {
        "code": "mediterranean_urban_damage",
        "name_en": "Urban Damage",
        "name_ar": "الأضرار الحضرية",
        "name_fr": "Dommages urbains",
    },
}

CLASS_STYLE = [
    ("Very Low", "#22c55e"),
    ("Low", "#84cc16"),
    ("Moderate", "#facc15"),
    ("High", "#f97316"),
    ("Very High", "#dc2626"),
]


def classify_tif(relative_path: Path):
    """Return layer metadata for supported coastal hazard TIFFs."""
    parts = [part.casefold() for part in relative_path.parts]
    stem = relative_path.stem
    normalized_stem = stem.casefold()

    if "mask" in parts or normalized_stem.endswith("mask"):
        return None
    if "dtm" in parts or normalized_stem.startswith("dtm"):
        return None

    if "ssp5_4_5" in parts or "ssp5_8_5" in parts:
        scenario_folder = next(
            (part for part in parts if part in {"ssp5_4_5", "ssp5_8_5"}),
            "",
        )
        match = re.fullmatch(r"(?P<year>(?:20|21)\d{2})(?P<variant>[ab]?)h", normalized_stem)
        if not match:
            return None
        year = int(match.group("year"))
        variant = match.group("variant").upper()
        scenario = "SSP5-4.5" if scenario_folder == "ssp5_4_5" else "SSP5-8.5"
        hazard_code = "red_sea_flooding"
        if variant:
            hazard_code = f"{hazard_code}_{variant.lower()}"
        return {
            "subsector": "red_sea",
            "hazard_code": hazard_code,
            "hazard_name_en": "Red Sea Flooding" + (f" {variant}" if variant else ""),
            "year": year,
            "scenario": scenario,
            "temporal_resolution": "yearly",
            "variant": variant or None,
            "return_period": None,
            "period": None,
        }

    if "nap" not in parts:
        return None
    group = next((name for name in ("agriculture", "urban", "flood") if name in parts), None)
    if group is None:
        return None

    damage_match = re.fullmatch(
        r"f_(?P<year>(?:20|21)\d{2})(?P<variant>[ab])?_(?P<return_period>\d+)(?:_damagemap)?",
        normalized_stem,
    )
    if damage_match:
        year = int(damage_match.group("year"))
        variant = (damage_match.group("variant") or "").upper()
        return_period = int(damage_match.group("return_period"))
        hazard_code = f"nap_{group}_damage_rp_{return_period}"
        if variant:
            hazard_code = f"{hazard_code}_{variant.lower()}"
        return {
            "subsector": f"{group}_damage",
            "hazard_code": hazard_code,
            "hazard_name_en": f"NAP {group.title()} Damage, {return_period}-year return period",
            "year": year,
            "scenario": f"{return_period}-year",
            "temporal_resolution": "yearly",
            "variant": variant or None,
            "return_period": return_period,
            "period": None,
        }

    risk_match = re.fullmatch(
        r"r_(?P<year>(?:20|21)\d{2})(?P<variant>[ab])?",
        normalized_stem,
    )
    if risk_match:
        year = int(risk_match.group("year"))
        variant = (risk_match.group("variant") or "").upper()
        hazard_code = f"nap_{group}_risk"
        if variant:
            hazard_code = f"{hazard_code}_{variant.lower()}"
        return {
            "subsector": f"{group}_damage",
            "hazard_code": hazard_code,
            "hazard_name_en": f"NAP {group.title()} Risk" + (f" {variant}" if variant else ""),
            "year": year,
            "scenario": "",
            "temporal_resolution": "yearly",
            "variant": variant or None,
            "return_period": None,
            "period": None,
        }
    return None


def build_classification(vmin, vmax):
    if vmin is None or vmax is None or not math.isfinite(vmin) or not math.isfinite(vmax) or vmax <= vmin:
        vmin, vmax = 0.0, 1.0
    step = (vmax - vmin) / len(CLASS_STYLE)
    return [
        {
            "class": index + 1,
            "min": round(vmin + index * step, 6),
            "max": round(vmax if index == len(CLASS_STYLE) - 1 else vmin + (index + 1) * step, 6),
            "color": color,
            "label_en": label,
        }
        for index, (label, color) in enumerate(CLASS_STYLE)
    ]


def read_band_statistics(src, np, window_type, window_size=512, progress=None):
    """Calculate masked raster statistics with bounded memory per window."""
    windows_across = math.ceil(src.width / window_size)
    windows_down = math.ceil(src.height / window_size)
    total_windows = windows_across * windows_down
    processed_windows = 0
    count = 0
    mean = 0.0
    m2 = 0.0
    minimum = maximum = None

    for row_off in range(0, src.height, window_size):
        height = min(window_size, src.height - row_off)
        for col_off in range(0, src.width, window_size):
            width = min(window_size, src.width - col_off)
            window = window_type(
                col_off=col_off,
                row_off=row_off,
                width=width,
                height=height,
            )
            band = src.read(1, window=window, masked=True)
            values = band.data.astype("float64", copy=False)
            valid = ~np.ma.getmaskarray(band) & np.isfinite(values)
            data = values[valid]
            block_count = int(data.size)

            if block_count:
                block_min = float(data.min())
                block_max = float(data.max())
                block_mean = float(data.mean())
                block_m2 = float(np.square(data - block_mean).sum())
                if count:
                    combined_count = count + block_count
                    delta = block_mean - mean
                    m2 += block_m2 + delta * delta * count * block_count / combined_count
                    mean += delta * block_count / combined_count
                    count = combined_count
                else:
                    count = block_count
                    mean = block_mean
                    m2 = block_m2
                minimum = block_min if minimum is None else min(minimum, block_min)
                maximum = block_max if maximum is None else max(maximum, block_max)

            processed_windows += 1
            if progress is not None and (
                processed_windows % 100 == 0 or processed_windows == total_windows
            ):
                progress(processed_windows, total_windows)

    return {
        "min": minimum,
        "max": maximum,
        "mean": mean if count else None,
        "std": math.sqrt(m2 / count) if count else None,
        "valid_pixel_count": count,
    }


def reproject_raster(source, destination, rasterio, calculate_default_transform, reproject, resampling):
    """Write a GeoTIFF in WGS84, preserving categorical cell values."""
    with rasterio.open(source) as src:
        if src.crs is None:
            raise ValueError(f"Raster has no CRS: {source}")
        if src.crs.to_epsg() == 4326:
            shutil.copy2(source, destination)
            return

        dst_crs = rasterio.crs.CRS.from_epsg(4326)
        dst_transform, dst_width, dst_height = calculate_default_transform(
            src.crs,
            dst_crs,
            src.width,
            src.height,
            *src.bounds,
        )
        profile = src.profile.copy()
        profile.update(
            driver="GTiff",
            crs=dst_crs,
            transform=dst_transform,
            width=dst_width,
            height=dst_height,
            compress="deflate",
        )
        temporary = destination.with_name(
            f"{destination.stem}.{uuid.uuid4().hex}.tmp.tif"
        )
        try:
            with rasterio.open(temporary, "w", **profile) as dst:
                for band_index in range(1, src.count + 1):
                    reproject(
                        source=rasterio.band(src, band_index),
                        destination=rasterio.band(dst, band_index),
                        src_transform=src.transform,
                        src_crs=src.crs,
                        src_nodata=src.nodata,
                        dst_transform=dst_transform,
                        dst_crs=dst_crs,
                        dst_nodata=src.nodata,
                        resampling=resampling.nearest,
                    )
            os.replace(temporary, destination)
        finally:
            if temporary.exists():
                temporary.unlink()


class Command(BaseCommand):
    help = "Seed Red Sea and Mediterranean coastal hazard GeoTIFFs."

    def add_arguments(self, parser):
        parser.add_argument("--root", required=True, help="Root folder containing the coastal datasets.")
        parser.add_argument("--model", default="climate_api.RiskGeotiffLayer",
                            help="Raster model in app_label.ModelName format.")
        parser.add_argument("--category-model", default="climate_api.SectorRiskCategory",
                            help="Category model in app_label.ModelName format.")
        parser.add_argument("--storage-root", default=None,
                            help="Directory containing uploads/; defaults to BASE_DIR.")
        parser.add_argument("--value-scale", type=float, default=1.0)
        parser.add_argument("--nodata", type=float, default=-999999.0)
        parser.add_argument("--status", default="stored_not_published")
        parser.add_argument("--no-copy", action="store_true", help="Create DB rows without copying rasters.")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            import numpy as np
            import rasterio
            from rasterio.warp import calculate_default_transform, reproject
            from rasterio.enums import Resampling
        except ImportError as exc:
            raise CommandError(
                "Missing geospatial dependencies. Install them with: pip install rasterio numpy"
            ) from exc

        root = Path(options["root"]).expanduser().resolve()
        if not root.is_dir():
            raise CommandError(f"--root is not a directory: {root}")

        try:
            raster_model = apps.get_model(options["model"])
            category_model = apps.get_model(options["category_model"])
        except (LookupError, ValueError) as exc:
            raise CommandError(f"Invalid model configuration: {exc}") from exc

        sector = category_model.objects.filter(code="coastal_infrastructure", parent__isnull=True).first()
        if sector is None:
            raise CommandError("Existing coastal_infrastructure root category was not found.")
        existing_subsectors = {}
        for key, code in (
            ("red_sea", "red_sea"),
            ("mediterranean_sea", "mediterranean_sea"),
        ):
            category = category_model.objects.filter(
                code=code,
                parent_id=sector.pk,
            ).first()
            if category is None:
                raise CommandError(
                    f"Existing category (code {code}) "
                    "was not found under coastal_infrastructure."
                )
            existing_subsectors[key] = category
        mediterranean = existing_subsectors["mediterranean_sea"]

        storage_root = Path(options["storage_root"] or settings.BASE_DIR).expanduser().resolve()
        candidates = []
        ignored = 0
        for tif in sorted(root.rglob("*")):
            if not tif.is_file() or tif.suffix.casefold() not in {".tif", ".tiff"}:
                continue
            layer = classify_tif(tif.relative_to(root))
            if layer is None:
                ignored += 1
                continue
            candidates.append((tif, tif.relative_to(root), layer))
        if not candidates:
            raise CommandError(
                "No supported Red Sea H rasters or NAP Agriculture/Flood/Urban rasters found."
            )

        self.stdout.write(f"Root: {root}")
        self.stdout.write(f"Supported TIFFs: {len(candidates)}; ignored TIFFs: {ignored}")
        if options["dry_run"]:
            for tif, relative, layer in candidates:
                subsector_name = SUBSECTORS[layer["subsector"]]["name_en"]
                self.stdout.write(
                    f"WOULD SEED | {subsector_name} | {layer['hazard_name_en']} "
                    f"| year={layer['year']} | scenario={layer['scenario']} | {relative}"
                )
            self.stdout.write(self.style.SUCCESS(
                "Dry run only: no categories, database rows, or files were changed."
            ))
            return

        damage_subsectors, categories_created = self.ensure_damage_subsectors(
            category_model,
            mediterranean,
        )
        subsectors = {"red_sea": existing_subsectors["red_sea"], **damage_subsectors}

        now = timezone.now()
        created = updated = skipped = 0
        for tif, relative, layer in candidates:
            subsector = subsectors[layer["subsector"]]
            try:
                self.stdout.write(f"Processing {relative}")
                with transaction.atomic():
                    lookup = {
                        "sector_code": str(sector.pk),
                        "subsector_code": str(subsector.pk),
                        "hazard_code": layer["hazard_code"],
                        "year": layer["year"],
                        "scenario": layer["scenario"],
                    }
                    existing = raster_model.objects.filter(
                        sector_code=str(sector.pk),
                        metadata_json__source_relative_path=str(relative),
                    ).first()
                    occupied = raster_model.objects.filter(**lookup)
                    if existing:
                        if occupied.exclude(pk=existing.pk).exists():
                            raise ValueError("The database uniqueness key is already used by another raster.")
                    else:
                        existing = occupied.first()
                        if existing and (
                            (existing.metadata_json or {}).get("source_relative_path") != str(relative)
                        ):
                            raise ValueError("The database uniqueness key is already used by another raster.")

                    row, source, destination, needs_copy = self.build_row(
                        tif=tif,
                        relative=relative,
                        layer=layer,
                        sector=sector,
                        subsector=subsector,
                        options=options,
                        storage_root=storage_root,
                        np=np,
                        rasterio=rasterio,
                        calculate_default_transform=calculate_default_transform,
                        window_type=rasterio.windows.Window,
                        existing=existing,
                    )
                    defaults = {key: value for key, value in row.items() if key not in lookup}
                    defaults["updated_at"] = now
                    if existing:
                        for key, value in lookup.items():
                            setattr(existing, key, value)
                        for key, value in defaults.items():
                            setattr(existing, key, value)
                        existing.save()
                        was_updated = True
                    else:
                        raster_model.objects.create(**lookup, **defaults, created_at=now)
                        was_updated = False

                    if needs_copy and not options["no_copy"]:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        reproject_raster(
                            source,
                            destination,
                            rasterio,
                            calculate_default_transform,
                            reproject,
                            Resampling,
                        )

                if was_updated:
                    updated += 1
                else:
                    created += 1
            except Exception as exc:
                skipped += 1
                self.stderr.write(self.style.WARNING(
                    f"Skipped {relative}: {type(exc).__name__}: {exc}"
                ))

        self.stdout.write(self.style.SUCCESS(
            f"Finished. rasters_created={created}, rasters_updated={updated}, "
            f"skipped={skipped}, categories_created={categories_created}"
        ))

    def ensure_damage_subsectors(self, category_model, mediterranean):
        """Create or reuse the three NAP damage categories under Mediterranean Sea."""
        categories = {}
        created_count = 0
        with transaction.atomic():
            for key in ("agriculture_damage", "flood_damage", "urban_damage"):
                values = SUBSECTORS[key]
                category = category_model.objects.filter(code=values["code"]).first()
                if category and category.parent_id != mediterranean.pk:
                    raise CommandError(
                        f"Category code {values['code']!r} already exists outside "
                        "the Mediterranean Sea category."
                    )

                if category is None:
                    last_sort_order = (
                        category_model.objects
                        .filter(parent_id=mediterranean.pk)
                        .order_by("-sort_order")
                        .values_list("sort_order", flat=True)
                        .first()
                        or 0
                    )
                    category = category_model.objects.create(
                        code=values["code"],
                        name_en=values["name_en"],
                        name_ar=values["name_ar"],
                        name_fr=values["name_fr"],
                        level=mediterranean.level + 1,
                        sort_order=last_sort_order + 1,
                        is_active=True,
                        parent=mediterranean,
                    )
                    created_count += 1
                else:
                    changed_fields = []
                    for field in ("name_en", "name_ar", "name_fr"):
                        if getattr(category, field) != values[field]:
                            setattr(category, field, values[field])
                            changed_fields.append(field)
                    expected_level = mediterranean.level + 1
                    if category.level != expected_level:
                        category.level = expected_level
                        changed_fields.append("level")
                    if not category.is_active:
                        category.is_active = True
                        changed_fields.append("is_active")
                    if changed_fields:
                        category.save(update_fields=changed_fields)

                categories[key] = category
        return categories, created_count
    def build_row(
        self, tif, relative, layer, sector, subsector, options, storage_root,
        np, rasterio, calculate_default_transform, window_type, existing,
    ):
        with rasterio.open(tif) as src:
            stats = read_band_statistics(
                src,
                np,
                window_type,
                progress=lambda done, total: self.stdout.write(
                    f"  Read {done}/{total} windows from {relative}"
                ),
            )
            raw_min = stats["min"]
            raw_max = stats["max"]
            raw_mean = stats["mean"]
            raw_std = stats["std"]

            if src.crs is None:
                raise ValueError(f"Raster has no CRS: {tif}")
            crs = "EPSG:4326"
            if src.crs.to_epsg() == 4326:
                transform = src.transform
                width, height = src.width, src.height
                bounds = src.bounds
            else:
                transform, width, height = calculate_default_transform(
                    src.crs,
                    "EPSG:4326",
                    src.width,
                    src.height,
                    *src.bounds,
                )
                bounds = rasterio.transform.array_bounds(height, width, transform)
            geographic_bounds = list(bounds)
            affine = [transform.a, transform.b, transform.c, transform.d, transform.e, transform.f]
            dtype = src.dtypes[0]
            pixel_x, pixel_y = abs(transform.a), abs(transform.e)
            nodata = float(src.nodata) if src.nodata is not None else options["nodata"]

        scale = options["value_scale"]
        scaled_min = raw_min * scale if raw_min is not None else None
        scaled_max = raw_max * scale if raw_max is not None else None
        scaled_mean = raw_mean * scale if raw_mean is not None else None
        scaled_std = raw_std * abs(scale) if raw_std is not None else None
        if existing and existing.raster_file_path:
            relative_storage_path = existing.raster_file_path
            destination = storage_root / relative_storage_path
            needs_copy = not destination.is_file()
            if not needs_copy:
                with rasterio.open(destination) as stored:
                    needs_copy = stored.crs is None or stored.crs.to_epsg() != 4326
        else:
            safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", tif.stem.lower()).strip("_")
            relative_storage_path = (
                f"{STORAGE_SUBDIR}/{sector.pk}/{subsector.pk}/{layer['year']}/"
                f"{safe_stem}_{uuid.uuid4().hex[:12]}.tif"
            )
            destination = storage_root / relative_storage_path
            needs_copy = True

        row = {
            "sector_name_ar": sector.name_ar,
            "sector_name_en": sector.name_en,
            "subsector_name_ar": subsector.name_ar,
            "subsector_name_en": subsector.name_en,
            "hazard_name_ar": "",
            "hazard_name_en": layer["hazard_name_en"],
            "temporal_resolution": layer["temporal_resolution"],
            "source_file_name": tif.name,
            "raster_file_path": relative_storage_path,
            "preview_url": "",
            "crs": crs,
            "dtype": dtype,
            "width": width,
            "height": height,
            "pixel_size_x": pixel_x,
            "pixel_size_y": pixel_y,
            "nodata_value": nodata,
            "raw_min": raw_min,
            "raw_max": raw_max,
            "raw_mean": raw_mean,
            "raw_std": raw_std,
            "value_scale": scale,
            "scaled_min": scaled_min,
            "scaled_max": scaled_max,
            "scaled_mean": scaled_mean,
            "scaled_std": scaled_std,
            "bounds_json": geographic_bounds,
            "transform_json": affine,
            "classification_json": build_classification(scaled_min, scaled_max),
            "metadata_json": {
                "source": "coastal_dataset",
                "status": options["status"],
                "source_relative_path": str(relative),
                "period": layer["scenario"],
                "return_period": layer["return_period"],
                "variant": layer["variant"],
                "storage_path": relative_storage_path,
                "valid_pixel_count": stats["valid_pixel_count"],
                "scale_factor": scale,
            },
            "is_active": True,
        }
        return row, tif, destination, needs_copy
