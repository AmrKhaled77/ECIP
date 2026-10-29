-- ECIP catalog PROTOTYPE (design validation only, not a migration).
-- Writes ONLY to the new schema catalog_proto. Existing tables and materialized views are not touched.
-- Run:  psql -X -h localhost -p 5432 -U postgres -d ecip_db -v ON_ERROR_STOP=1 -f catalog_prototype.sql > prototype_output.txt
-- Cleanup at any time:  DROP SCHEMA catalog_proto CASCADE;
-- Expect several minutes: the build scans the 70M-row future table once per temporal resolution.

\timing on
SET statement_timeout = 0;

DROP SCHEMA IF EXISTS catalog_proto CASCADE;
CREATE SCHEMA catalog_proto;

------------------------------------------------------------------
-- 1. Future availability: series x year x month
------------------------------------------------------------------
CREATE TABLE catalog_proto.future_availability (
    variable_id         integer     NOT NULL,
    geography_type      text        NOT NULL,
    scenario_family     text        NOT NULL,
    scenario            text        NOT NULL,
    model_name          text        NOT NULL,
    ensemble_member     text        NOT NULL,
    temporal_resolution text        NOT NULL,
    year                smallint    NOT NULL,
    month               smallint    NOT NULL,
    geography_count     integer     NOT NULL,
    row_count           bigint      NOT NULL,
    days_mask           bigint      NULL,      -- NULL for monthly rows
    refreshed_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (variable_id, geography_type, scenario_family, scenario, model_name,
                 ensemble_member, temporal_resolution, year, month)
);

\echo '--- build: monthly ---'
INSERT INTO catalog_proto.future_availability
      (variable_id, geography_type, scenario_family, scenario, model_name, ensemble_member,
       temporal_resolution, year, month, geography_count, row_count, days_mask)
SELECT variable_id, geography_type, scenario_family, scenario, model_name, ensemble_member,
       temporal_resolution, year, month,
       count(DISTINCT geography_code), count(*), NULL
FROM public.climate_api_futureclimateobservation
WHERE temporal_resolution = 'monthly'
GROUP BY variable_id, geography_type, scenario_family, scenario, model_name, ensemble_member,
         temporal_resolution, year, month;

\echo '--- build: daily ---'
INSERT INTO catalog_proto.future_availability
      (variable_id, geography_type, scenario_family, scenario, model_name, ensemble_member,
       temporal_resolution, year, month, geography_count, row_count, days_mask)
SELECT variable_id, geography_type, scenario_family, scenario, model_name, ensemble_member,
       temporal_resolution, year, month,
       count(DISTINCT geography_code), count(*),
       bit_or(1::bigint << (day - 1))
FROM public.climate_api_futureclimateobservation
WHERE temporal_resolution = 'daily'
GROUP BY variable_id, geography_type, scenario_family, scenario, model_name, ensemble_member,
         temporal_resolution, year, month;

\echo '--- build: hourly (largest slice, ~55M rows) ---'
INSERT INTO catalog_proto.future_availability
      (variable_id, geography_type, scenario_family, scenario, model_name, ensemble_member,
       temporal_resolution, year, month, geography_count, row_count, days_mask)
SELECT variable_id, geography_type, scenario_family, scenario, model_name, ensemble_member,
       temporal_resolution, year, month,
       count(DISTINCT geography_code), count(*),
       bit_or(1::bigint << (day - 1))
FROM public.climate_api_futureclimateobservation
WHERE temporal_resolution = 'hourly'
GROUP BY variable_id, geography_type, scenario_family, scenario, model_name, ensemble_member,
         temporal_resolution, year, month;

------------------------------------------------------------------
-- 2. Historical availability: dataset x variable x source x year x month
------------------------------------------------------------------
CREATE TABLE catalog_proto.historical_availability (
    dataset         text     NOT NULL,   -- 'governorate' or 'protected_area'
    variable_id     integer  NOT NULL,
    source          text     NOT NULL,
    year            smallint NOT NULL,
    month           smallint NOT NULL,
    geography_count integer  NOT NULL,
    row_count       bigint   NOT NULL,
    refreshed_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (dataset, variable_id, source, year, month)
);

\echo '--- build: historical governorate ---'
INSERT INTO catalog_proto.historical_availability
      (dataset, variable_id, source, year, month, geography_count, row_count)
SELECT 'governorate', variable_id, source, year, month,
       count(DISTINCT governorate_id), count(*)
FROM public.climate_api_climateobservation
GROUP BY variable_id, source, year, month;

\echo '--- build: historical protected areas ---'
INSERT INTO catalog_proto.historical_availability
      (dataset, variable_id, source, year, month, geography_count, row_count)
SELECT 'protected_area', variable_id, source, year, month,
       count(DISTINCT protected_area_id), count(*)
FROM public.climate_api_protectedareaclimateobservation
GROUP BY variable_id, source, year, month;

ANALYZE catalog_proto.future_availability;
ANALYZE catalog_proto.historical_availability;

------------------------------------------------------------------
-- 3. MEASUREMENTS
------------------------------------------------------------------
\echo '=== M1. Row counts and sizes ==='
SELECT 'future_availability' AS tbl, count(*) AS n_rows,
       pg_size_pretty(pg_total_relation_size('catalog_proto.future_availability')) AS total_size
FROM catalog_proto.future_availability
UNION ALL
SELECT 'historical_availability', count(*),
       pg_size_pretty(pg_total_relation_size('catalog_proto.historical_availability'))
FROM catalog_proto.historical_availability;

\echo '=== M2. AUDIT: total rows must equal 69,754,932 ==='
SELECT sum(row_count) AS total_rows, sum(row_count) = 69754932 AS matches_batch1
FROM catalog_proto.future_availability;

\echo '=== M3. AUDIT: every series has 27 geographies in every row ==='
SELECT geography_count, count(*) FROM catalog_proto.future_availability GROUP BY 1;

\echo '=== M4. AUDIT: sub-monthly row_count = days x 24(hourly) or x 1(daily) x geographies ==='
SELECT temporal_resolution,
       count(*) AS n_rows,
       count(*) FILTER (
         WHERE row_count <> bit_count(days_mask::bit(64))
                            * geography_count
                            * CASE temporal_resolution WHEN 'hourly' THEN 24 ELSE 1 END
       ) AS mismatches
FROM catalog_proto.future_availability
WHERE temporal_resolution IN ('daily','hourly')
GROUP BY 1;

\echo '=== M5. AUDIT: monthly rows have NULL days_mask, sub-monthly have non-NULL ==='
SELECT temporal_resolution, count(*) FILTER (WHERE days_mask IS NULL) AS null_mask,
       count(*) FILTER (WHERE days_mask IS NOT NULL) AS non_null_mask
FROM catalog_proto.future_availability GROUP BY 1;

\echo '=== M6. AUDIT: historical totals (expect 430,920 gov + 297,600 protected) ==='
SELECT dataset, sum(row_count) FROM catalog_proto.historical_availability GROUP BY 1;

\echo '=== Q1. Variables available in Future mode ==='
EXPLAIN (ANALYZE, BUFFERS)
SELECT DISTINCT v.code
FROM catalog_proto.future_availability a
JOIN public.climate_api_climatevariable v ON v.id = a.variable_id
ORDER BY 1;

\echo '=== Q2. Resolutions for tmx ==='
EXPLAIN (ANALYZE, BUFFERS)
SELECT DISTINCT a.temporal_resolution
FROM catalog_proto.future_availability a
JOIN public.climate_api_climatevariable v ON v.id = a.variable_id
WHERE v.code = 'tmx';

\echo '=== Q3. Scenarios for tmx / hourly ==='
EXPLAIN (ANALYZE, BUFFERS)
SELECT DISTINCT a.scenario
FROM catalog_proto.future_availability a
JOIN public.climate_api_climatevariable v ON v.id = a.variable_id
WHERE v.code = 'tmx' AND a.temporal_resolution = 'hourly';

\echo '=== Q4. Years for tmp / monthly / SSP2-4.5 ==='
EXPLAIN (ANALYZE, BUFFERS)
SELECT DISTINCT a.year
FROM catalog_proto.future_availability a
JOIN public.climate_api_climatevariable v ON v.id = a.variable_id
WHERE v.code = 'tmp' AND a.temporal_resolution = 'monthly' AND a.scenario = 'SSP2-4.5'
ORDER BY 1;

\echo '=== Q5. Months for tmp / monthly / SSP2-4.5 / 2050 ==='
EXPLAIN (ANALYZE, BUFFERS)
SELECT a.month
FROM catalog_proto.future_availability a
JOIN public.climate_api_climatevariable v ON v.id = a.variable_id
WHERE v.code = 'tmp' AND a.temporal_resolution = 'monthly'
  AND a.scenario = 'SSP2-4.5' AND a.year = 2050
ORDER BY 1;

\echo '=== Q6. Days for pre / hourly / SSP2-4.5 / 2050 / month 2 ==='
EXPLAIN (ANALYZE, BUFFERS)
SELECT d AS day
FROM catalog_proto.future_availability a
JOIN public.climate_api_climatevariable v ON v.id = a.variable_id
CROSS JOIN generate_series(1, 31) AS d
WHERE v.code = 'pre' AND a.temporal_resolution = 'hourly'
  AND a.scenario = 'SSP2-4.5' AND a.year = 2050 AND a.month = 2
  AND (a.days_mask >> (d - 1)) & 1 = 1
ORDER BY 1;

\echo '=== Q7. Historical: years for tmp / governorate ==='
EXPLAIN (ANALYZE, BUFFERS)
SELECT DISTINCT h.year
FROM catalog_proto.historical_availability h
JOIN public.climate_api_climatevariable v ON v.id = h.variable_id
WHERE v.code = 'tmp' AND h.dataset = 'governorate'
ORDER BY 1;

\echo '=== P1. Payload size: JSON of all years for tmp/monthly (bytes) ==='
SELECT length(json_agg(DISTINCT a.year)::text) AS payload_bytes
FROM catalog_proto.future_availability a
JOIN public.climate_api_climatevariable v ON v.id = a.variable_id
WHERE v.code = 'tmp' AND a.temporal_resolution = 'monthly';
