"""Look inside a .gdb BEFORE importing it: layers, CRS, fields, and which field is which."""
import pyogrio
import shapely
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "List the layers and fields of an Esri File Geodatabase (.gdb)."

    def add_arguments(self, parser):
        parser.add_argument("path", help="Path to the .gdb folder (or a .zip of it)")
        parser.add_argument("--layer", help="Layer to describe in detail (default: the only/first layer)")

    def handle(self, *args, path, layer=None, **opts):
        try:
            layers = pyogrio.list_layers(path)
        except Exception as exc:  # noqa: BLE001
            raise CommandError(f"Could not open {path}: {exc}") from exc

        self.stdout.write(self.style.MIGRATE_HEADING("Layers"))
        for name, geom in layers:
            info = pyogrio.read_info(path, layer=name)
            self.stdout.write(f"  {name:<30} {str(geom):<14} {info['features']:>7} features  {info['crs']}")

        layer = layer or layers[0][0]
        gdf = pyogrio.read_dataframe(path, layer=layer, fid_as_index=True)
        self.stdout.write(self.style.MIGRATE_HEADING(f"\nLayer '{layer}'"))
        self.stdout.write(f"  CRS: {gdf.crs}   (the importer reprojects to EPSG:4326)")
        invalid = int((~shapely.is_valid(gdf.geometry.values)).sum())
        empty = int(gdf.geometry.is_empty.sum())
        self.stdout.write(f"  Invalid geometries: {invalid} (repaired on import)   Empty: {empty}")
        self.stdout.write("  The feature id (OBJECTID) is the index; it is NOT listed as a column.\n")

        self.stdout.write(self.style.MIGRATE_HEADING("Fields"))
        for col in gdf.columns.drop("geometry"):
            s = gdf[col]
            n_unique = s.nunique(dropna=True)
            sample = ", ".join(str(v) for v in s.dropna().unique()[:4])
            hint = "  <- few distinct values: a governorate / type field?" if 1 < n_unique <= 40 else ""
            self.stdout.write(f"  {col:<24} {str(s.dtype):<10} {n_unique:>6} distinct, {int(s.isna().sum()):>5} null   e.g. {sample}{hint}")

        self.stdout.write(self.style.MIGRATE_HEADING("\nFirst rows"))
        self.stdout.write(gdf.drop(columns="geometry").head(5).to_string())
