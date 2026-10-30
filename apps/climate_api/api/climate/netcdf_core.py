"""
netcdf_core.py
Dynamic NetCDF helpers (no Django dependency, easy to unit-test).

Handles: any coordinate naming (lat/latitude/nav_lat...), 0-360 or -180..180
longitudes, regular grids / 2D curvilinear grids / station files, any calendar
(incl. noleap/360_day), hourly/daily/monthly data, extra size-1 dims
(height, expver...), unit conversion (K->C, kg m-2 s-1 -> mm, m -> mm, Pa -> hPa...).
"""
import calendar as _cal
import re
from dataclasses import dataclass

import numpy as np
import pandas as pd
import xarray as xr

LAT_UNITS = {"degrees_north", "degree_north", "degree_n", "degrees_n", "degreen", "degreesn"}
LON_UNITS = {"degrees_east", "degree_east", "degree_e", "degrees_e", "degreee", "degreese"}
LAT_NAMES = ("lat", "latitude", "nav_lat", "grid_latitude", "y")
LON_NAMES = ("lon", "longitude", "nav_lon", "grid_longitude", "x")
TIME_NAMES = ("time", "valid_time", "t", "date", "datetime")


# --------------------------------------------------------------------------
# Axes detection
# --------------------------------------------------------------------------
@dataclass
class Axes:
    lat: str
    lon: str
    time: str
    time_dim: str


def _find_spatial(ds, units_set, std_name, names):
    pool = list(ds.coords) + [n for n in ds.data_vars]
    for n in pool:
        a = ds[n].attrs
        if str(a.get("standard_name", "")).lower() == std_name:
            return n
        if str(a.get("units", "")).lower() in units_set:
            return n
    for want in names:
        for n in pool:
            if n.lower() == want:
                return n
    return None


def detect_axes(ds):
    lat = _find_spatial(ds, LAT_UNITS, "latitude", LAT_NAMES)
    lon = _find_spatial(ds, LON_UNITS, "longitude", LON_NAMES)

    time = None
    for n in list(ds.coords):
        v = ds[n]
        if (np.issubdtype(v.dtype, np.datetime64)
                or str(v.attrs.get("standard_name", "")).lower() == "time"
                or str(v.attrs.get("axis", "")).upper() == "T"):
            time = n
            break
    if time is None:
        for want in TIME_NAMES:
            for n in list(ds.coords) + list(ds.data_vars):
                if n.lower() == want:
                    time = n
                    break
            if time:
                break

    missing = [k for k, v in (("lat", lat), ("lon", lon), ("time", time)) if v is None]
    if missing:
        raise ValueError(
            f"Could not detect axes: {', '.join(missing)}. "
            f"Coordinates in file: {list(ds.coords)}"
        )
    return Axes(lat=lat, lon=lon, time=time, time_dim=ds[time].dims[0])


def candidate_variables(ds, axes):
    """Data variables that have a time dim + the spatial dims (skips *_bnds etc.)."""
    spatial = set(ds[axes.lat].dims) | set(ds[axes.lon].dims)
    out = []
    for name, v in ds.data_vars.items():
        if name in (axes.lat, axes.lon, axes.time):
            continue
        if axes.time_dim in v.dims and spatial <= set(v.dims):
            out.append(name)
    return out


def _squeeze_extra(da, keep):
    for d in [d for d in da.dims if d not in keep]:
        if da.sizes[d] == 1:
            da = da.isel({d: 0})
        else:
            raise ValueError(
                f"Variable '{da.name}' has an extra dimension '{d}' of size "
                f"{da.sizes[d]} (e.g. height/level/ensemble). Select one before importing."
            )
    return da


# --------------------------------------------------------------------------
# Time
# --------------------------------------------------------------------------
@dataclass
class TimeInfo:
    years: np.ndarray
    months: np.ndarray
    days: np.ndarray
    hours: np.ndarray
    step_seconds: float
    kind: str          # "subdaily" | "daily" | "monthly"
    calendar: str


def time_info(ds, axes):
    idx = ds.get_index(axes.time_dim)
    years = np.asarray(idx.year, dtype=int)
    months = np.asarray(idx.month, dtype=int)
    days = np.asarray(idx.day, dtype=int)
    hours = np.asarray(idx.hour, dtype=int)

    if len(idx) > 1:
        n = min(len(idx) - 1, 200)
        deltas = [(idx[i + 1] - idx[i]).total_seconds() for i in range(n)]
        step = float(np.median(deltas))
    else:
        step = 30 * 86400.0

    if step < 0.99 * 86400:
        kind = "subdaily"
    elif step <= 1.5 * 86400:
        kind = "daily"
    elif step <= 40 * 86400:
        kind = "monthly"
    else:
        raise ValueError("Time step is coarser than monthly (e.g. annual); not supported.")

    cal = getattr(idx, "calendar", None) or ds[axes.time].encoding.get("calendar") or "standard"
    return TimeInfo(years, months, days, hours, step, kind, str(cal).lower())


def _days_in_month(cal, y, m):
    if cal in ("noleap", "365_day"):
        return [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    if cal in ("all_leap", "366_day"):
        return [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    if cal == "360_day":
        return 30
    return _cal.monthrange(y, m)[1]


# --------------------------------------------------------------------------
# Metadata (scenario / model / member) from attrs, then from the filename
# --------------------------------------------------------------------------
_SCEN_RE = re.compile(r"(ssp\d{3}|rcp\d{2}|historical|hist-[a-z0-9]+)", re.I)
_MEMBER_RE = re.compile(r"r\d+i\d+p\d+f\d+")


def _attr(ds, *names):
    for n in names:
        v = ds.attrs.get(n)
        if v not in (None, ""):
            return str(v)
    return None


def extract_metadata(ds, filename):
    stem = re.sub(r"\.[^.]+$", "", filename)
    tokens = stem.split("_")

    scenario = _attr(ds, "scenario", "experiment_id", "experiment")
    m = _SCEN_RE.search(stem)
    if not scenario and m:
        scenario = m.group(1)

    model = _attr(ds, "cmip6_source_id", "source_id", "model_id", "model", "cmip5_model")
    member = _attr(ds, "variant_label", "parent_variant_label", "realization", "member")
    mm = _MEMBER_RE.search(stem)
    if not member and mm:
        member = mm.group(0)

    if not model and scenario:
        for i, t in enumerate(tokens):
            if t.lower() == scenario.lower() and i >= 1:
                model = tokens[i - 1]
                break

    family = None
    if scenario:
        s = scenario.lower()
        family = "SSP" if s.startswith("ssp") else "RCP" if s.startswith("rcp") else None

    source = _attr(ds, "activity", "mip_era", "dataset", "project")
    if not source:
        source_attr = _attr(ds, "source")
        if source_attr and "\n" not in source_attr and len(source_attr) <= 120:
            source = source_attr

    return {
        "scenario": scenario,
        "scenario_family": family,
        "model_name": model,
        "ensemble_member": member,
        "source": source,
    }


def detect_target(meta, years, current_year):
    s = (meta.get("scenario") or "").lower()
    if s.startswith(("ssp", "rcp")):
        return "future"
    if s.startswith("hist"):
        return "historical"
    return "future" if int(np.min(years)) > current_year else "historical"


# --------------------------------------------------------------------------
# Units
# --------------------------------------------------------------------------
def canon_unit(u):
    if u is None:
        return None
    s = str(u).strip().lower().replace("°", "").replace("º", "").replace(" ", "")
    s = s.replace("**", "").replace("/", "").replace(".", "")
    table = {
        "k": "k", "kelvin": "k",
        "c": "c", "degc": "c", "celsius": "c", "degreec": "c", "degreesc": "c",
        "degreecelsius": "c", "degreescelsius": "c",
        "kgm-2s-1": "flux", "kgm2s": "flux", "kgm-2s-1": "flux",
        "mmday-1": "mm_day", "mmday": "mm_day", "mmd-1": "mm_day", "mmd": "mm_day",
        "mm": "mm", "mmmonth": "mm", "mmmonth-1": "mm", "mmmon": "mm",
        "m": "m",
        "pa": "pa", "hpa": "hpa", "mb": "hpa", "mbar": "hpa", "millibar": "hpa",
        "%": "pct", "percent": "pct", "pct": "pct",
        "1": "frac", "fraction": "frac",
        "ms-1": "mps", "ms": "mps", "kmh-1": "kmh", "kmh": "kmh", "kmhr": "kmh",
    }
    return table.get(s, s)


def build_converter(src_unit, dst_unit, step_seconds):
    """Return (fn, dst_canon, warning|None). Raises ValueError for unknown pairs."""
    if not src_unit:
        return (lambda x: x), canon_unit(dst_unit), "File variable has no 'units' attribute; no conversion applied."
    if not dst_unit:
        return (lambda x: x), canon_unit(src_unit), None
    s, d = canon_unit(src_unit), canon_unit(dst_unit)
    if s == d:
        return (lambda x: x), d, None

    pairs = {
        ("k", "c"): lambda x: x - 273.15,
        ("c", "k"): lambda x: x + 273.15,
        ("flux", "mm_day"): lambda x: x * 86400.0,
        ("flux", "mm"): lambda x: x * step_seconds,       # per-step amount -> use sum
        ("mm_day", "mm"): lambda x: x * (step_seconds / 86400.0),
        ("m", "mm"): lambda x: x * 1000.0,
        ("pa", "hpa"): lambda x: x / 100.0,
        ("hpa", "pa"): lambda x: x * 100.0,
        ("frac", "pct"): lambda x: x * 100.0,
        ("pct", "frac"): lambda x: x / 100.0,
        ("mps", "kmh"): lambda x: x * 3.6,
        ("kmh", "mps"): lambda x: x / 3.6,
    }
    fn = pairs.get((s, d))
    if fn is None:
        raise ValueError(
            f"No unit conversion from '{src_unit}' to '{dst_unit}'. "
            f"Add it to build_converter() in netcdf_core.py."
        )
    return fn, d, None


def choose_agg(dst_canon, override):
    """Accumulated amounts (mm) are summed, everything else averaged."""
    if dst_canon == "mm":
        return "sum"
    return override if override in ("mean", "sum") else "mean"


# --------------------------------------------------------------------------
# Spatial: nearest point for each governorate
# --------------------------------------------------------------------------
def _step(v):
    v = np.asarray(v, float)
    return float(np.median(np.abs(np.diff(v)))) if v.size > 1 else 1.0


def _lon_diff(a, b):
    return np.abs((a - b + 180.0) % 360.0 - 180.0)


def nearest_points(ds, axes, lats, lons):
    """
    Returns dict: idx ({dim: int array}), dist (deg), step (deg), used_lat, used_lon.
    Works for regular grids, 2D curvilinear grids and station (1D, same dim) files.
    """
    lat = ds[axes.lat]
    lon = ds[axes.lon]
    lat_v = lat.values.astype(float)
    lon_v = lon.values.astype(float)
    glat = np.asarray(lats, float)
    glon = np.asarray(lons, float)
    if np.nanmax(lon_v) > 180:
        glon = glon % 360.0

    if lat.dims != lon.dims:                       # regular grid
        ilat = np.abs(lat_v[:, None] - glat[None, :]).argmin(axis=0)
        ilon = _lon_diff(lon_v[:, None], glon[None, :]).argmin(axis=0)
        used_lat, used_lon = lat_v[ilat], lon_v[ilon]
        idx = {lat.dims[0]: ilat, lon.dims[0]: ilon}
        step = max(_step(lat_v), _step(lon_v))
    else:                                          # curvilinear / stations
        fl, fo = lat_v.ravel(), lon_v.ravel()
        flat_idx = np.empty(len(glat), dtype=int)
        for j in range(len(glat)):
            d2 = (fl - glat[j]) ** 2 + (_lon_diff(fo, glon[j]) * np.cos(np.radians(glat[j]))) ** 2
            flat_idx[j] = np.nanargmin(d2)
        used_lat, used_lon = fl[flat_idx], fo[flat_idx]
        if lat.ndim == 1:
            idx = {lat.dims[0]: flat_idx}
        else:
            un = np.unravel_index(flat_idx, lat.shape)
            idx = {d: un[k] for k, d in enumerate(lat.dims)}
        step = 1.0

    dist = np.hypot(used_lat - glat, _lon_diff(used_lon, glon) * np.cos(np.radians(glat)))
    return {"idx": idx, "dist": dist, "step": step, "used_lat": used_lat, "used_lon": used_lon}


# --------------------------------------------------------------------------
# Extraction + aggregation
# --------------------------------------------------------------------------
def _aggregate(values, ti, keys, resolution, agg, min_coverage):
    """values: (t, n). keys: int array len t. Returns (unique_keys, array, dropped)."""
    df = pd.DataFrame(values)
    g = df.groupby(keys)
    res = g.sum(min_count=1) if agg == "sum" else g.mean()
    counts = pd.Series(keys).groupby(keys).size()

    dropped = 0
    keep = []
    for k in res.index:
        if resolution == "hourly":
            y, m = k // 1_000_000, (k // 10_000) % 100
            expected = max(1.0, 3600.0 / ti.step_seconds)
        elif ti.kind == "monthly" or (ti.kind == "daily" and resolution == "daily"):
            y, m = k // 10000, (k // 100) % 100
            expected = 1.0
        elif resolution == "daily":
            y, m = k // 10000, (k // 100) % 100
            expected = 86400.0 / ti.step_seconds
        else:
            y, m = k // 10000, (k // 100) % 100
            expected = _days_in_month(ti.calendar, y, m) * 86400.0 / ti.step_seconds
        ok = counts[k] / expected >= min_coverage
        keep.append(ok)
        dropped += 0 if ok else 1
    keep = np.array(keep, dtype=bool)
    return res.index.values[keep], res.values[keep], dropped


def extract_points(ds, var_name, axes, ti, idx_arrays, resolution, agg, fn, min_coverage=0.9):
    """
    Yields per calendar year: (periods, array)
      periods: list of (year, month, day, hour)
      array  : (n_periods, n_points) float64, NaN where no data
    """
    keep_dims = {axes.time_dim} | set(ds[axes.lat].dims) | set(ds[axes.lon].dims)
    da = _squeeze_extra(ds[var_name], keep_dims)
    sub = da.isel({d: xr.DataArray(a, dims="gov") for d, a in idx_arrays.items()})
    sub = sub.transpose(axes.time_dim, "gov")

    if resolution == "monthly":
        keys_all = ti.years * 10000 + ti.months * 100
    elif resolution == "daily":
        keys_all = ti.years * 10000 + ti.months * 100 + ti.days
    else:
        keys_all = (
            ti.years * 1_000_000 + ti.months * 10_000
            + ti.days * 100 + ti.hours
        )

    for yr in np.unique(ti.years):
        pos = np.where(ti.years == yr)[0]
        chunk = fn(sub.isel({axes.time_dim: pos}).values.astype("float64"))
        ukeys, arr, dropped = _aggregate(chunk, ti, keys_all[pos], resolution, agg, min_coverage)
        if resolution == "hourly":
            periods = [
                (int(k // 1_000_000), int((k // 10_000) % 100),
                 int((k // 100) % 100), int(k % 100))
                for k in ukeys
            ]
        elif resolution == "daily":
            periods = [
                (int(k // 10000), int((k // 100) % 100), int(k % 100), 0)
                for k in ukeys
            ]
        else:
            periods = [
                (int(k // 10000), int((k // 100) % 100), 0, 0)
                for k in ukeys
            ]
        yield periods, arr, dropped


# --------------------------------------------------------------------------
# Quick inspection (used by dry_run)
# --------------------------------------------------------------------------
def inspect_dataset(ds, filename, current_year):
    axes = detect_axes(ds)
    ti = time_info(ds, axes)
    meta = extract_metadata(ds, filename)
    return {
        "axes": {"lat": axes.lat, "lon": axes.lon, "time": axes.time},
        "variables": [
            {"name": v, "units": ds[v].attrs.get("units"), "dims": list(ds[v].dims)}
            for v in candidate_variables(ds, axes)
        ],
        "time": {
            "kind": ti.kind, "calendar": ti.calendar, "steps": int(len(ti.years)),
            "start": [int(ti.years[0]), int(ti.months[0]), int(ti.days[0])],
            "end": [int(ti.years[-1]), int(ti.months[-1]), int(ti.days[-1])],
        },
        "metadata": meta,
        "detected_target": detect_target(meta, ti.years, current_year),
    }


# --------------------------------------------------------------------------
# Auto-describe a variable (used to create ClimateVariable rows automatically)
# --------------------------------------------------------------------------
VARIABLE_CATALOG = {
    # file name: (code, name_en, name_ar, name_fr, db unit)
    "tas":     ("TEMP_AVG",   "Mean Temperature",       "متوسط درجة الحرارة",   "Température moyenne",   "°C"),
    "tasmax":  ("TEMP_MAX",   "Maximum Temperature",    "درجة الحرارة العظمى",  "Température maximale",  "°C"),
    "tasmin":  ("TEMP_MIN",   "Minimum Temperature",    "درجة الحرارة الصغرى",  "Température minimale",  "°C"),
    "pr":      ("PRECIP",     "Precipitation",          "الأمطار",              "Précipitations",        "mm"),
    "hurs":    ("RH",         "Relative Humidity",      "الرطوبة النسبية",      "Humidité relative",     "%"),
    "huss":    ("SPEC_HUMIDITY", "Specific Humidity",   "الرطوبة النوعية",      "Humidité spécifique",   "kg kg-1"),
    "sfcwind": ("WIND_SPEED", "Wind Speed",             "سرعة الرياح",          "Vitesse du vent",       "m s-1"),
    "rsds":    ("SOLAR_RAD",  "Surface Solar Radiation", "الإشعاع الشمسي",      "Rayonnement solaire",   "W m-2"),
    "rlds":    ("LONGWAVE_RAD", "Surface Longwave Radiation", "الإشعاع طويل الموجة", "Rayonnement infrarouge", "W m-2"),
    "psl":     ("PRESSURE_SL", "Sea Level Pressure",    "الضغط عند مستوى البحر", "Pression au niveau de la mer", "hPa"),
}


def describe_variable(name, attrs):
    """Fields for a new ClimateVariable. Known names use the catalog; others use the file's attrs."""
    key = name.lower()
    code = name   # الكود في الداتا بيز = نفس اسم المتغير في الملف (tasmax, pr, ...)
    if key in VARIABLE_CATALOG:
        _, en, ar, fr, unit = VARIABLE_CATALOG[key]
    else:
        label = str(attrs.get("long_name") or attrs.get("standard_name") or name)
        en = ar = fr = label
        unit = str(attrs.get("units") or "")
    return {
        "code": code[:50],
        "name_en": en[:150], "name_ar": ar[:150], "name_fr": fr[:160],
        "unit": unit[:50],
        "source_parameter": name[:100],
    }


def infer_variable_name(name, attrs):
    """Align file variables with catalog parameters using their CF metadata."""
    key = name.lower()
    if key == "clt" and str(attrs.get("standard_name") or "").lower() == "cloud_area_fraction":
        return "cld"
    if key != "tas":
        return name
    methods = str(attrs.get("cell_methods") or "").lower()
    if re.search(r"\btime:\s*maximum\b", methods):
        return "tasmax"
    if re.search(r"\btime:\s*minimum\b", methods):
        return "tasmin"
    return name
