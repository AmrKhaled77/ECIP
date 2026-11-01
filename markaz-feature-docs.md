# Markaz (مراكز) Feature — Developer Documentation

The **Markaz** feature adds district-level (قسم / مركز) spatial resolution to the ECIP climate platform.
It sits alongside the existing governorate layer and mirrors its structure: polygon boundaries, historical
observations, and future climate projections — all at the sub-governorate level.

---

## Table of Contents
1. [Architecture Overview](#1-architecture-overview)
2. [Dependencies](#2-dependencies)
3. [Local Setup (Step-by-Step)](#3-local-setup-step-by-step)
4. [Data Models](#4-data-models)
5. [Management Commands](#5-management-commands)
6. [API Endpoints](#6-api-endpoints)
7. [Configuration](#7-configuration)
8. [Error Handling](#8-error-handling)

---

## 1. Architecture Overview

```mermaid
flowchart TD
    GDB["GeoDatabase (.gdb)\nEgy_adm_2 layer"] -->|import_markaz| Markaz["DB: Markaz\n365 district polygons"]
    NC["NetCDF files\n(ERA5, CMIP6, …)"] -->|compute_markaz_climate| Obs["DB: MarkazClimateObservation\nMarkazFutureClimateObservation"]
    Markaz --> Obs
    Obs --> API["REST API\napi/v1/markaz/…"]
    Markaz --> API
    Governorate["DB: Governorate\n27 governorates"] --> Markaz
    ClimateVariable["DB: ClimateVariable\n13 variables"] --> Obs
```

**Key files:**

| Path | Purpose |
| :--- | :--- |
| [`apps/climate_api/models/markaz.py`](file:///d:/Year%204/Graduation%20Project/ECIP/apps/climate_api/models/markaz.py) | Django ORM models |
| [`apps/climate_api/api/markaz/conf.py`](file:///d:/Year%204/Graduation%20Project/ECIP/apps/climate_api/api/markaz/conf.py) | Model label config |
| [`apps/climate_api/api/markaz/views.py`](file:///d:/Year%204/Graduation%20Project/ECIP/apps/climate_api/api/markaz/views.py) | API view functions |
| [`apps/climate_api/api/markaz/zonal.py`](file:///d:/Year%204/Graduation%20Project/ECIP/apps/climate_api/api/markaz/zonal.py) | Area-weighted zonal statistics |
| [`apps/climate_api/api/markaz/netcdf.py`](file:///d:/Year%204/Graduation%20Project/ECIP/apps/climate_api/api/markaz/netcdf.py) | NetCDF reader |
| [`apps/climate_api/management/commands/import_markaz.py`](file:///d:/Year%204/Graduation%20Project/ECIP/apps/climate_api/management/commands/import_markaz.py) | Import polygons from .gdb |
| [`apps/climate_api/management/commands/compute_markaz_climate.py`](file:///d:/Year%204/Graduation%20Project/ECIP/apps/climate_api/management/commands/compute_markaz_climate.py) | Compute climate values from NetCDF |
| [`apps/climate_api/management/commands/inspect_gdb.py`](file:///d:/Year%204/Graduation%20Project/ECIP/apps/climate_api/management/commands/inspect_gdb.py) | Preview .gdb layers and fields |
| [`apps/climate_api/urls/markaz.py`](file:///d:/Year%204/Graduation%20Project/ECIP/apps/climate_api/urls/markaz.py) | URL routing |

---

## 2. Dependencies

All required packages are already in [`requirements.txt`](file:///d:/Year%204/Graduation%20Project/ECIP/requirements.txt).
The Markaz feature specifically requires:

| Package | Why |
| :--- | :--- |
| `django.contrib.gis` | PostGIS ORM fields (`MultiPolygonField`, `PointField`) and spatial queries |
| `geopandas >= 1.0` | Reading .gdb layers |
| `pyogrio >= 0.9` | Fast .gdb driver used by geopandas |
| `shapely >= 2.0` | Geometry repair, zonal intersection |
| `xarray` | Reading NetCDF files |
| `numpy` | Array-based zonal statistics |
| `cftime` | Handles non-standard climate calendars (360-day, noleap) |

---

## 3. Local Setup (Step-by-Step)

### Prerequisites
- PostgreSQL with the **PostGIS** extension enabled
- OSGeo4W (for GDAL/GEOS on Windows) already configured in `settings/base.py`
- Python virtual environment activated

### Step 1 — Ensure the app is registered

[`config/settings/base.py`](file:///d:/Year%204/Graduation%20Project/ECIP/config/settings/base.py) must include both entries:

```python
INSTALLED_APPS = [
    ...
    'apps.climate_api',
    'django.contrib.gis',
]
```

### Step 2 — Run migrations

```powershell
python manage.py migrate
```

This applies migration `0005_markaz_markazclimateobservation_and_more` which creates three tables:
- `climate_api_markaz`
- `climate_api_markazclimateobservation`
- `climate_api_markazfutureclimateobservation`

### Step 3 — (Optional) Inspect your .gdb first

Before importing, use `inspect_gdb` to see available layers and field names:

```powershell
python manage.py inspect_gdb "path\to\your.gdb"
python manage.py inspect_gdb "path\to\your.gdb" --layer Egy_adm_2
```

This prints each layer's field names, types, sample values, and CRS.

### Step 4 — Import Markaz polygons

Using the Egypt `Egy_adm_2` layer (the validated mapping for this dataset):

```powershell
# Dry run first — prints stats without writing
python manage.py import_markaz "path\to\New File Geodatabase.gdb" `
    --layer Egy_adm_2 `
    --name-ar-field ADM2_AR `
    --name-en-field ADM2_EN `
    --governorate-field ADM1_AR `
    --dry-run

# Real import
python manage.py import_markaz "path\to\New File Geodatabase.gdb" `
    --layer Egy_adm_2 `
    --name-ar-field ADM2_AR `
    --name-en-field ADM2_EN `
    --governorate-field ADM1_AR
```

> [!IMPORTANT]
> The `--governorate-field` value must match a **column name** in the .gdb layer (e.g. `ADM1_AR`), NOT a literal
> governorate name. The command fuzzy-matches the column's values against your `Governorate` table automatically.

Expected output:
```
Rows read: 365  | no usable geometry: 0  | matched to a governorate: 365
Area km²: min 0.63  median 127.0  max 267979  (3 markaz under 1 km²)
Done: 365 created, 0 updated.
```

### Step 5 — Load climate data into each Markaz

#### A. Future projections (e.g. CMIP6 / CORDEX)

```powershell
python manage.py compute_markaz_climate "path\to\model.nc" `
    --target future `
    --var-map hurs=rh `
    --resample mean `
    --scenario SSP1-2.6 `
    --scenario-family SSP `
    --model-name ACCESS-CM2 `
    --ensemble-member r1i1p1f1
```

#### B. Historical / Reanalysis (e.g. ERA5)

```powershell
python manage.py compute_markaz_climate "path\to\era5_egypt.nc" `
    --target historical `
    --var-map t2m=tmp `
    --var-map tp=pre `
    --offset tmp=-273.15 `
    --scale pre=1000 `
    --source ERA5
```

> [!TIP]
> Download ERA5 monthly data for Egypt from the [Copernicus CDS](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels-monthly-means).
> Bounding box: North `32`, West `24`, South `21`, East `37`. Request variables `2m temperature` and `Total precipitation`.

> [!NOTE]
> **Unit conversions explained:**
> - ERA5 temperature (`t2m`) is in Kelvin → add `--offset tmp=-273.15` to get °C
> - ERA5 precipitation (`tp`) is in meters → add `--scale pre=1000` to get mm
> - CMIP6 `hurs` (relative humidity) is already in % → no conversion needed

---

## 4. Data Models

### `Markaz`

One district polygon, linked to its parent governorate.

| Field | Type | Description |
| :--- | :--- | :--- |
| `code` | `SlugField` (unique) | Slug identifier, e.g. `cairo-maadi` |
| `name_ar` | `CharField` | Arabic name |
| `name_en` | `CharField` | English name (blank if unavailable) |
| `governorate` | FK → `Governorate` | Parent governorate |
| `source_object_id` | `CharField` (unique) | Original OBJECTID from .gdb |
| `area_km2` | `FloatField` | Area in km² (computed in EPSG:6933) |
| `geom` | `MultiPolygonField` (SRID 4326) | District boundary |
| `centroid` | `PointField` (SRID 4326) | A point guaranteed to be *inside* the polygon |

### `MarkazClimateObservation`

One historical climate value for one markaz, variable, and month.

| Field | Type | Description |
| :--- | :--- | :--- |
| `markaz` | FK → `Markaz` | |
| `variable` | FK → `ClimateVariable` | e.g. `tmp`, `pre`, `rh` |
| `year` | `SmallIntegerField` | |
| `month` | `SmallIntegerField` | 1–12 |
| `value` | `FloatField` | In the variable's unit |
| `method` | `CharField` | `"mean"` or `"mode"` |
| `cells` | `PositiveSmallIntegerField` | Number of grid cells overlapping the markaz |
| `coverage` | `FloatField` | 0–1, share of markaz area on cells with data |
| `source` | `CharField` | e.g. `"ERA5"` |
| `data_mode` | `CharField` | e.g. `""` or `"blended"` |

Unique constraint on `(markaz, variable, year, month, source, data_mode)`.

### `MarkazFutureClimateObservation`

Projected (future) values. Same base fields as historical, plus:

| Field | Type | Description |
| :--- | :--- | :--- |
| `scenario_family` | `CharField` | e.g. `"SSP"`, `"RCP"` |
| `scenario` | `CharField` | e.g. `"SSP2-4.5"` |
| `model_name` | `CharField` | e.g. `"ACCESS-CM2"`, `"EC-Earth3"` |
| `ensemble_member` | `CharField` | e.g. `"r1i1p1f1"` |

Unique constraint on `(markaz, variable, scenario_family, scenario, model_name, ensemble_member, year, month)`.

---

## 5. Management Commands

### `inspect_gdb`

Preview layers and field names in a .gdb before importing.

```
python manage.py inspect_gdb <path> [--layer LAYER]
```

### `import_markaz`

Import district polygons from a geodatabase into `Markaz`.

```
python manage.py import_markaz <path>
    --name-ar-field FIELD        (required) column holding the Arabic name
    --governorate-field FIELD    (required) column whose values match Governorate names/codes
    [--layer LAYER]              layer name (required if .gdb has >1 layer)
    [--name-en-field FIELD]      column holding the English name
    [--id-field FIELD]           unique id column (default: OBJECTID/fid)
    [--source-crs EPSG:XXXX]     override CRS if layer has none
    [--skip-unmatched]           skip rows whose governorate isn't found
    [--dry-run]                  print stats without writing
```

> [!NOTE]
> The importer automatically strips Arabic prefixes `محافظة / مدينة` and English prefixes
> `governorate / governorate of` when matching, and normalises diacritics (tashkeel).

### `compute_markaz_climate`

Compute area-weighted zonal statistics from a NetCDF file and save them as observations.

```
python manage.py compute_markaz_climate <file.nc> [<file2.nc> ...]
    --target {historical|future}     (required)
    [--var-map FILEVAR=CODE]         map NetCDF variable name → ClimateVariable code (repeatable)
    [--scale CODE=FACTOR]            multiply values by FACTOR (repeatable)
    [--offset CODE=DELTA]            add DELTA after scaling (repeatable)
    [--method {mean|mode}]           aggregation method (default: mean)
    [--mode-decimals N]              bucket continuous values before mode
    [--resample {mean|sum}]          aggregate sub-monthly data to months
    [--governorate CODE,CODE,…]      only process markaz in these governorates
    [--source LABEL]                 source label saved to the DB (e.g. ERA5)
    [--data-mode LABEL]              historical only
    [--scenario SCENARIO]            future only (required for --target future)
    [--scenario-family FAMILY]       future only
    [--model-name NAME]              future only
    [--ensemble-member MEMBER]       future only
    [--dry-run]
```

**Available `ClimateVariable` codes:**

| Code | Name | Unit |
| :--- | :--- | :--- |
| `tmp` | Daily Near-Surface Air Temperature | °C |
| `tmx` | Daily Maximum Near-Surface Air Temperature | °C |
| `tmn` | Daily Minimum Near-Surface Air Temperature | °C |
| `pre` | Precipitation | mm |
| `pet` | Potential Evapotranspiration | mm/month |
| `cld` | Cloud Cover | % |
| `frs` | Frost Days | days |
| `wet` | Wet Days | days |
| `dtr` | Diurnal Temperature Range | °C |
| `vap` | Vapour Pressure | hPa |
| `ws` | Daily Mean Near-Surface Wind Speed | m/s |
| `sm` | Soil Moisture | 0–1 |
| `rh` | Near-Surface Relative Humidity | % |

---

## 6. API Endpoints

All endpoints are registered under `api/v1/` and are **read-only (GET only)**.
Errors are returned as `{"error": "<message>"}`.

---

### `GET /api/v1/markaz/`

List all markaz records (no geometries).

**Query Parameters**

| Parameter | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `governorate` | string | No | Comma-separated governorate codes to filter by (e.g. `cairo,giza`) |

**Response** — `200 OK`, array

```json
[
  {
    "code": "cairo-maadi",
    "name_ar": "المعادي",
    "name_en": "Maadi",
    "governorate": "cairo",
    "governorate_name_ar": "القاهرة",
    "lat": 29.9710,
    "lon": 31.2565,
    "area_km2": 58.4
  },
  ...
]
```

| Field | Type | Description |
| :--- | :--- | :--- |
| `code` | string | Unique slug identifier |
| `name_ar` | string | Arabic name |
| `name_en` | string | English name (falls back to `name_ar` if empty) |
| `governorate` | string | Parent governorate code |
| `governorate_name_ar` | string | Parent governorate Arabic name |
| `lat` | float | Centroid latitude |
| `lon` | float | Centroid longitude |
| `area_km2` | float | Area in km² |

---

### `GET /api/v1/markaz/geojson/`

GeoJSON `FeatureCollection` of markaz polygons (simplified for map display).

**Query Parameters**

| Parameter | Type | Required | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `governorate` | string | No | — | Filter by governorate code(s), comma-separated |
| `simplify` | float | No | `0.001` | Simplification tolerance in degrees (~0.001° ≈ 100 m) |

**Response** — `200 OK`

```json
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "properties": {
        "code": "cairo-maadi",
        "name_ar": "المعادي",
        "name_en": "Maadi",
        "governorate": "cairo",
        "lat": 29.9710,
        "lon": 31.2565,
        "area_km2": 58.4
      },
      "geometry": {
        "type": "MultiPolygon",
        "coordinates": [[[[31.21, 29.95], [31.30, 29.95], ...]]]
      }
    },
    ...
  ]
}
```

> [!TIP]
> Use `simplify=0.0001` for high-detail rendering and `simplify=0.01` for a lightweight overview map.

---

### `GET /api/v1/markaz/lookup/`

Point-in-polygon lookup: which markaz contains a given coordinate, plus its climate values.

**Query Parameters**

| Parameter | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `lat` | float | **Yes** | Latitude |
| `lon` | float | **Yes** | Longitude |
| `year` | int | No | Year of climate observations (defaults to latest available) |
| `month` | int | No | Month 1–12 (defaults to latest available) |

**Response** — `200 OK`

```json
{
  "markaz": {
    "code": "cairo-maadi",
    "name_ar": "المعادي",
    "name_en": "Maadi",
    "governorate": "cairo",
    "governorate_name_ar": "القاهرة",
    "lat": 29.9710,
    "lon": 31.2565,
    "area_km2": 58.4
  },
  "climate": [
    {
      "variable": "tmp",
      "name_ar": "درجة الحرارة",
      "name_en": "Daily Near-Surface Air Temperature",
      "value": 27.3,
      "unit": "°C",
      "year": 2024,
      "month": 7,
      "method": "mean",
      "cells": 4,
      "coverage": 0.91
    },
    ...
  ]
}
```

`climate` is an empty array `[]` if no observations are loaded yet.

**Error responses:**
- `400` — `lat` or `lon` missing or non-numeric
- `404` — Point lies outside all markaz polygons

---

### `GET /api/v1/markaz-climate-map/`

One historical climate value per markaz for a given variable and time period. Use this to colour a district map.

**Query Parameters**

| Parameter | Type | Required | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `variable` | string | No | `tmp` | ClimateVariable code (e.g. `pre`, `rh`) |
| `year` | int | No | latest | Year |
| `month` | int | No | latest | Month 1–12 |
| `governorate` | string | No | — | Filter by governorate code(s), comma-separated |
| `source` | string | No | — | Filter by source label (e.g. `ERA5`) |

**Response** — `200 OK`, array (one item per markaz)

```json
[
  {
    "code": "cairo-maadi",
    "name_ar": "المعادي",
    "name_en": "Maadi",
    "governorate": "cairo",
    "lat": 29.9710,
    "lon": 31.2565,
    "variable": "tmp",
    "value": 27.3,
    "unit": "°C",
    "year": 2024,
    "month": 7,
    "source": "ERA5",
    "method": "mean",
    "cells": 4,
    "coverage": 0.91
  },
  ...
]
```

| Field | Type | Description |
| :--- | :--- | :--- |
| `value` | float | Climate value in the variable's unit |
| `source` | string | Data source label |
| `method` | string | `"mean"` or `"mode"` |
| `cells` | int | Grid cells overlapping this markaz |
| `coverage` | float | 0–1, data coverage of the markaz area |

Returns `[]` if no data is available for the requested period.

---

### `GET /api/v1/markaz-future-climate-map/`

One projected climate value per markaz for a given variable, scenario, and time period.
When multiple models exist, the response returns the **ensemble mean**.

**Query Parameters**

| Parameter | Type | Required | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `variable` | string | No | `tmp` | ClimateVariable code |
| `scenario` | string | No | first available | Scenario string, e.g. `SSP2-4.5` |
| `year` | int | No | first available | Projection year |
| `month` | int | No | first available | Month 1–12 |
| `model_name` | string | No | — | Filter to a specific GCM (skips ensemble averaging) |
| `governorate` | string | No | — | Filter by governorate code(s), comma-separated |

**Response** — `200 OK`, array (one item per markaz)

```json
[
  {
    "code": "cairo-maadi",
    "name_ar": "المعادي",
    "name_en": "Maadi",
    "governorate": "cairo",
    "lat": 29.9710,
    "lon": 31.2565,
    "variable": "rh",
    "value": 42.1,
    "unit": "%",
    "scenario_family": "SSP",
    "scenario": "SSP1-2.6",
    "year": 2025,
    "month": 6,
    "model_count": 1,
    "cells": 3,
    "coverage": 0.87
  },
  ...
]
```

| Field | Type | Description |
| :--- | :--- | :--- |
| `value` | float | Ensemble mean (or single-model value) |
| `scenario_family` | string | e.g. `"SSP"` |
| `scenario` | string | e.g. `"SSP1-2.6"` |
| `model_count` | int | Number of models averaged |
| `cells` | int | Maximum cell count across models |
| `coverage` | float | Average coverage across models |

Returns `[]` if no projection data exists.

---

### `GET /api/v1/markaz-climate-period-map/`

One historical or projected climate average per markaz over an inclusive year range. The endpoint averages
available monthly values for each markaz. For future data it first averages model values within each month,
then averages the available monthly means across the range.

**Query Parameters**

| Parameter | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `dataset` | string | **Yes** | `historical` or `future` |
| `variable` | string | **Yes** | ClimateVariable code (e.g. `tmp`, `pre`) |
| `year_from` | int | **Yes** | Inclusive first year |
| `year_to` | int | **Yes** | Inclusive last year; must be greater than or equal to `year_from` |
| `governorate` | string | No | Governorate code(s), comma-separated |
| `scenario` | string | Future only | Projection scenario (e.g. `SSP2-4.5`) |

**Response** — `200 OK`, array (one item per markaz with observations)

```json
[
  {
    "code": "cairo-maadi",
    "name_ar": "المعادي",
    "name_en": "Maadi",
    "governorate": "cairo",
    "lat": 29.9710,
    "lon": 31.2565,
    "variable": "tmp",
    "value": 27.3,
    "unit": "°C",
    "year_from": 1991,
    "year_to": 2020,
    "dataset": "historical",
    "scenario": null,
    "month_count": 360,
    "cells": 4,
    "coverage": 0.91
  }
]
```

`month_count` is the number of monthly values included in the average. Future responses also include `model_count`,
the maximum number of models contributing to a monthly mean. Returns `[]` when no observations match.
Invalid dataset, missing filters, unknown variable, or reversed year ranges return `400` with `{"error": "..."}`.

---

### `GET /api/v1/markaz-climate/`

Historical climate **time series** for a single markaz and variable.

**Query Parameters**

| Parameter | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `markaz` | string | **Yes** | Markaz code (e.g. `cairo-maadi`) |
| `variable` | string | **Yes** | ClimateVariable code (e.g. `pre`) |
| `year_from` | int | No | Start year (inclusive) |
| `year_to` | int | No | End year (inclusive) |
| `month` | int | No | Filter to a single month (1–12); omit for all months |

**Response** — `200 OK`

```json
{
  "markaz": {
    "code": "cairo-maadi",
    "name_ar": "المعادي",
    "name_en": "Maadi",
    "governorate": "cairo",
    "lat": 29.9710,
    "lon": 31.2565
  },
  "variable": "pre",
  "unit": "mm",
  "series": [
    {"year": 2020, "month": 1, "value": 3.2,  "cells": 4, "coverage": 0.91},
    {"year": 2020, "month": 2, "value": 1.8,  "cells": 4, "coverage": 0.91},
    ...
    {"year": 2024, "month": 12, "value": 0.5, "cells": 4, "coverage": 0.91}
  ]
}
```

`series` is ordered by `(year, month)`. If multiple sources/modes exist for the same period,
the dominant source (most data points) is automatically selected.

**Error responses:**
- `400` — `markaz` or `variable` is missing, or variable code is unknown
- `404` — Markaz code not found

---

## 7. Configuration

The foreign-key targets for `Governorate` and `ClimateVariable` can be overridden in settings if you ever
reorganise your app labels. Default values (in [`conf.py`](file:///d:/Year%204/Graduation%20Project/ECIP/apps/climate_api/api/markaz/conf.py)):

```python
# config/settings/base.py  (optional — these are the defaults)
GOVERNORATE_MODEL = "climate_api.Governorate"
VARIABLE_MODEL    = "climate_api.ClimateVariable"
```

---

## 8. Error Handling

All views follow the same error contract:

| HTTP Status | Body | Cause |
| :--- | :--- | :--- |
| `400` | `{"error": "…"}` | Missing required parameter, wrong type, unknown variable code |
| `404` | `{"error": "…"}` | Unknown markaz code / point outside Egypt |
| `405` | Django default | Non-GET request (all endpoints are GET-only) |

Empty results (valid query, no data yet loaded) always return `200` with an empty array `[]`.
