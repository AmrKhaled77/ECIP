
# python manage.py seed_bio_geotiffs --root "C:\Users\user\coding\Collage courses\graduation project\Final_Data_To Be Uploaded\Dr_Kareem biodiverse" --model climate_api.RiskGeotiffLayer  

import re
import shutil
import uuid
from pathlib import Path

import numpy as np
import rasterio

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from rasterio.warp import transform_bounds


SECTOR = {
    "code": "47",
    "name_en": "Biodiversity hierarchy",
    "name_ar": "التنوع البيولوجي",
}

HAZARD = {
    "code": "risk",
    "name_en": "Risk Index",
    "name_ar": "مؤشر المخاطر",
}

# IDs from the supplied categories table.
SPECIES = {
    "avicennia marina": {
        "id": "48",
        "name_en": "Avicennia marina",
        "name_ar": "Avicennia marina",
    },
    "capra nubiana": {
        "id": "49",
        "name_en": "Capra nubiana",
        "name_ar": "Capra nubiana",
    },
    "dugong dugon": {
        "id": "50",
        "name_en": "Dugong dugon",
        "name_ar": "Dugong dugon",
    },
    "falco concolor": {
        "id": "51",
        "name_en": "Falco concolor",
        "name_ar": "Falco concolor",
    },
    "gazella dorcas": {
        "id": "52",
        "name_en": "Gazella dorcas",
        "name_ar": "Gazella dorcas",
    },
    "medemia argun": {
        "id": "53",
        "name_en": "Medemia argun",
        "name_ar": "Medemia argun",
    },
    "pancratium arabicum": {
        "id": "54",
        "name_en": "Pancratium arabicum",
        "name_ar": "Pancratium arabicum",
    },
    "primula boveana": {
        "id": "55",
        "name_en": "Primula boveana",
        "name_ar": "Primula boveana",
    },
    "rosa arabica": {
        "id": "56",
        "name_en": "Rosa arabica",
        "name_ar": "Rosa arabica",
    },
    "uromastyx aegyptia": {
        "id": "57",
        "name_en": "Uromastyx aegyptia",
        "name_ar": "Uromastyx aegyptia",
    },
}

CLASS_STYLE = [
    ("Very Low", "#22c55e"),
    ("Low", "#84cc16"),
    ("Moderate", "#facc15"),
    ("High", "#f97316"),
    ("Very High", "#dc2626"),
]

STORAGE_SUBDIR = "uploads/risk_rasters/pre_loaded"

# Match the actual directory/file naming conventions in the XML.
LAYER_PATTERNS = [
    ("probability_classes", re.compile(
        r"(?:probability|propability|probabity)[\s_]*class(?:es|ess)?", re.I
    )),
    ("optimal_range", re.compile(r"optimal[\s_]*range", re.I)),
    ("suitability", re.compile(r"suitability|sutability", re.I)),
    ("probability", re.compile(
        r"(?:probability|propability|probabity)", re.I
    )),
]
# Files named Gain, Loss, Stable, Merge_all or Changes are
# vector shapefile datasets in the supplied inventory, not TIFF layers.
# They are intentionally not imported by this raster-only command.


def normalize(value):
    return re.sub(r"[\s_-]+", " ", value.strip().lower())


def identify_species(path):
    """
    Identify a species from its directory names.
    Match the longest known species name first.
    """
    parts = [normalize(p) for p in path.parts]

    for name in sorted(SPECIES, key=len, reverse=True):
        if any(name == part for part in parts):
            return SPECIES[name]

    return None


def identify_period(path):
    """
    Current data are stored as 2024; future datasets use their forecast year.
    """
    parts = [normalize(p) for p in path.parts]

    for part in parts:
        if part == "current":
            return 2024, "2024"

        match = re.fullmatch(r"(2050|2070)", part)
        if match:
            return int(match.group(1)), match.group(1)

    # Some filenames contain the year even when the directory is
    # inconsistent, e.g. Probability_2050.tif.
    match = re.search(r"(2050|2070)", path.stem, re.I)
    if match:
        return int(match.group(1)), match.group(1)

    if re.search(r"current", path.stem, re.I):
        return 2024, "2024"

    # Files such as Probability_50.tif are ambiguous.
    # Do not silently interpret 50 as 2050.
    return None


def identify_layer(path):
    text = normalize(" ".join(path.parts[-3:]) + " " + path.stem)

    for layer_type, pattern in LAYER_PATTERNS:
        if pattern.search(text):
            return layer_type

    # Risk/Gain/Loss/Stable shapefile outputs are not raster layers
    # described by the supported classification patterns.
    return None


def identify_scenario(path):
    """Classify a raster scenario from its filename."""
    filename = normalize(path.stem)
    path_text = normalize(" ".join(path.parts))

    if re.search(
        r"\b(?:probability|propability|probabity|prob) "
        r"clas(?:s(?:es|ess)?)?\b",
        path_text,
    ):
        return "probability_classes"
    if re.search(r"\boptimal range\b", path_text):
        return "optimal_range"
    if re.search(r"\b(?:suitability|sutability)\b", path_text):
        return "suitability"
    if re.search(
        r"\b(?:probability|propability|probabity)\b",
        filename,
    ) or re.search(
        r"\b(?:probability|propability|probabity)\b",
        path_text,
    ):
        return "probability"

    return None


def select_unique_scenario_rows(rows):
    """Keep one preferred raster for each database-unique scenario key."""
    ordered_rows = sorted(
        rows,
        key=lambda row: (
            row["sector_code"],
            row["subsector_code"],
            row["hazard_code"],
            row["year"],
            row["scenario"],
            row["metadata_json"]["layer_type"] != row["scenario"],
            row["source_file_name"].casefold(),
        ),
    )
    selected = {}
    skipped = []

    for row in ordered_rows:
        key = (
            row["sector_code"],
            row["subsector_code"],
            row["hazard_code"],
            row["year"],
            row["scenario"],
        )
        kept = selected.get(key)
        if kept is None:
            selected[key] = row
            continue

        skipped.append(
            f"Duplicate scenario {key}: {row['source_file_name']} "
            f"(kept {kept['source_file_name']})"
        )

    return list(selected.values()), skipped


def build_classification(vmin, vmax):
    if vmin is None or vmax is None or vmax <= vmin:
        vmin, vmax = 0.0, 1.0

    step = (vmax - vmin) / len(CLASS_STYLE)
    result = []

    for i, (label, color) in enumerate(CLASS_STYLE):
        low = vmin + i * step
        high = (
            vmax
            if i == len(CLASS_STYLE) - 1
            else vmin + (i + 1) * step
        )

        result.append({
            "class": i + 1,
            "min": round(low, 6),
            "max": round(high, 6),
            "color": color,
            "label_en": label,
        })

    return result


class Command(BaseCommand):
    help = "Seed biodiversity GeoTIFF layers into RiskGeotiffLayer."

    def add_arguments(self, parser):
        parser.add_argument("--root", required=True)
        parser.add_argument(
            "--model",
            default="risk.RiskGeotiffLayer",
            help="Django app_label.ModelName",
        )
        parser.add_argument(
            "--storage-root",
            default=None,
            help="Directory containing uploads/ (defaults to BASE_DIR)",
        )
        parser.add_argument("--temporal-resolution", default="yearly")
        parser.add_argument("--value-scale", type=float, default=1.0)
        parser.add_argument("--nodata", type=float, default=-999999.0)
        parser.add_argument(
            "--status",
            default="stored_not_published",
        )
        parser.add_argument(
            "--no-copy",
            action="store_true",
            help="Create/update DB rows without copying TIFF files",
        )
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Delete existing biodiversity rows for discovered periods",
        )
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        root = Path(options["root"]).resolve()

        if not root.is_dir():
            raise CommandError(f"--root is not a directory: {root}")

        try:
            Model = apps.get_model(options["model"])
        except (LookupError, ValueError) as exc:
            raise CommandError(f"Invalid --model: {exc}") from exc

        storage_root = Path(

            options["storage_root"]
            or getattr(settings, "BASE_DIR", Path.cwd())
        ).resolve()

        self.stdout.write(f"Source root: {root}")
        self.stdout.write(f"Storage root: {storage_root}")

        tifs = sorted(
            p for p in root.rglob("*")
            if p.is_file() and p.suffix.lower() == ".tif"
            and not p.name.lower().endswith((".ovr",))
        )

        if not tifs:
            raise CommandError(f"No TIFF files found under {root}")

        rows = []
        skipped = []

        for tif in tifs:
            species = identify_species(tif.relative_to(root))

            # Check the root as well, because some layouts place the
            # species name in the root directory itself.
            if species is None:
                species = identify_species(tif)

            period = identify_period(tif.relative_to(root))
            layer_type = identify_layer(tif.relative_to(root))
            scenario = identify_scenario(tif)

            if not species or not period or not layer_type or not scenario:
                skipped.append(
                    f"{tif.relative_to(root)} "
                    f"(species={bool(species)}, period={period}, "
                    f"layer={layer_type}, scenario={scenario})"
                )
                continue

            year, period_label = period

            try:
                rows.append(
                    self.build_row(
                        Model=Model,
                        tif=tif,
                        species=species,
                        year=year,
                        period_label=period_label,
                        scenario=scenario,
                        layer_type=layer_type,
                        options=options,
                        storage_root=storage_root,
                    )
                )
            except Exception as exc:
                skipped.append(
                    f"{tif.relative_to(root)} "
                    f"({type(exc).__name__}: {exc})"
                )

        unique_rows, duplicate_skips = select_unique_scenario_rows(rows)
        skipped.extend(duplicate_skips)

        self.stdout.write(
            f"Ready to seed {len(unique_rows)} layers; skipped {len(skipped)}."
        )

        for item in skipped:
            self.stderr.write(self.style.WARNING(f"Skipped: {item}"))

        if options["dry_run"]:
            for row in unique_rows:
                self.stdout.write(
                    f"{row['subsector_code']} | "
                    f"{row['year']} | "
                    f"{row['scenario']} | "
                    f"{row['metadata_json']['layer_type']} | "
                    f"{row['source_file_name']} | "
                    f"{row['raster_file_path']}"
                )

            self.stdout.write(
                self.style.SUCCESS("Dry run: nothing saved or copied.")
            )
            return

        now = timezone.now()
        created = updated = 0

        with transaction.atomic():
            if options["replace"]:
                years = {row["year"] for row in unique_rows}
                subsector_ids = {row["subsector_code"] for row in unique_rows}

                deleted, _ = Model.objects.filter(
                    sector_code=SECTOR["code"],
                    subsector_code__in=subsector_ids,
                    year__in=years,
                    hazard_code=HAZARD["code"],
                ).delete()

                self.stdout.write(f"Deleted {deleted} existing rows.")

            for row in unique_rows:
                src_tif = row.pop("_src_tif")
                destination = row.pop("_dest")
                needs_copy = row.pop("_needs_copy")

                if needs_copy and not options["no_copy"]:
                    destination.parent.mkdir(
                        parents=True, exist_ok=True
                    )
                    shutil.copy2(src_tif, destination)

                lookup = {
                    key: row[key]
                    for key in (
                        "sector_code",
                        "subsector_code",
                        "hazard_code",
                        "year",
                        "scenario",
                    )
                }

                defaults = {
                    key: value
                    for key, value in row.items()
                    if key not in lookup
                }
                defaults["updated_at"] = now

                obj = Model.objects.filter(**lookup).first()

                if obj:
                    for key, value in defaults.items():
                        setattr(obj, key, value)
                    obj.save()
                    updated += 1
                else:
                    Model.objects.create(
                        **lookup,
                        **defaults,
                        created_at=now,
                    )
                    created += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Done. created={created}, updated={updated}, "
                f"skipped={len(skipped)}"
            )
        )

    def build_row(
        self,
        Model,
        tif,
        species,
        year,
        period_label,
        scenario,
        layer_type,
        options,
        storage_root,
    ):
        scale = options["value_scale"]

        with rasterio.open(tif) as src:
            band = src.read(1, masked=True).astype("float64")
            values = band.filled(np.nan)

            valid = (
                ~np.ma.getmaskarray(band)
                & np.isfinite(values)
            )
            data = values[valid]

            if data.size:
                raw = {
                    "min": float(data.min()),
                    "max": float(data.max()),
                    "mean": float(data.mean()),
                    "std": float(data.std()),
                }
            else:
                raw = {
                    "min": None,
                    "max": None,
                    "mean": None,
                    "std": None,
                }

            scaled = {
                key: value * scale if value is not None else None
                for key, value in raw.items()
            }

            bounds = src.bounds

            if src.crs:
                if src.crs.to_epsg() != 4326:
                    geographic_bounds = transform_bounds(
                        src.crs,
                        "EPSG:4326",
                        bounds.left,
                        bounds.bottom,
                        bounds.right,
                        bounds.top,
                    )
                else:
                    geographic_bounds = (
                        bounds.left,
                        bounds.bottom,
                        bounds.right,
                        bounds.top,
                    )

                crs_string = src.crs.to_string()
            else:
                # Do not assume unreferenced rasters are geographic.
                geographic_bounds = None
                crs_string = None

            nodata = (
                float(src.nodata)
                if src.nodata is not None
                else options["nodata"]
            )

            width, height = src.width, src.height
            dtype = src.dtypes[0]
            transform = src.transform
            affine = [
                transform.a, transform.b, transform.c,
                transform.d, transform.e, transform.f,
            ]
            pixel_x = abs(transform.a)
            pixel_y = abs(transform.e)

        sector_id = SECTOR["code"]
        species_id = species["id"]

        existing = Model.objects.filter(
            sector_code=sector_id,
            subsector_code=species_id,
            hazard_code=HAZARD["code"],
            year=year,
            scenario=scenario,
        ).first()

        if (
            existing
            and existing.raster_file_path
            and (storage_root / existing.raster_file_path).is_file()
        ):
            relative_path = existing.raster_file_path
            stored_name = Path(relative_path).name
            needs_copy = False
        else:
            safe_stem = re.sub(
                r"[^a-zA-Z0-9_-]+", "_", tif.stem.lower()
            )
            stored_name = (
                f"{sector_id}_{species_id}_{year}_"
                f"{safe_stem}_{uuid.uuid4().hex[:12]}.tif"
            )
            relative_path = (
                f"{STORAGE_SUBDIR}/{sector_id}/"
                f"{species_id}/{year}/{stored_name}"
            )
            needs_copy = True

        return {
            "sector_code": sector_id,
            "sector_name_ar": SECTOR["name_ar"],
            "sector_name_en": SECTOR["name_en"],
            "subsector_code": species_id,
            "subsector_name_ar": species["name_ar"],
            "subsector_name_en": species["name_en"],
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
            "bounds_json": (
                list(geographic_bounds)
                if geographic_bounds is not None
                else []
            ),
            "transform_json": affine,
            "classification_json": build_classification(
                scaled["min"], scaled["max"]
            ),
            "metadata_json": {
                "crs": crs_string,
                "phase": 2,
                "width": width,
                "height": height,
                "source": "pre_loaded",
                "status": options["status"],
                "layer_type": layer_type,
                "period": period_label,
                "scenario": scenario,
                "nodata_value": nodata,
                "pixel_size_x": pixel_x,
                "pixel_size_y": pixel_y,
                "scale_factor": scale,
                "raster_rel_path": relative_path,
                "stored_file_name": stored_name,
                "valid_pixel_count": int(valid.sum()),
                "original_file_name": tif.name,
            },
            "is_active": True,
            "_src_tif": tif,
            "_dest": storage_root / relative_path,
            "_needs_copy": needs_copy,
        }
