"""Read one variable of a NetCDF file into a clean (time, lat*lon) array."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import xarray as xr

_LAT = ("lat", "latitude", "y")
_LON = ("lon", "longitude", "x")
_TIME = ("time", "valid_time", "t")


@dataclass
class Grid:
    lon: np.ndarray  # ascending, -180..180
    lat: np.ndarray  # ascending
    years: np.ndarray  # (T,)
    months: np.ndarray  # (T,)
    values: np.ndarray  # (T, n_lat * n_lon), float64, NaN = no data

    @property
    def shape(self) -> tuple[int, int]:
        return self.lat.size, self.lon.size


def _find(ds: xr.Dataset, names: tuple[str, ...], what: str) -> str:
    for n in names:
        if n in ds.coords or n in ds.dims:
            return n
    raise ValueError(f"No {what} coordinate found (looked for {', '.join(names)}). Found: {list(ds.coords)}")


def open_dataset(path: str) -> xr.Dataset:
    # cftime handles climate-model calendars (noleap, 360_day) that numpy datetimes can't represent
    try:
        return xr.open_dataset(path, decode_times=xr.coders.CFDatetimeCoder(use_cftime=True))
    except AttributeError:  # older xarray
        return xr.open_dataset(path, use_cftime=True)


def load_variable(ds: xr.Dataset, name: str, resample: str | None = None) -> Grid:
    """resample: "mean" or "sum" to turn daily/sub-monthly data into monthly values."""
    if name not in ds.data_vars:
        raise ValueError(f"Variable '{name}' not in file. Available: {list(ds.data_vars)}")
    da = ds[name]
    t, la, lo = _find(ds, _TIME, "time"), _find(ds, _LAT, "latitude"), _find(ds, _LON, "longitude")
    if t not in da.dims:
        raise ValueError(f"Variable '{name}' has no time dimension.")

    for extra in [d for d in da.dims if d not in (t, la, lo)]:
        if da.sizes[extra] != 1:
            raise ValueError(f"Variable '{name}' has an extra dimension '{extra}' of size {da.sizes[extra]}; select one first.")
        da = da.isel({extra: 0}, drop=True)

    if resample:
        da = getattr(da.resample({t: "MS"}), resample)()

    da = da.assign_coords({lo: ((da[lo] + 180) % 360) - 180}).sortby(lo).sortby(la)  # lon 0..360 -> -180..180
    da = da.transpose(t, la, lo)

    times = da[t]
    return Grid(
        lon=da[lo].values.astype(float),
        lat=da[la].values.astype(float),
        years=times.dt.year.values.astype(int),
        months=times.dt.month.values.astype(int),
        values=da.values.astype("float64").reshape(da.sizes[t], -1),
    )
