"""Compute one climate value per markaz, variable, and month from NetCDF files."""
import numpy as np
import shapely
from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.climate_api.api.markaz.conf import VARIABLE_MODEL
from apps.climate_api.models.markaz import Markaz, MarkazClimateObservation, MarkazFutureClimateObservation
from apps.climate_api.api.markaz.netcdf import load_variable, open_dataset
from apps.climate_api.api.markaz.zonal import build_weights, zonal_mean, zonal_mode


def parse_pairs(items, cast=str, what="KEY=VALUE"):
    out = {}
    for item in items:
        if "=" not in item:
            raise CommandError(f"Expected {what}, got '{item}'")
        k, v = item.split("=", 1)
        out[k.strip()] = cast(v)
    return out


class Command(BaseCommand):
    help = "Zonal statistics: area-weighted mean (or mode) of NetCDF grid cells inside each markaz."

    def add_arguments(self, p):
        p.add_argument("files", nargs="+", help="NetCDF file(s)")
        p.add_argument("--target", choices=["historical", "future"], required=True)
        p.add_argument("--var-map", action="append", default=[], metavar="FILEVAR=CODE",
                       help="e.g. t2m=tmp. Default: file variables whose name matches a ClimateVariable code")
        p.add_argument("--scale", action="append", default=[], metavar="CODE=FACTOR", help="value * FACTOR (e.g. pre=86400)")
        p.add_argument("--offset", action="append", default=[], metavar="CODE=DELTA", help="value + DELTA, after --scale (e.g. tmp=-273.15)")
        p.add_argument("--method", choices=["mean", "mode"], default="mean")
        p.add_argument("--mode-decimals", type=int, default=None, help="Round before taking the mode (continuous data)")
        p.add_argument("--resample", choices=["mean", "sum"], help="Aggregate daily/sub-monthly data to months")
        p.add_argument("--governorate", help="Only markaz of these governorate codes (comma-separated)")
        p.add_argument("--source", default="")
        p.add_argument("--data-mode", default="", help="historical only")
        p.add_argument("--scenario-family", default="", help="future only")
        p.add_argument("--scenario", default="", help="future only (required)")
        p.add_argument("--model-name", default="", help="future only")
        p.add_argument("--ensemble-member", default="", help="future only")
        p.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **o):
        if o["target"] == "future" and not o["scenario"]:
            raise CommandError("--scenario is required for --target future")
        Variable = apps.get_model(VARIABLE_MODEL)
        var_map = parse_pairs(o["var_map"], what="FILEVAR=CODE")
        scale = parse_pairs(o["scale"], float, "CODE=FACTOR")
        offset = parse_pairs(o["offset"], float, "CODE=DELTA")

        qs = Markaz.objects.only("id", "geom")
        if o["governorate"]:
            qs = qs.filter(governorate__code__in=o["governorate"].split(","))
        markaz = list(qs.order_by("id"))
        if not markaz:
            raise CommandError("No markaz in the database (run import_markaz first).")
        polys = [shapely.from_wkb(bytes(m.geom.wkb)) for m in markaz]
        self.stdout.write(f"{len(markaz)} markaz loaded")

        total = 0
        for path in o["files"]:
            ds = open_dataset(path)
            mapping = var_map or {v: v for v in ds.data_vars}
            for file_var, code in mapping.items():
                variable = Variable.objects.filter(code__iexact=code).first()
                if variable is None:
                    self.stdout.write(f"  skip '{file_var}': no ClimateVariable with code '{code}'")
                    continue
                grid = load_variable(ds, file_var, o["resample"])
                values = grid.values * scale.get(code, scale.get(code.lower(), 1.0)) + offset.get(code, offset.get(code.lower(), 0.0))
                valid = np.isfinite(values).any(axis=0)
                weights = build_weights(polys, grid.lon, grid.lat, valid.reshape(grid.shape))

                n_fallback = sum(w.fallback for w in weights)
                sub_cell = sum(w.n_cells == 1 for w in weights)
                self.stdout.write(
                    f"  {path} :: {file_var} -> {variable.code}  grid {grid.shape[0]}x{grid.shape[1]}, {values.shape[0]} months  | "
                    f"{sub_cell} markaz fit inside a single cell, {n_fallback} use the nearest-cell fallback"
                )

                objs = []
                for m, w in zip(markaz, weights):
                    series = zonal_mean(values, w) if o["method"] == "mean" else zonal_mode(values, w, o["mode_decimals"])
                    for t in np.flatnonzero(np.isfinite(series)):
                        common = dict(
                            markaz_id=m.id, variable=variable, year=int(grid.years[t]), month=int(grid.months[t]),
                            value=float(series[t]), method=o["method"], cells=w.n_cells, coverage=round(w.coverage, 4), source=o["source"],
                        )
                        if o["target"] == "historical":
                            objs.append(MarkazClimateObservation(**common, data_mode=o["data_mode"]))
                        else:
                            objs.append(MarkazFutureClimateObservation(
                                **common, scenario_family=o["scenario_family"], scenario=o["scenario"],
                                model_name=o["model_name"], ensemble_member=o["ensemble_member"],
                            ))

                if not o["dry_run"]:
                    self._upsert(objs, o["target"])
                total += len(objs)
                self.stdout.write(f"    {len(objs)} values {'computed' if o['dry_run'] else 'written'}")
            ds.close()
        self.stdout.write(self.style.SUCCESS(f"Total: {total} values{' (dry run, nothing saved)' if o['dry_run'] else ''}"))

    @staticmethod
    def _upsert(objs, target):
        if not objs:
            return
        model = type(objs[0])
        unique = (
            ["markaz", "variable", "year", "month", "source", "data_mode"]
            if target == "historical"
            else ["markaz", "variable", "scenario_family", "scenario", "model_name", "ensemble_member", "year", "month"]
        )
        with transaction.atomic():
            model.objects.bulk_create(
                objs, batch_size=5000, update_conflicts=True,
                unique_fields=unique, update_fields=["value", "method", "cells", "coverage"],
            )
