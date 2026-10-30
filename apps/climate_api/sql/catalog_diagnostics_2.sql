-- ECIP catalog design: follow-up read-only diagnostics (batch 2).
-- Run with: psql "$DATABASE_URL" -f catalog_diagnostics_2.sql > diagnostics_output_2.txt
-- Sections A, B, D read only small tables / the existing materialized views (milliseconds).
-- Section C runs EXPLAIN (ANALYZE) on the real map queries; if the planner picks a
-- sequential scan, one of them can take over a minute. That is itself the finding.

\timing on
BEGIN READ ONLY;
SET LOCAL statement_timeout = '10min';

\echo '=== A1. Scenario / model / resolution combos (from existing future_catalog MV) ==='
SELECT scenario_family, scenario, model_name, temporal_resolution,
       min(min_year) AS min_year, max(max_year) AS max_year
FROM public.climate_api_future_catalog
GROUP BY 1,2,3,4
ORDER BY 1,2,3,4;

\echo '=== A2. Per variable/series: years and month completeness (from future_availability MV) ==='
SELECT v.code, a.scenario, a.model_name, a.ensemble_member, a.temporal_resolution,
       min(a.year) AS min_year, max(a.year) AS max_year,
       count(DISTINCT a.year) AS n_years,
       bool_and(a.months_mask = 4095) AS all_12_months_every_year
FROM public.climate_api_future_availability a
JOIN public.climate_api_climatevariable v ON v.id = a.variable_id
GROUP BY 1,2,3,4,5
ORDER BY 1,2,3,4,5;

\echo '=== A3. Is the MV current? (compare with 69,754,932 rows counted in batch 1) ==='
SELECT sum(row_count) AS mv_total_rows FROM public.climate_api_future_availability;

\echo '=== B1. Historical governorate data per variable and source ==='
SELECT v.code, o.source, min(o.year) AS min_year, max(o.year) AS max_year, count(*) AS n
FROM public.climate_api_climateobservation o
JOIN public.climate_api_climatevariable v ON v.id = o.variable_id
GROUP BY 1,2 ORDER BY 1,2;

\echo '=== B2. Historical protected-area data per variable and source ==='
SELECT v.code, o.source, min(o.year) AS min_year, max(o.year) AS max_year,
       count(DISTINCT o.protected_area_id) AS n_areas, count(*) AS n
FROM public.climate_api_protectedareaclimateobservation o
JOIN public.climate_api_climatevariable v ON v.id = o.variable_id
GROUP BY 1,2 ORDER BY 1,2;

\echo '=== B3. Variables with no data anywhere (future or historical) ==='
SELECT v.code FROM public.climate_api_climatevariable v
WHERE NOT EXISTS (SELECT 1 FROM public.climate_api_climateobservation o WHERE o.variable_id = v.id)
  AND NOT EXISTS (SELECT 1 FROM public.climate_api_future_availability a WHERE a.variable_id = v.id);

\echo '=== C. Current map queries (what the endpoints actually run) ==='
SELECT min(scenario) AS scen FROM public.climate_api_future_catalog \gset

\echo '--- C1. monthly: tmp, year 2050, month 1 ---'
EXPLAIN (ANALYZE, BUFFERS)
SELECT f.geography_code, f.value, f.model_name
FROM public.climate_api_futureclimateobservation f
JOIN public.climate_api_climatevariable v ON v.id = f.variable_id
WHERE f.geography_type = 'governorate' AND v.code = 'tmp'
  AND f.scenario_family = 'SSP' AND f.scenario = :'scen'
  AND f.temporal_resolution = 'monthly' AND f.year = 2050 AND f.month = 1
ORDER BY f.geography_name_ar
LIMIT 10000;

\echo '--- C2. daily: tmp, year 2050, month 1, day 1 ---'
EXPLAIN (ANALYZE, BUFFERS)
SELECT f.geography_code, f.value, f.model_name
FROM public.climate_api_futureclimateobservation f
JOIN public.climate_api_climatevariable v ON v.id = f.variable_id
WHERE f.geography_type = 'governorate' AND v.code = 'tmp'
  AND f.scenario_family = 'SSP' AND f.scenario = :'scen'
  AND f.temporal_resolution = 'daily' AND f.year = 2050 AND f.month = 1 AND f.day = 1
ORDER BY f.geography_name_ar
LIMIT 10000;

\echo '--- C3. hourly: pre, year 2050, month 1, day 1, hour 0 ---'
EXPLAIN (ANALYZE, BUFFERS)
SELECT f.geography_code, f.value, f.model_name
FROM public.climate_api_futureclimateobservation f
JOIN public.climate_api_climatevariable v ON v.id = f.variable_id
WHERE f.geography_type = 'governorate' AND v.code = 'pre'
  AND f.scenario_family = 'SSP' AND f.scenario = :'scen'
  AND f.temporal_resolution = 'hourly' AND f.year = 2050 AND f.month = 1
  AND f.day = 1 AND f.hour = 0
ORDER BY f.geography_name_ar
LIMIT 10000;

\echo '--- C4. heat days: tmx daily, year 2030, all months, threshold 40 ---'
EXPLAIN (ANALYZE, BUFFERS)
SELECT f.geography_code, count(f.id), avg(f.value), max(f.value), min(f.value)
FROM public.climate_api_futureclimateobservation f
JOIN public.climate_api_climatevariable v ON v.id = f.variable_id
WHERE f.geography_type = 'governorate' AND v.code = 'tmx'
  AND f.scenario_family = 'SSP' AND f.scenario = :'scen'
  AND f.temporal_resolution = 'daily' AND f.year = 2030 AND f.value > 40
GROUP BY f.geography_code, f.geography_name_ar, f.geography_name_en, f.geography_type;

\echo '=== D. Dropdown-style queries against the existing availability MV (for rough comparison) ==='
\echo '--- D1. years for tmp / monthly / first scenario ---'
EXPLAIN (ANALYZE, BUFFERS)
SELECT DISTINCT a.year
FROM public.climate_api_future_availability a
JOIN public.climate_api_climatevariable v ON v.id = a.variable_id
WHERE v.code = 'tmp' AND a.scenario = :'scen' AND a.temporal_resolution = 'monthly'
ORDER BY a.year;

\echo '--- D2. resolutions available for variable tmx ---'
EXPLAIN (ANALYZE, BUFFERS)
SELECT DISTINCT a.temporal_resolution
FROM public.climate_api_future_availability a
JOIN public.climate_api_climatevariable v ON v.id = a.variable_id
WHERE v.code = 'tmx';

ROLLBACK;
