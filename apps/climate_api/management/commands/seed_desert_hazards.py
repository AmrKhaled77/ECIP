#python manage.py seed_desert_hazards --root "C:\Users\user\coding\Collage courses\graduation project\Final_Data_To Be Uploaded\Drought and Desertification Maps May 15 2026 داتا د وديد النهائية\Telegram Desktop\desert" --drought-year 2024

"""
Django management command: seed desertification and drought GeoTIFF layers
into RiskGeotiffLayer.

Install as:
    <your_app>/management/commands/seed_desert_hazards.py

Ensure these files exist:
    <your_app>/management/__init__.py
    <your_app>/management/commands/__init__.py

Expected input layout (matching the supplied Repomix directory listing):

    <root>/
      desirtification/DR.KHALED/LD2001_05.tif
      desirtification/DR.KHALED/LD2005_09.tif
      desirtification/DR.KHALED/LD2010_14.tif
      desirtification/DR.KHALED/LD2015_19.tif
      desirtification/DR.KHALED/LD2020_24.tif
      DROUGHT/DROUGHT/DROUGHT_HAZ.tif

Taxonomy IDs from the supplied categories table:
    desert (61)
      drought (62)
      desertification (63)

The command stores raster copies under:
    uploads/risk_rasters/pre_loaded/61/<subsector_id>/<year>/

IMPORTANT:
- The supplied metadata identifies land-degradation periods, but does not define
  the meaning of raster classes 1..11 or drought classes 0..6. This command
  therefore stores neutral labels such as "Class 1"; it does not invent meanings.
- Land-degradation `year` is set to the START year in the filename (e.g. 2001_05
  becomes 2001). The full period remains in metadata.
- DROUGHT_HAZ.tif has no year in its filename. Supply --drought-year explicitly.
- Run with --dry-run first.
"""

from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone


SECTOR = {
    "code": "61",
    "name_en": "Desert hierarchy",
    "name_ar": "الصحراء والتصحر",
}

SUBSECTORS = {
    "desertification": {
        "code": "63",
        "name_en": "Desertification",
        "name_ar": "التصحر",
    },
    "drought": {
        "code": "62",
        "name_en": "Drought",
        "name_ar": "الجفاف",
    },
}

HAZARD = {
    "code": "risk",
    "name_en": "Risk Index",
    "name_ar": "مؤشر المخاطر",
}

LAND_DEGRADATION_RE = re.compile(
    r"^LD(?P<start>\d{4})_(?P<end>\d{2}|\d{4})\.tif$",
    re.IGNORECASE,
)

STORAGE_SUBDIR = "uploads/risk_rasters/pre_loaded"

# A neutral palette. The class names remain neutral until the source legend
# or raster attribute table is checked.
CLASS_COLORS = [
    "#22c55e", "#84cc16", "#a3e635", "#d9f99d",
    "#facc15", "#fbbf24", "#f97316", "#ea580c",
    "#ef4444", "#dc2626", "#991b1b", "#7c2d12",
]


def build_classification(values):
    """Build exact-value classes without assigning unsupported meanings."""
    result = []
    for index, value in enumerate(sorted(values)):
        color = CLASS_COLORS[index % len(CLASS_COLORS)]
        result.append({
            "class": int(value),
            "min": float(value),
            "max": float(value),
            "color": color,
            "label_en": f"Class {value}",
        })
    return result


def period_from_filename(filename):
    match = LAND_DEGRADATION_RE.match(filename)
    if not match:
        return None

    start = int(match.group("start"))
    end_text = match.group("end")
    if len(end_text) == 2:
        end = (start // 100) * 100 + int(end_text)
        if end < start:
            end += 100
    else:
        end = int(end_text)

    return start, end


def period_metadata(filename):
    """Return the seeded year and full period from a land-degradation filename."""
    period = period_from_filename(filename)
    if period is None:
        return None
    start_year, end_year = period
    return {
        "year": start_year,
        "period": f"{start_year}-{end_year}",
    }


def identify_subsector(path):
    """Resolve the desert taxonomy from the source directory structure."""
    parts = {part.casefold() for part in path.parts}

    if parts.intersection({"desertification", "desirtification"}):
        return "desertification"
    if "drought" in parts and path.name.casefold() == "drought_haz.tif":
        return "drought"

    return None


class Command(BaseCommand):
    help = "Seed drought and desertification GeoTIFF layers into RiskGeotiffLayer."

    def add_arguments(self, parser):
        parser.add_argument("--root", required=True, help="Root folder containing the supplied raster folders.")
        parser.add_argument("--model", default="climate_api.RiskGeotiffLayer", help="Django app_label.ModelName.")
        parser.add_argument("--drought-year", type=int, required=True,
                            help="Year to associate with DROUGHT_HAZ.tif (not present in its filename).")
        parser.add_argument("--scenario", default="Historical")
        parser.add_argument("--temporal-resolution", default="yearly")
        parser.add_argument("--drought-temporal-resolution", default="unspecified")
        parser.add_argument("--value-scale", type=float, default=1.0)
        parser.add_argument("--nodata", type=float, default=-999999.0,
                            help="Fallback nodata value when the TIFF has no nodata declaration.")
        parser.add_argument("--status", default="stored_not_published")
        parser.add_argument("--storage-root", default=None,
                            help="Directory containing uploads/; defaults to Django BASE_DIR.")
        parser.add_argument("--no-copy", action="store_true", help="Create DB rows without copying TIFF files.")
        parser.add_argument("--replace", action="store_true",
                            help="Delete existing rows for these two subsectors and scenario before seeding.")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            import numpy as np
            import rasterio
            from rasterio.warp import transform_bounds
        except ImportError as exc:
            raise CommandError(
                "Missing geospatial dependencies. Install them with: pip install rasterio numpy"
            ) from exc

        root = Path(options["root"]).expanduser().resolve()
        if not root.is_dir():
            raise CommandError(f"--root is not a directory: {root}")

        try:
            model = apps.get_model(options["model"])
        except (LookupError, ValueError) as exc:
            raise CommandError(f"Invalid --model {options['model']!r}: {exc}") from exc

        storage_root = Path(
            options["storage_root"] or getattr(settings, "BASE_DIR", None) or Path.cwd()
        ).expanduser().resolve()

        # Locate land-degradation period rasters and the drought hazard raster.
        tif_paths = sorted(
            path for path in root.rglob("*")
            if path.is_file() and path.suffix.casefold() in {".tif", ".tiff"}
        )
        candidates = []
        skipped = []

        for tif in tif_paths:
            subsector_name = identify_subsector(tif.relative_to(root))
            if subsector_name == "desertification":
                period = period_metadata(tif.name)
                if period is None:
                    skipped.append(f"{tif}: unrecognized land-degradation filename")
                    continue
                candidates.append({
                    "path": tif,
                    "subsector": SUBSECTORS["desertification"],
                    **period,
                    "temporal_resolution": options["temporal_resolution"],
                })
            elif subsector_name == "drought":
                candidates.append({
                    "path": tif,
                    "subsector": SUBSECTORS["drought"],
                    "year": options["drought_year"],
                    "period": None,
                    "temporal_resolution": options["drought_temporal_resolution"],
                })

        # Avoid processing the same path twice on case-insensitive filesystems.
        unique = {}
        for item in candidates:
            unique[str(item["path"]).lower()] = item
        candidates = list(unique.values())

        if not candidates:
            raise CommandError(
                "No matching rasters found. Expected LDYYYY_YY.tif under "
                "'desirtification' and DROUGHT_HAZ.tif under 'DROUGHT'."
            )

        self._model = model
        rows = []
        for item in candidates:
            try:
                row = self.build_row(
                    item=item,
                    options=options,
                    storage_root=storage_root,
                    np=np,
                    rasterio=rasterio,
                    transform_bounds=transform_bounds,
                )
                rows.append(row)
            except Exception as exc:
                skipped.append(f"{item['path']}: {type(exc).__name__}: {exc}")

        self.stdout.write(f"Prepared {len(rows)} raster layer(s); skipped {len(skipped)}.")
        for message in skipped:
            self.stderr.write(self.style.WARNING(f"Skipped: {message}"))

        if options["dry_run"]:
            for row in rows:
                self.stdout.write(
                    f"{row['subsector_name_en']} | year={row['year']} | "
                    f"scenario={row['scenario']} | file={row['source_file_name']} | "
                    f"CRS={row['crs']} | size={row['width']}x{row['height']} | "
                    f"destination={row['_dest']}"
                )
            self.stdout.write(self.style.SUCCESS("Dry run complete: no DB rows or files were changed."))
            return

        now = timezone.now()
        created = updated = 0

        with transaction.atomic():
            if options["replace"]:
                deleted, _ = model.objects.filter(
                    sector_code=SECTOR["code"],
                    subsector_code__in=[v["code"] for v in SUBSECTORS.values()],
                    hazard_code=HAZARD["code"],
                    scenario=options["scenario"],
                ).delete()
                self.stdout.write(f"Deleted {deleted} existing row(s).")

            for row in rows:
                source = row.pop("_src_tif")
                destination = row.pop("_dest")
                needs_copy = row.pop("_needs_copy")
                existing_pk = row.pop("_existing_pk")
                if options["replace"]:
                    existing_pk = None

                if needs_copy and not options["no_copy"]:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)

                lookup_fields = (
                    "sector_code", "subsector_code", "hazard_code", "year", "scenario"
                )
                lookup = {key: row[key] for key in lookup_fields}
                defaults = {key: value for key, value in row.items() if key not in lookup}
                defaults["updated_at"] = now

                obj = model.objects.filter(**lookup).first()
                if existing_pk is not None:
                    prior_period_row = model.objects.get(pk=existing_pk)
                    if obj is not None and obj.pk != prior_period_row.pk:
                        raise CommandError(
                            "Cannot update desertification period: the start-year "
                            "uniqueness key is already used by another raster."
                        )
                    obj = prior_period_row
                if obj:
                    for key, value in lookup.items():
                        setattr(obj, key, value)
                    for key, value in defaults.items():
                        setattr(obj, key, value)
                    obj.save()
                    updated += 1
                else:
                    model.objects.create(**lookup, **defaults, created_at=now)
                    created += 1

        self.stdout.write(self.style.SUCCESS(
            f"Seeding complete. created={created}, updated={updated}, skipped={len(skipped)}"
        ))

    def build_row(self, item, options, storage_root, np, rasterio, transform_bounds):
        tif = item["path"]
        scale = options["value_scale"]

        with rasterio.open(tif) as src:
            band = src.read(1, masked=True).astype("float64")
            values = band.filled(np.nan)
            valid = ~np.ma.getmaskarray(band) & np.isfinite(values)
            valid_values = values[valid]

            if valid_values.size:
                raw_min = float(valid_values.min())
                raw_max = float(valid_values.max())
                raw_mean = float(valid_values.mean())
                raw_std = float(valid_values.std())
                # The supplied rasters are thematic/classified. Record the
                # observed unique values as neutral classes.
                unique_values = [int(v) for v in np.unique(valid_values)]
            else:
                raw_min = raw_max = raw_mean = raw_std = None
                unique_values = []

            scaled_min = raw_min * scale if raw_min is not None else None
            scaled_max = raw_max * scale if raw_max is not None else None
            scaled_mean = raw_mean * scale if raw_mean is not None else None
            scaled_std = raw_std * abs(scale) if raw_std is not None else None

            bounds = src.bounds
            if src.crs:
                crs_string = src.crs.to_string()
                if src.crs.to_epsg() != 4326:
                    geographic_bounds = list(transform_bounds(
                        src.crs, "EPSG:4326",
                        bounds.left, bounds.bottom, bounds.right, bounds.top
                    ))
                else:
                    geographic_bounds = [
                        bounds.left, bounds.bottom, bounds.right, bounds.top
                    ]
            else:
                crs_string = "UNKNOWN"
                geographic_bounds = [
                    bounds.left, bounds.bottom, bounds.right, bounds.top
                ]

            transform = src.transform
            affine = [transform.a, transform.b, transform.c,
                      transform.d, transform.e, transform.f]
            nodata = float(src.nodata) if src.nodata is not None else options["nodata"]
            width, height, dtype = src.width, src.height, src.dtypes[0]
            pixel_x, pixel_y = abs(transform.a), abs(transform.e)

        sector_id = SECTOR["code"]
        subsector = item["subsector"]
        subsector_id = subsector["code"]
        year = item["year"]

        existing = None
        # Reuse a previous file path on reruns, avoiding duplicate copies.
        existing = self._model.objects.filter(
            sector_code=sector_id,
            subsector_code=subsector_id,
            hazard_code=HAZARD["code"],
            year=year,
            scenario=options["scenario"],
        ).first()
        if existing is None and subsector_id == SUBSECTORS["desertification"]["code"]:
            existing = self._model.objects.filter(
                sector_code=sector_id,
                subsector_code=subsector_id,
                hazard_code=HAZARD["code"],
                scenario=options["scenario"],
                source_file_name=tif.name,
                metadata_json__period=item["period"],
            ).first()

        if existing and existing.raster_file_path:
            old_path = storage_root / existing.raster_file_path
        else:
            old_path = None

        if old_path and old_path.exists():
            relative_path = existing.raster_file_path
            stored_name = Path(relative_path).name
            needs_copy = False
        else:
            stored_name = (
                f"{sector_id}_{year}_{tif.stem.lower()}_{uuid.uuid4().hex[:12]}.tif"
            )
            relative_path = (
                f"{STORAGE_SUBDIR}/{sector_id}/{subsector_id}/{year}/{stored_name}"
            )
            needs_copy = True

        return {
            "sector_code": sector_id,
            "sector_name_ar": SECTOR["name_ar"],
            "sector_name_en": SECTOR["name_en"],
            "subsector_code": subsector_id,
            "subsector_name_ar": subsector["name_ar"],
            "subsector_name_en": subsector["name_en"],
            "hazard_code": HAZARD["code"],
            "hazard_name_ar": HAZARD["name_ar"],
            "hazard_name_en": HAZARD["name_en"],
            "year": year,
            "scenario": options["scenario"],
            "temporal_resolution": item["temporal_resolution"],
            "source_file_name": tif.name,
            "raster_file_path": relative_path,
            "preview_url": "",
            "crs": crs_string,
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
            "classification_json": build_classification(unique_values),
            "metadata_json": {
                "crs": crs_string,
                "phase": 2,
                "width": width,
                "height": height,
                "source": "pre_loaded",
                "status": options["status"],
                "nodata_value": nodata,
                "pixel_size_x": pixel_x,
                "pixel_size_y": pixel_y,
                "scale_factor": scale,
                "raster_rel_path": relative_path,
                "stored_file_name": stored_name,
                "valid_pixel_count": int(valid.sum()),
                "original_file_name": tif.name,
                "period": item["period"],
                "class_values": unique_values,
                "class_labels_note": "Neutral class labels; consult the source legend for meanings.",
            },
            "is_active": True,
            "_src_tif": tif,
            "_dest": storage_root / relative_path,
            "_needs_copy": needs_copy,
            "_existing_pk": existing.pk if existing else None,
        }
