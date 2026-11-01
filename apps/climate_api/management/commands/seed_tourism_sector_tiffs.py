# python manage.py seed_tourism_sector_tiffs --root "C:\Users\user\coding\Collage courses\graduation project\Final_Data_To Be Uploaded\tourism" 

"""
Seed GeoTIFF rasters from a nested hazard-data directory into RiskGeotiffLayer.

Place this file at:
    apps/climate_api/management/commands/seed_tourism_sector_tiffs.py

The category model is discovered automatically by default. You can override it
with --category-model app_label.ModelName if necessary.

Important: this command follows the existing seeder's convention of storing
category primary keys as strings in RiskGeotiffLayer.sector_code and
RiskGeotiffLayer.subsector_code.
"""
from __future__ import annotations

import math
import re
import shutil
import uuid
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform_bounds

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone


STORAGE_SUBDIR = "uploads/risk_rasters/pre_loaded"

CLASS_STYLE = [
    ("Very Low", "#22c55e"),
    ("Low", "#84cc16"),
    ("Moderate", "#facc15"),
    ("High", "#f97316"),
    ("Very High", "#dc2626"),
]

HAZARD = {
    "code": "risk",
    "name_en": "Risk Index",
    "name_ar": "مؤشر المخاطر",
}


def norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value).strip().lower()).strip()


def normalize_directory_parts(directory_parts):
    """Drop repeated leading dataset-folder names from extracted archives."""
    parts = list(directory_parts)
    if parts:
        first = norm(parts[0])
        while len(parts) > 1 and norm(parts[1]) == first:
            parts.pop(0)
    return parts


def build_classification(vmin, vmax):
    if vmin is None or vmax is None or not math.isfinite(vmin) or not math.isfinite(vmax) or vmax <= vmin:
        vmin, vmax = 0.0, 1.0
    step = (vmax - vmin) / len(CLASS_STYLE)
    return [
        {
            "class": i + 1,
            "min": round(vmin + i * step, 6),
            "max": round(vmax if i == len(CLASS_STYLE) - 1 else vmin + (i + 1) * step, 6),
            "color": color,
            "label_en": label,
        }
        for i, (label, color) in enumerate(CLASS_STYLE)
    ]


def parse_year_and_scenario(stem: str):
    """
    Return (year, scenario), using the final year in a range.
    Years before 2024 are historical; an unstated scenario is stored as blank.
    """
    years = re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", stem)
    scenario_patterns = (
        (r"(?<![A-Z0-9])SSP\s*1\s*[-_ ]?\s*2\s*[.,_]?\s*6(?!\d)", "SSP1-2.6"),
        (r"(?<![A-Z0-9])SSP\s*2\s*[-_ ]?\s*4\s*[.,_]?\s*5(?!\d)", "SSP2-4.5"),
        (r"(?<![A-Z0-9])SSP\s*5\s*[-_ ]?\s*8\s*[.,_]?\s*5(?!\d)", "SSP5-8.5"),
    )
    scenario = next(
        (label for pattern, label in scenario_patterns if re.search(pattern, stem, re.I)),
        "",
    )
    if not scenario:
        legacy_match = re.search(
            r"(?<![A-Z0-9])(SSP\s*26|SSP\s*45|SSP\s*85|RCP\s*26|RCP\s*45|RCP\s*85)(?!\d)",
            stem,
            re.I,
        )
        if legacy_match:
            legacy_scenario = re.sub(r"\s+", "", legacy_match.group(1).upper())
            scenario = {
                "SSP26": "SSP1-2.6",
                "SSP45": "SSP2-4.5",
                "SSP85": "SSP5-8.5",
            }.get(legacy_scenario, legacy_scenario)
    if years:
        year = int(years[-1])
    else:
        year = 2024
    if year < 2024:
        scenario = "Historical"
    return year, scenario


def discover_category_model(explicit_label=None):
    if explicit_label:
        try:
            return apps.get_model(explicit_label)
        except (LookupError, ValueError) as exc:
            raise CommandError(f"Invalid --category-model '{explicit_label}': {exc}") from exc

    candidates = []
    for model in apps.get_models():
        names = {field.name for field in model._meta.get_fields()}
        # Expected table shape from the supplied category table.
        if {"code", "name_en", "name_ar", "level", "sort_order", "is_active"} <= names:
            if "parent" in names:
                candidates.append(model)
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise CommandError(
            "Could not auto-detect the category model. Pass "
            "--category-model app_label.ModelName for the table containing "
            "code, name_en, name_ar, level, sort_order, is_active and parent."
        )
    labels = ", ".join(m._meta.label for m in candidates)
    raise CommandError(
        f"Multiple category models match ({labels}). Specify --category-model."
    )


class Command(BaseCommand):
    help = "Seed tourism GeoTIFF files under the Tourism category, creating missing subsectors."

    def add_arguments(self, parser):
        parser.add_argument("--root", required=True, help="Root directory containing hazard folders")
        parser.add_argument("--model", default="climate_api.RiskGeotiffLayer",
                            help="Raster model in app_label.ModelName format")
        parser.add_argument("--category-model", default="climate_api.SectorRiskCategory",
                            help="Category model in app_label.ModelName format")
        parser.add_argument("--storage-root", default=None,
                            help="Directory containing uploads/; defaults to BASE_DIR")
        parser.add_argument("--temporal-resolution", default="yearly")
        parser.add_argument("--value-scale", type=float, default=1.0)
        parser.add_argument("--nodata", type=float, default=-999999.0)
        parser.add_argument("--status", default="stored_not_published")
        parser.add_argument("--no-copy", action="store_true",
                            help="Write database rows without copying TIFFs")
        parser.add_argument("--dry-run", action="store_true",
                            help="Inspect files and planned hierarchy without writing")
        parser.add_argument("--replace", action="store_true",
                            help="Retained for compatibility; matching records are always updated")

    def handle(self, *args, **options):
        root = Path(options["root"]).resolve()
        if not root.is_dir():
            raise CommandError(f"--root is not a directory: {root}")

        try:
            RasterModel = apps.get_model(options["model"])
        except (LookupError, ValueError) as exc:
            raise CommandError(f"Invalid --model '{options['model']}': {exc}") from exc

        CategoryModel = discover_category_model(options["category_model"])
        storage_root = Path(options["storage_root"] or settings.BASE_DIR).resolve()

        tifs = sorted(
            p for p in root.rglob("*")
            if p.is_file() and p.suffix.lower() in {".tif", ".tiff"}
            and not p.name.lower().endswith((".ovr",))
        )
        if not tifs:
            raise CommandError(f"No .tif/.tiff files found under {root}")

        self.stdout.write(f"Root: {root}")
        self.stdout.write(f"Raster model: {RasterModel._meta.label}")
        self.stdout.write(f"Category model: {CategoryModel._meta.label}")
        self.stdout.write(f"TIFF files found: {len(tifs)}")

        planned = []
        seen_keys = set()
        category_cache = {}
        for tif in tifs:
            relative = tif.relative_to(root)
            directories = normalize_directory_parts(relative.parts[:-1])
            if not directories:
                raise CommandError(
                    f"No existing Tourism child category can be matched for {relative}"
                )
            try:
                sector, subsector = self.resolve_hierarchy(
                    CategoryModel, directories, category_cache
                )
            except CommandError as exc:
                raise CommandError(f"{relative}: {exc}") from exc

            year, scenario = parse_year_and_scenario(tif.stem)
            unique_key = (
                str(sector.pk),
                str(subsector.pk),
                HAZARD["code"],
                year,
                scenario,
            )
            duplicate = unique_key in seen_keys
            seen_keys.add(unique_key)
            planned.append((tif, relative, year, scenario, sector, subsector, duplicate))

        if options["dry_run"]:
            for tif, relative, year, scenario, sector, subsector, duplicate in planned:
                prefix = "SKIP DUPLICATE" if duplicate else "WOULD SEED"
                self.stdout.write(
                    f"{prefix} | Tourism > {subsector.name_en} "
                    f"| year={year} | scenario={scenario} | {relative}"
                )
            self.stdout.write(self.style.SUCCESS(
                "Dry run only: no categories, database rows, or files were changed."
            ))
            return

        created_categories = 0
        created_rows = 0
        updated_rows = 0
        skipped = 0
        now = timezone.now()
        for tif, relative, year, scenario, sector, subsector, duplicate in planned:
            if duplicate:
                skipped += 1
                self.stderr.write(self.style.WARNING(
                    f"Skipped {relative}: duplicate category, year, and scenario."
                ))
                continue
            try:
                with transaction.atomic():
                    row = self.build_row(
                        RasterModel, tif, root, sector, subsector, year, scenario,
                        options, storage_root
                    )
                    src_tif = row.pop("_src_tif")
                    destination = row.pop("_dest")
                    needs_copy = row.pop("_needs_copy")

                    lookup = {
                        key: row[key]
                        for key in ("sector_code", "subsector_code", "hazard_code", "year", "scenario")
                    }
                    source_relative_path = row["metadata_json"]["source_relative_path"]
                    existing = RasterModel.objects.filter(
                        sector_code=str(sector.pk),
                        metadata_json__source_relative_path=source_relative_path,
                    ).first()
                    occupied = RasterModel.objects.filter(**lookup)
                    if existing:
                        if occupied.exclude(pk=existing.pk).exists():
                            raise ValueError(
                                "Another raster already uses this subsector, year, and scenario. "
                                "The database uniqueness constraint prevents storing both."
                            )
                    else:
                        existing = occupied.first()
                        if existing and (
                            (existing.metadata_json or {}).get("source_relative_path")
                            != source_relative_path
                        ):
                            raise ValueError(
                                "Another raster already uses this subsector, year, and scenario. "
                                "The database uniqueness constraint prevents storing both."
                            )

                    defaults = {k: v for k, v in row.items() if k not in lookup}
                    defaults["updated_at"] = now

                    if existing:
                        for key, value in lookup.items():
                            setattr(existing, key, value)
                        for key, value in defaults.items():
                            setattr(existing, key, value)
                        existing.save()
                        was_updated = True
                    else:
                        defaults["created_at"] = now
                        RasterModel.objects.create(**lookup, **defaults)
                        was_updated = False

                    if needs_copy and not options["no_copy"]:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_tif, destination)

                if was_updated:
                    updated_rows += 1
                else:
                    created_rows += 1
            except Exception as exc:
                skipped += 1
                self.stderr.write(self.style.WARNING(
                    f"Skipped {tif.relative_to(root)}: {type(exc).__name__}: {exc}"
                ))

        self.stdout.write(self.style.SUCCESS(
            f"Finished. categories_created={created_categories}, "
            f"rasters_created={created_rows}, rasters_updated={updated_rows}, "
            f"skipped={skipped}"
        ))

    def resolve_hierarchy(self, Model, directory_parts, cache=None):
        """Resolve the source folder path to an existing Tourism leaf category."""
        cache = cache if cache is not None else {}
        sector = self.ensure_tourism_root(Model, cache)
        parent = sector
        subsector = None
        parts = list(directory_parts)
        first = norm(parts[0]) if parts else ""
        if first and first in {norm(sector.name_en), norm(sector.code)}:
            parts.pop(0)
        for part in parts:
            subsector = self.find_category(Model, part, parent=parent)
            if subsector is None:
                raise CommandError(
                    f"No existing category named {part!r} under {parent.name_en!r}; "
                    "the seeder does not create categories."
                )
            parent = subsector
        if subsector is None:
            raise CommandError("The TIFF must be inside an existing Tourism child category.")

        # A category used directly by raster rows must be a leaf, otherwise
        # the source path would not identify one unambiguous existing category.
        if Model.objects.filter(parent=parent).exists():
            raise CommandError(
                f"Category {parent.name_en!r} has children; use a TIFF folder "
                "that maps to an existing leaf category."
            )
        return sector, subsector

    def ensure_tourism_root(self, Model, cache):
        cache_key = ("tourism_root", Model)
        if cache_key in cache:
            return cache[cache_key]

        root = self.find_category(Model, "tourism", parent=None)
        if root is None:
            raise CommandError(
                "The Tourism root category does not exist; the seeder does not create categories."
            )
        cache[cache_key] = root
        return root

    def find_category(self, Model, value, parent=None):
        fields = {f.name for f in Model._meta.get_fields()}
        wanted = norm(value)
        qs = Model.objects.all()
        if "parent" in fields:
            qs = qs.filter(parent=parent)
        for obj in qs:
            candidates = [getattr(obj, "code", ""), getattr(obj, "name_en", ""), getattr(obj, "name_ar", "")]
            if any(norm(candidate) == wanted for candidate in candidates if candidate):
                return obj
        return None

    def build_row(self, Model, tif, root, sector, subsector, year, scenario, options, storage_root):
        scale = options["value_scale"]
        with rasterio.open(tif) as src:
            band = src.read(1, masked=True).astype("float64")
            values = band.filled(np.nan)
            valid = ~np.ma.getmaskarray(band) & np.isfinite(values)
            data = values[valid]
            raw = {
                "min": float(data.min()) if data.size else None,
                "max": float(data.max()) if data.size else None,
                "mean": float(data.mean()) if data.size else None,
                "std": float(data.std()) if data.size else None,
            }
            scaled = {k: v * scale if v is not None else None for k, v in raw.items()}

            bounds = src.bounds
            if src.crs:
                geographic_bounds = (
                    tuple(bounds) if src.crs.to_epsg() == 4326 else
                    transform_bounds(src.crs, "EPSG:4326", bounds.left, bounds.bottom, bounds.right, bounds.top)
                )
                crs_string = src.crs.to_string()
            else:
                geographic_bounds = None
                crs_string = None

            nodata = float(src.nodata) if src.nodata is not None else options["nodata"]
            transform = src.transform
            affine = [transform.a, transform.b, transform.c, transform.d, transform.e, transform.f]
            width, height, dtype = src.width, src.height, src.dtypes[0]
            pixel_x, pixel_y = abs(transform.a), abs(transform.e)

        sector_id = str(sector.pk)
        subsector_id = str(subsector.pk)
        safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", tif.stem.lower()).strip("_")
        relative_path = (
            f"{STORAGE_SUBDIR}/{sector_id}/{subsector_id}/{year}/"
            f"{safe_stem}_{uuid.uuid4().hex[:12]}.tif"
        )
        destination = storage_root / relative_path

        return {
            "sector_code": sector_id,
            "sector_name_ar": getattr(sector, "name_ar", ""),
            "sector_name_en": getattr(sector, "name_en", ""),
            "subsector_code": subsector_id,
            "subsector_name_ar": getattr(subsector, "name_ar", ""),
            "subsector_name_en": getattr(subsector, "name_en", ""),
            "hazard_code": HAZARD["code"],
            "hazard_name_ar": HAZARD["name_ar"],
            "hazard_name_en": HAZARD["name_en"],
            "year": year,
            "scenario": scenario,
            "temporal_resolution": options["temporal_resolution"],
            "source_file_name": tif.name,
            "raster_file_path": relative_path,
            "preview_url": "",
            "crs": crs_string or "",
            "dtype": dtype,
            "width": width,
            "height": height,
            "pixel_size_x": pixel_x,
            "pixel_size_y": pixel_y,
            "nodata_value": nodata,
            "raw_min": raw["min"],
            "raw_max": raw["max"],
            "raw_mean": raw["mean"],
            "raw_std": raw["std"],
            "value_scale": scale,
            "scaled_min": scaled["min"],
            "scaled_max": scaled["max"],
            "scaled_mean": scaled["mean"],
            "scaled_std": scaled["std"],
            "bounds_json": list(geographic_bounds) if geographic_bounds is not None else [],
            "transform_json": affine,
            "classification_json": build_classification(scaled["min"], scaled["max"]),
            "metadata_json": {
                "crs": crs_string,
                "width": width,
                "height": height,
                "source": "pre_loaded",
                "status": options["status"],
                "period": scenario,
                "nodata_value": nodata,
                "pixel_size_x": pixel_x,
                "pixel_size_y": pixel_y,
                "scale_factor": scale,
                "raster_rel_path": relative_path,
                "stored_file_name": destination.name,
                "valid_pixel_count": int(valid.sum()),
                "original_file_name": tif.name,
                "source_relative_path": str(tif.relative_to(root)),
            },
            "is_active": True,
            "_src_tif": tif,
            "_dest": destination,
            "_needs_copy": True,
        }
