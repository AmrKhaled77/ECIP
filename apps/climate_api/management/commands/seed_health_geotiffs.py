 #python manage.py seed_health_geotiffs --root "C:\Users\user\coding\Collage courses\graduation project\Final_Data_To Be Uploaded\health" --model climate_api.RiskGeotiffLayer
"""
Django management command: seed health GeoTIFF layers into RiskGeotiffLayer,
producing rows in the same shape as your UI uploads (phase 2 / user_upload).

Install at:  <your_app>/management/commands/seed_health_geotiffs.py
(make sure management/ and management/commands/ both contain __init__.py)

Usage:
    python manage.py seed_health_geotiffs --root /data/health --model risk.RiskGeotiffLayer --dry-run
    python manage.py seed_health_geotiffs --root /data/health --model risk.RiskGeotiffLayer

Expected layout under --root:
    Best_2030-2100 health/<DiseaseFolder>/Output_TIF/<Disease>_Prediction_<YEAR>.tif
    Worst_2030_2100 health/<DiseaseFolder>/Output_TIF/<Disease>_Prediction_<YEAR>.tif

Each TIFF is copied to
    <storage-root>/uploads/risk_rasters/user_uploads/<sector_id>/<subsector_id>/<year>/<sector_id>_<year>_<stem>_<hex12>.tif
and raster_file_path stores the part starting at "uploads/...".

Requires: rasterio, numpy
"""
import re
import shutil
import uuid
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

# --------------------------------------------------------------------------
# Taxonomy, ids from your categories table
#   69 health  ->  77 health_vector_diseases  ->  78..84 diseases
# sector_code    = id of the sector row                (69)
# subsector_code = id of the deepest category (disease) (78..84)
# hazard_code    = "risk" (same as existing uploads)
# --------------------------------------------------------------------------
SECTOR = {"code": "69", "name_en": "Health hierarchy", "name_ar": "الصحة"}

HAZARD = {"code": "risk", "name_en": "Risk Index", "name_ar": "مؤشر المخاطر"}

# key = lowercase file prefix (before "_Prediction_")
DISEASES = {
    "dengue_fever":   {"id": "78", "name_en": "Dengue Fever",   "name_ar": "حمى الضنك"},
    "faschioliasis":  {"id": "79", "name_en": "Faschioliasis",  "name_ar": "الفاشيولا"},
    "filaria":        {"id": "80", "name_en": "Filaria",        "name_ar": "الفيلاريا"},
    "leishmaniasis":  {"id": "81", "name_en": "Leishmaniasis",  "name_ar": "اللشمانيا"},
    "malaria":        {"id": "82", "name_en": "Malaria",        "name_ar": "الملاريا"},
    "schistosmiasis": {"id": "83", "name_en": "Schistosmiasis", "name_ar": "البلهارسيا"},
    "tracoma":        {"id": "84", "name_en": "Tracoma",        "name_ar": "التراكوما"},
}

FILENAME_RE = re.compile(r"^(?P<disease>.+?)_Prediction_(?P<year>\d{4})\.tif$", re.IGNORECASE)

CLASS_STYLE = [
    ("Very Low", "#22c55e"),
    ("Low", "#84cc16"),
    ("Moderate", "#facc15"),
    ("High", "#f97316"),
    ("Very High", "#dc2626"),
]

STORAGE_SUBDIR = "uploads/risk_rasters/pre_loaded"


def build_classification(vmin, vmax):
    """5 equal-interval classes over the scaled min..max (same as the UI uploads)."""
    if vmin is None or vmax is None or vmax <= vmin:
        vmin, vmax = 0.0, 1.0
    step = (vmax - vmin) / len(CLASS_STYLE)
    out = []
    for i, (label, color) in enumerate(CLASS_STYLE):
        lo = vmin + i * step
        hi = vmax if i == len(CLASS_STYLE) - 1 else vmin + (i + 1) * step
        out.append({"class": i + 1, "min": round(lo, 6), "max": round(hi, 6),
                    "color": color, "label_en": label})
    return out


class Command(BaseCommand):
    help = "Seed health (vector disease) GeoTIFF layers into RiskGeotiffLayer."

    def add_arguments(self, parser):
        parser.add_argument("--root", required=True, help="Folder containing the 'Best_...' and 'Worst_...' dirs")
        parser.add_argument("--model", default="risk.RiskGeotiffLayer", help="app_label.ModelName")
        parser.add_argument("--best-scenario", default="SSP1-2.6", help="Scenario value for the Best folders")
        parser.add_argument("--worst-scenario", default="SSP5-8.5", help="Scenario value for the Worst folders")
        parser.add_argument("--temporal-resolution", default="yearly")
        parser.add_argument("--value-scale", type=float, default=1.0)
        parser.add_argument("--nodata", type=float, default=-999999.0,
                            help="Fallback nodata if the TIFF doesn't declare one")
        parser.add_argument("--status", default="stored_not_published",
                            help="metadata_json.status (default matches UI uploads)")
        parser.add_argument("--storage-root", default=None,
                            help="Folder that 'uploads/...' lives under (default: settings.BASE_DIR)")
        parser.add_argument("--no-copy", action="store_true",
                            help="Don't copy TIFFs into storage (DB rows only)")
        parser.add_argument("--replace", action="store_true",
                            help="Delete existing rows for these sector/subsector/scenario first")
        parser.add_argument("--dry-run", action="store_true")

    # ------------------------------------------------------------------
    def handle(self, *args, **o):
        root = Path(o["root"]).resolve()
        if not root.is_dir():
            raise CommandError(f"--root not found: {root}")
        try:
            Model = apps.get_model(o["model"])
        except (LookupError, ValueError) as e:
            raise CommandError(f"Bad --model: {e}")

        # Files go under the project root (the folder that contains "uploads/"), e.g. ...\backend\ECIP
        storage_root = Path(o["storage_root"] or getattr(settings, "BASE_DIR", "") or Path.cwd()).resolve()
        self.stdout.write(f"Storage root: {storage_root}")
        scenarios = {"best": o["best_scenario"], "worst": o["worst_scenario"]}

        tifs = sorted(p for p in root.rglob("*.tif") if p.parent.name.lower() == "output_tif")
        if not tifs:
            raise CommandError("No .tif files found inside any 'Output_TIF' folder.")

        rows, skipped = [], []
        for tif in tifs:
            rel = tif.relative_to(root)
            scenario = next((v for k, v in scenarios.items() if rel.parts[0].lower().startswith(k)), None)
            m = FILENAME_RE.match(tif.name)
            disease = DISEASES.get(m.group("disease").lower()) if m else None
            if not (scenario and m and disease):
                skipped.append(str(rel))
                continue
            try:
                rows.append(self.build_row(Model, tif, scenario, disease, int(m.group("year")),
                                           o, storage_root))
            except Exception as e:
                skipped.append(f"{rel}  ({type(e).__name__}: {e})")

        self.stdout.write(f"Parsed {len(rows)} layers, skipped {len(skipped)}.")
        for s in skipped:
            self.stderr.write(self.style.WARNING(f"  skipped: {s}"))

        if o["dry_run"]:
            for r in rows[:3]:
                self.stdout.write(str({k: r[k] for k in (
                    "sector_code", "subsector_code", "hazard_code", "year", "scenario",
                    "source_file_name", "raster_file_path", "crs", "dtype", "width", "height",
                    "nodata_value", "raw_min", "raw_max", "raw_mean", "raw_std", "bounds_json")}))
                self.stdout.write(f"  -> would save to: {r['_dest']}")
            self.stdout.write(self.style.SUCCESS("Dry run: nothing written or copied."))
            return

        now = timezone.now()
        created = updated = 0
        with transaction.atomic():
            if o["replace"]:
                n, _ = Model.objects.filter(
                    sector_code=SECTOR["code"],
                    subsector_code__in=[d["id"] for d in DISEASES.values()],
                    scenario__in=list(scenarios.values()),
                ).delete()
                self.stdout.write(f"Deleted {n} existing rows.")
            for r in rows:
                src_tif = r.pop("_src_tif")
                dest = r.pop("_dest")
                needs_copy = r.pop("_needs_copy")
                if needs_copy and not o["no_copy"]:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_tif, dest)
                lookup = {k: r[k] for k in ("sector_code", "subsector_code", "hazard_code", "year", "scenario")}
                defaults = {k: v for k, v in r.items() if k not in lookup}
                defaults["updated_at"] = now
                obj = Model.objects.filter(**lookup).first()
                if obj:
                    for k, v in defaults.items():
                        setattr(obj, k, v)
                    obj.save()
                    updated += 1
                else:
                    Model.objects.create(**lookup, **defaults, created_at=now)
                    created += 1
        self.stdout.write(self.style.SUCCESS(f"Done. created={created} updated={updated}"))

    # ------------------------------------------------------------------
    def build_row(self, Model, tif, scenario, disease, year, o, storage_root):
        import numpy as np
        import rasterio
        from rasterio.warp import transform_bounds

        scale = o["value_scale"]
        with rasterio.open(tif) as src:
            band = src.read(1, masked=True).astype("float64")
            vals = band.filled(np.nan)
            valid = ~np.ma.getmaskarray(band) & np.isfinite(vals)
            v = vals[valid]
            if v.size:
                raw = dict(min=float(v.min()), max=float(v.max()),
                           mean=float(v.mean()), std=float(v.std()))  # population std
            else:
                raw = dict(min=None, max=None, mean=None, std=None)
            sc = {k: (x * scale if x is not None else None) for k, x in raw.items()}

            t = src.transform
            b = src.bounds
            if src.crs and src.crs.to_epsg() != 4326:
                bounds = list(transform_bounds(src.crs, "EPSG:4326", b.left, b.bottom, b.right, b.top))
                crs_str = src.crs.to_string()
            else:
                bounds = [b.left, b.bottom, b.right, b.top]
                crs_str = src.crs.to_string() if src.crs else "EPSG:4326"
            nodata = float(src.nodata) if src.nodata is not None else o["nodata"]
            width, height, dtype = src.width, src.height, src.dtypes[0]
            px, py = abs(t.a), abs(t.e)
            affine = [t.a, t.b, t.c, t.d, t.e, t.f]

        sector_id, sub_id = SECTOR["code"], disease["id"]

        # Reuse the stored file on re-runs so we don't pile up duplicate copies.
        existing = Model.objects.filter(
            sector_code=sector_id, subsector_code=sub_id,
            hazard_code=HAZARD["code"], year=year, scenario=scenario).first()
        if existing and existing.raster_file_path and \
                (storage_root / existing.raster_file_path).exists():
            rel_path = existing.raster_file_path
            stored_name = Path(rel_path).name
            needs_copy = False
        else:
            stored_name = f"{sector_id}_{year}_{tif.stem.lower()}_{uuid.uuid4().hex[:12]}.tif"
            rel_path = f"{STORAGE_SUBDIR}/{sector_id}/{sub_id}/{year}/{stored_name}"
            needs_copy = True

        return dict(
            sector_code=sector_id, sector_name_ar=SECTOR["name_ar"], sector_name_en=SECTOR["name_en"],
            subsector_code=sub_id, subsector_name_ar=disease["name_ar"], subsector_name_en=disease["name_en"],
            hazard_code=HAZARD["code"], hazard_name_ar=HAZARD["name_ar"], hazard_name_en=HAZARD["name_en"],
            year=year, scenario=scenario, temporal_resolution=o["temporal_resolution"],
            source_file_name=tif.name,
            raster_file_path=rel_path,
            preview_url="",
            crs=crs_str, dtype=dtype, width=width, height=height,
            pixel_size_x=px, pixel_size_y=py, nodata_value=nodata,
            raw_min=raw["min"], raw_max=raw["max"], raw_mean=raw["mean"], raw_std=raw["std"],
            value_scale=scale,
            scaled_min=sc["min"], scaled_max=sc["max"], scaled_mean=sc["mean"], scaled_std=sc["std"],
            bounds_json=bounds,                       # [west, south, east, north] in EPSG:4326
            transform_json=affine,                    # [a, b, c, d, e, f]
            classification_json=build_classification(sc["min"], sc["max"]),
            metadata_json={
                "crs": crs_str, "phase": 2, "width": width, "height": height,
                "source": "user_upload", "status": o["status"],
                "nodata_value": nodata, "pixel_size_x": px, "pixel_size_y": py,
                "scale_factor": scale, "raster_rel_path": rel_path,
                "stored_file_name": stored_name, "valid_pixel_count": int(valid.sum()),
                "original_file_name": tif.name,
            },
            is_active=True,
            _src_tif=tif, _dest=storage_root / rel_path, _needs_copy=needs_copy,
        )