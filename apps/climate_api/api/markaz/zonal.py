"""
Zonal statistics: turn a gridded climate array into ONE number per polygon.

Why not "the pixels inside the polygon"?
Climate grids are coarse (ERA5 ≈ 25 km, CRU ≈ 50 km) while many markaz are smaller than a
single pixel — a "pixels whose center falls inside" rule would often find ZERO pixels.
Instead, every polygon is intersected with the grid cells, and each cell is weighted by the
AREA of overlap. A polygon inside one cell gets that cell's value; a polygon straddling
several cells gets an area-weighted average.

Pure numpy/shapely — no Django, so it can be unit-tested without a database.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry


@dataclass(frozen=True)
class CellWeights:
    """Which grid cells one polygon covers and how much."""

    cells: np.ndarray  # flat indices into a (n_lat, n_lon) grid
    weights: np.ndarray  # overlap area of each cell with the polygon (degrees²)
    polygon_area: float  # degrees²
    fallback: bool  # no valid cell overlapped the polygon; the nearest valid cell is used

    @property
    def n_cells(self) -> int:
        return int(self.cells.size)

    @property
    def coverage(self) -> float:
        """Share (0–1) of the polygon's area that lies on valid grid cells."""
        if self.fallback or self.polygon_area <= 0:
            return 0.0
        return float(min(1.0, self.weights.sum() / self.polygon_area))


def grid_edges(centers: np.ndarray) -> np.ndarray:
    """Cell boundaries from ascending cell centers (midway between neighbors)."""
    c = np.asarray(centers, dtype=float)
    if c.size < 2:
        raise ValueError("A grid needs at least two coordinates per axis.")
    if np.any(np.diff(c) <= 0):
        raise ValueError("Grid coordinates must be strictly ascending (sort them first).")
    return np.concatenate([[c[0] - (c[1] - c[0]) / 2], (c[:-1] + c[1:]) / 2, [c[-1] + (c[-1] - c[-2]) / 2]])


def _nearest_valid_cell(x: float, y: float, lon: np.ndarray, lat: np.ndarray, valid_flat: np.ndarray | None) -> int:
    n_lon = lon.size
    if valid_flat is None:
        return int(np.abs(lat - y).argmin() * n_lon + np.abs(lon - x).argmin())
    idx = np.flatnonzero(valid_flat)
    if idx.size == 0:
        raise ValueError("The grid has no valid (non-NaN) cells.")
    d2 = (lon[idx % n_lon] - x) ** 2 + (lat[idx // n_lon] - y) ** 2
    return int(idx[d2.argmin()])


def build_weights(
        polygons: Sequence[BaseGeometry],
        lon: np.ndarray,
        lat: np.ndarray,
        valid: np.ndarray | None = None,
) -> list[CellWeights]:
    """
    Area-overlap weights for every polygon.

    Lon, lat: ascending cell-center coordinates (degrees, EPSG:4326).
    valid:    optional (n_lat, n_lon) boolean mask of cells that have data (e.g., land only).
    """
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    lon_e, lat_e = grid_edges(lon), grid_edges(lat)
    n_lat, n_lon = lat.size, lon.size
    valid_flat = None if valid is None else np.asarray(valid, dtype=bool).reshape(-1)
    if valid_flat is not None and valid_flat.size != n_lat * n_lon:
        raise ValueError("`valid` must have shape (n_lat, n_lon).")

    result: list[CellWeights] = []
    for poly in polygons:
        shapely.prepare(poly)
        minx, miny, maxx, maxy = poly.bounds
        j0 = max(int(np.searchsorted(lon_e, minx, side="right")) - 1, 0)
        j1 = min(int(np.searchsorted(lon_e, maxx, side="left")), n_lon)
        i0 = max(int(np.searchsorted(lat_e, miny, side="right")) - 1, 0)
        i1 = min(int(np.searchsorted(lat_e, maxy, side="left")), n_lat)

        cells = np.empty(0, dtype=np.int64)
        weights = np.empty(0, dtype=float)
        if j1 > j0 and i1 > i0:
            jj, ii = np.meshgrid(np.arange(j0, j1), np.arange(i0, i1))
            jj, ii = jj.ravel(), ii.ravel()
            boxes = shapely.box(lon_e[jj], lat_e[ii], lon_e[jj + 1], lat_e[ii + 1])
            areas = shapely.area(shapely.intersection(boxes, poly))
            flat = ii * n_lon + jj
            keep = areas > 0
            if valid_flat is not None:
                keep &= valid_flat[flat]
            cells, weights = flat[keep], areas[keep]

        if cells.size == 0:  # outside the grid, or only over NaN cells
            pt = shapely.point_on_surface(poly)
            cell = _nearest_valid_cell(pt.x, pt.y, lon, lat, valid_flat)
            result.append(CellWeights(np.array([cell]), np.array([1.0]), float(poly.area), True))
        else:
            result.append(CellWeights(cells, weights, float(poly.area), False))
    return result


def zonal_mean(values: np.ndarray, w: CellWeights) -> np.ndarray:
    """
    Area-weighted mean for every time step.
    values: (T, n_lat * n_lon). NaNs are ignored and the remaining weights re-normalized.
    Returns (T, ), NaN where no cell had data.
    """
    block = values[:, w.cells]
    ok = np.isfinite(block)
    wt = np.where(ok, w.weights, 0.0)
    den = wt.sum(axis=1)
    num = (np.where(ok, block, 0.0) * w.weights).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, num / den, np.nan)


def zonal_mode(values: np.ndarray, w: CellWeights, decimals: int | None = None) -> np.ndarray:
    """
    "Most present" value for every time step: the value covering the largest share of the
    polygon's area. Meaningful for CATEGORICAL grids (classes, risk levels). For continuous
    data pass `decimals` to bucket values first — and prefer zonal_mean.
    """
    block = values[:, w.cells]
    out = np.full(block.shape[0], np.nan)
    for t in range(block.shape[0]):
        row = block[t]
        ok = np.isfinite(row)
        if not ok.any():
            continue
        v = np.round(row[ok], decimals) if decimals is not None else row[ok]
        uniq, inv = np.unique(v, return_inverse=True)
        out[t] = uniq[np.bincount(inv, weights=w.weights[ok]).argmax()]
    return out
