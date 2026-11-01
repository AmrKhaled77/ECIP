"""Import the مراكز from a .gdb into PostGIS."""
import re
import unicodedata

import pyogrio
import shapely
from django.apps import apps
from django.contrib.gis.geos import GEOSGeometry
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify

from apps.climate_api.api.markaz.conf import GOVERNORATE_MODEL
from apps.climate_api.models.markaz import Markaz

AREA_CRS = "EPSG:6933"  # equal-area, for km² (geographic degrees can't give areas)


def normalize(text) -> str:
    """Make Arabic / English names comparable: no diacritics, unified letter forms, no 'محافظة'."""
    s = unicodedata.normalize("NFKC", str(text or "")).strip().lower()
    s = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", s)  # tashkeel + tatweel
    s = re.sub(r"[أإآٱ]", "ا", s).replace("ى", "ي").replace("ة", "ه")
    s = re.sub(r"^(محافظة|محافظه|مدينة|مدينه|governorate of|governorate)\s+", "", s)
    return re.sub(r"[^\w]+", "", s)  # keeps Arabic + latin letters/digits


def to_multipolygon(geom):
    """Repair a geometry and return a MultiPolygon, or None if nothing polygonal is left."""
    if geom is None or geom.is_empty:
        return None
    geom = shapely.make_valid(geom)
    parts = [p for p in shapely.get_parts(geom) if p.geom_type in ("Polygon", "MultiPolygon") and not p.is_empty]
    polys = []
    for p in parts:
        polys.extend(shapely.get_parts(p))
    polys = [p for p in polys if p.geom_type == "Polygon" and p.area > 0]
    return shapely.multipolygons(polys) if polys else None


class Command(BaseCommand):
    help = "Import markaz polygons from a .gdb (run `inspect_gdb` first to find the field names)."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--layer", help="Layer name (required if the .gdb has several)")
        parser.add_argument("--name-ar-field", required=True)
        parser.add_argument("--name-en-field", help="Optional English name field")
        parser.add_argument("--governorate-field", required=True, help="Field holding the governorate name or code")
        parser.add_argument("--id-field", help="Unique id field (default: the .gdb OBJECTID)")
        parser.add_argument("--source-crs", help="Override if the layer has no CRS, e.g. EPSG:22992")
        parser.add_argument("--skip-unmatched", action="store_true", help="Skip rows whose governorate isn't found")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, path, layer, dry_run, skip_unmatched, **o):
        try:
            layers = pyogrio.list_layers(path)
            layer = layer or (layers[0][0] if len(layers) == 1 else None)
            if not layer:
                raise CommandError("The .gdb has several layers; choose one with --layer: " + ", ".join(l[0] for l in layers))
            gdf = pyogrio.read_dataframe(path, layer=layer, fid_as_index=True)
        except CommandError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise CommandError(f"Could not read {path}: {exc}") from exc

        for field in filter(None, [o["name_ar_field"], o["name_en_field"], o["governorate_field"], o["id_field"]]):
            if field not in gdf.columns:
                raise CommandError(f"Field '{field}' not found. Available: {', '.join(gdf.columns.drop('geometry'))}")

        if o["source_crs"]:
            gdf = gdf.set_crs(o["source_crs"], allow_override=True)
        if gdf.crs is None:
            raise CommandError("The layer has no CRS. Pass --source-crs (e.g. EPSG:22992 or EPSG:32636).")

        # ---- geometry: reproject, repair, force MultiPolygon, compute area ----
        gdf = gdf.to_crs(4326)
        gdf["_geom"] = [to_multipolygon(g) for g in gdf.geometry.values]
        no_geom = int(gdf["_geom"].isna().sum())
        gdf = gdf[gdf["_geom"].notna()].copy()
        areas = gdf.set_geometry("_geom", crs=4326).to_crs(AREA_CRS).area / 1e6

        # ---- governorate matching ----
        Governorate = apps.get_model(GOVERNORATE_MODEL)
        lookup = {}
        for g in Governorate.objects.all():
            for key in (g.name_ar, getattr(g, "name_en", ""), g.code):
                if key:
                    lookup.setdefault(normalize(key), g)

        rows, unmatched = [], {}
        for fid, row in gdf.iterrows():
            gov = lookup.get(normalize(row[o["governorate_field"]]))
            if gov is None:
                unmatched[str(row[o["governorate_field"]])] = unmatched.get(str(row[o["governorate_field"]]), 0) + 1
                continue
            rows.append((fid, row, gov))

        self.stdout.write(f"Rows read: {len(gdf) + no_geom}  | no usable geometry: {no_geom}  | matched to a governorate: {len(rows)}")
        if unmatched:
            self.stdout.write(self.style.WARNING("Governorate values with no match (fix the names/codes or the Governorate table):"))
            for name, n in sorted(unmatched.items(), key=lambda kv: -kv[1]):
                self.stdout.write(f"   {name!r}: {n} rows")
            if not skip_unmatched:
                raise CommandError("Unmatched governorates. Fix them, or re-run with --skip-unmatched.")
        small = int((areas < 1).sum())
        self.stdout.write(f"Area km²: min {areas.min():.2f}  median {areas.median():.1f}  max {areas.max():.0f}  ({small} markaz under 1 km²)")
        if dry_run:
            self.stdout.write(self.style.SUCCESS("Dry run: nothing written."))
            return

        created = updated = 0
        with transaction.atomic():
            for fid, row, gov in rows:
                sid = str(row[o["id_field"]] if o["id_field"] else fid)
                name_en = str(row[o["name_en_field"]]).strip() if o["name_en_field"] and row[o["name_en_field"]] else ""
                geom = row["_geom"]
                defaults = dict(
                    governorate=gov,
                    name_ar=str(row[o["name_ar_field"]]).strip(),
                    name_en=name_en,
                    area_km2=float(areas.loc[fid]),
                    geom=GEOSGeometry(shapely.to_wkb(geom, hex=True), srid=4326),
                    centroid=GEOSGeometry(shapely.to_wkb(shapely.point_on_surface(geom), hex=True), srid=4326),
                )
                existing = Markaz.objects.filter(source_object_id=sid).first()
                if existing:
                    for k, v in defaults.items():
                        setattr(existing, k, v)
                    existing.save()
                    updated += 1
                    continue
                base = f"{gov.code}-{slugify(name_en or defaults['name_ar'], allow_unicode=True) or sid}"
                code = base if not Markaz.objects.filter(code=base).exists() else f"{base}-{sid}"
                Markaz.objects.create(source_object_id=sid, code=code, **defaults)
                created += 1
        self.stdout.write(self.style.SUCCESS(f"Done: {created} created, {updated} updated."))
