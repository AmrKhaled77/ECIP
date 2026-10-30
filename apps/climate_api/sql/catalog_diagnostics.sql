-- ECIP Interactive Climate Map: read-only diagnostics for catalog design.
-- Run with:  psql "$DATABASE_URL" -f catalog_diagnostics.sql > diagnostics_output.txt
-- Everything runs inside a READ ONLY transaction. Nothing is created, altered or dropped.
-- Several queries scan all ~70M future rows and may take minutes each:
-- run on a replica or at low traffic. Output is intentionally limited with LIMIT.

\timing on
BEGIN READ ONLY;
SET LOCAL statement_timeout = '30min';

\echo '=== 0. Postgres version ==='
SELECT version();

\echo '=== 1a. Constraints on future table ==='
SELECT conname, contype, pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid = 'public.climate_api_futureclimateobservation'::regclass;

\echo '=== 1b. Indexes on future table ==='
SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public' AND tablename = 'climate_api_futureclimateobservation';

\echo '=== 1c. Duplicate rows per full natural key (top 20) ==='
SELECT geography_type, geography_code, variable_id, scenario_family, scenario,
       model_name, ensemble_member, temporal_resolution, year, month, day, hour,
       count(*) AS n
FROM public.climate_api_futureclimateobservation
GROUP BY 1,2,3,4,5,6,7,8,9,10,11,12
HAVING count(*) > 1
ORDER BY n DESC
LIMIT 20;

\echo '=== 2a. Value domains ==='
SELECT 'geography_type' AS col, geography_type AS val, count(*) FROM public.climate_api_futureclimateobservation GROUP BY 2
UNION ALL
SELECT 'temporal_resolution', temporal_resolution, count(*) FROM public.climate_api_futureclimateobservation GROUP BY 2
UNION ALL
SELECT 'scenario_family', scenario_family, count(*) FROM public.climate_api_futureclimateobservation GROUP BY 2
UNION ALL
SELECT 'ensemble_member', ensemble_member, count(*) FROM public.climate_api_futureclimateobservation GROUP BY 2
ORDER BY 1, 2
LIMIT 500;

\echo '=== 2b. Scenario names that map to more than one family ==='
SELECT scenario, array_agg(DISTINCT scenario_family) AS families
FROM public.climate_api_futureclimateobservation
GROUP BY scenario
HAVING count(DISTINCT scenario_family) > 1;

\echo '=== 3. Declared resolution vs actual day/hour NULL pattern ==='
SELECT temporal_resolution,
       (day IS NULL)  AS day_null,
       (hour IS NULL) AS hour_null,
       count(*)
FROM public.climate_api_futureclimateobservation
GROUP BY 1,2,3
ORDER BY 1,2,3;

\echo '=== 4. Hourly rows: hour range, day presence, per variable ==='
SELECT v.code, f.temporal_resolution,
       min(f.hour) AS min_hour, max(f.hour) AS max_hour,
       count(DISTINCT f.hour) AS distinct_hours,
       count(*) FILTER (WHERE f.day IS NULL) AS rows_with_null_day,
       count(*) AS n
FROM public.climate_api_futureclimateobservation f
JOIN public.climate_api_climatevariable v ON v.id = f.variable_id
WHERE f.hour IS NOT NULL OR f.temporal_resolution = 'hourly'
GROUP BY 1,2
ORDER BY 1,2;

\echo '=== 5. Which variables have which actual grain (and year span) ==='
SELECT v.code,
       CASE WHEN f.hour IS NOT NULL THEN 'hourly_like'
            WHEN f.day  IS NOT NULL THEN 'daily_like'
            ELSE 'monthly_like' END AS actual_grain,
       f.temporal_resolution AS declared,
       min(f.year) AS min_year, max(f.year) AS max_year,
       count(DISTINCT f.year) AS n_years,
       count(*) AS n
FROM public.climate_api_futureclimateobservation f
JOIN public.climate_api_climatevariable v ON v.id = f.variable_id
GROUP BY 1,2,3
ORDER BY 1,2,3;

\echo '=== 6a. Month values outside 1..12 (future and historical) ==='
SELECT 'future' AS tbl, count(*) FROM public.climate_api_futureclimateobservation WHERE month NOT BETWEEN 1 AND 12
UNION ALL
SELECT 'historical', count(*) FROM public.climate_api_climateobservation WHERE month NOT BETWEEN 1 AND 12;

\echo '=== 6b. Geography coverage per series: distribution of distinct geography count ==='
SELECT geography_type, n_geo, count(*) AS n_series
FROM (
    SELECT geography_type, variable_id, scenario_family, scenario, model_name,
           ensemble_member, temporal_resolution,
           count(DISTINCT geography_code) AS n_geo
    FROM public.climate_api_futureclimateobservation
    GROUP BY 1,2,3,4,5,6,7
) s
GROUP BY 1,2
ORDER BY 1,2;

\echo '=== 7a. Daily rows: day range per calendar month (calendar quirks) ==='
SELECT month, min(day) AS min_day, max(day) AS max_day, count(DISTINCT day) AS distinct_days
FROM public.climate_api_futureclimateobservation
WHERE day IS NOT NULL
GROUP BY month
ORDER BY month;

\echo '=== 7b. Hourly uniformity: distinct hours-per-day distribution (hourly rows only) ==='
SELECT hours_in_day, count(*) AS n_series_days
FROM (
    SELECT variable_id, scenario, model_name, ensemble_member, geography_code,
           year, month, day, count(DISTINCT hour) AS hours_in_day
    FROM public.climate_api_futureclimateobservation
    WHERE hour IS NOT NULL
    GROUP BY 1,2,3,4,5,6,7,8
) h
GROUP BY 1
ORDER BY 1;

\echo '=== 7c. Variable units (for heat-day threshold of 40 assuming Celsius) ==='
SELECT v.code, v.unit AS variable_unit, f.unit AS observation_unit, count(*)
FROM public.climate_api_futureclimateobservation f
JOIN public.climate_api_climatevariable v ON v.id = f.variable_id
WHERE v.code IN ('tmx', 'tmp', 'tmn')
GROUP BY 1,2,3
ORDER BY 1,2,3;

\echo '=== 8a. Historical: distinct source / data_mode ==='
SELECT source, data_mode, count(*) FROM public.climate_api_climateobservation GROUP BY 1,2 ORDER BY 3 DESC;

\echo '=== 8b. Historical: keys with more than one row ignoring source/data_mode ==='
SELECT count(*) AS keys_with_multiple_rows
FROM (
    SELECT governorate_id, variable_id, year, month
    FROM public.climate_api_climateobservation
    GROUP BY 1,2,3,4
    HAVING count(*) > 1
) d;

\echo '=== 8c. Protected-area historical: same checks ==='
SELECT source, data_mode, count(*) FROM public.climate_api_protectedareaclimateobservation GROUP BY 1,2 ORDER BY 3 DESC;
SELECT count(*) AS keys_with_multiple_rows
FROM (
    SELECT protected_area_id, variable_id, year, month
    FROM public.climate_api_protectedareaclimateobservation
    GROUP BY 1,2,3,4
    HAVING count(*) > 1
) d;

\echo '=== 8d. Historical coverage: years per variable (is a global range misleading?) ==='
SELECT v.code, min(o.year) AS min_year, max(o.year) AS max_year,
       count(DISTINCT o.year) AS n_years,
       count(DISTINCT (o.year, o.month)) AS n_year_months
FROM public.climate_api_climateobservation o
JOIN public.climate_api_climatevariable v ON v.id = o.variable_id
GROUP BY 1
ORDER BY 1;

\echo '=== 9a. Table sizes and estimated rows ==='
SELECT c.relname, c.relkind, c.reltuples::bigint AS est_rows,
       pg_size_pretty(pg_total_relation_size(c.oid)) AS total_size,
       pg_size_pretty(pg_relation_size(c.oid)) AS heap_size
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('climate_api_futureclimateobservation',
                    'climate_api_climateobservation',
                    'climate_api_protectedareaclimateobservation',
                    'climate_api_future_availability',
                    'climate_api_future_catalog');

\echo '=== 9b. Existing materialized views: populated? ==='
SELECT matviewname, ispopulated, pg_size_pretty(pg_total_relation_size(('public.'||matviewname)::regclass)) AS size
FROM pg_matviews
WHERE schemaname = 'public';

\echo '=== 9c. Row counts of existing materialized views ==='
SELECT 'future_availability' AS mv, count(*) FROM public.climate_api_future_availability
UNION ALL
SELECT 'future_catalog', count(*) FROM public.climate_api_future_catalog;

\echo '=== 9d. DB views that reference the materialized views ==='
SELECT schemaname, viewname
FROM pg_views
WHERE definition ILIKE '%future_availability%' OR definition ILIKE '%future_catalog%';

\echo '=== 10. Estimated catalog cardinality (candidate grains) ==='
SELECT 'series' AS grain, count(*) AS rows FROM (
    SELECT 1 FROM public.climate_api_futureclimateobservation
    GROUP BY variable_id, geography_type, scenario_family, scenario, model_name,
             ensemble_member, temporal_resolution,
             (hour IS NOT NULL), (day IS NOT NULL)
) a
UNION ALL
SELECT 'series x year', count(*) FROM (
    SELECT 1 FROM public.climate_api_futureclimateobservation
    GROUP BY variable_id, geography_type, scenario_family, scenario, model_name,
             ensemble_member, temporal_resolution,
             (hour IS NOT NULL), (day IS NOT NULL), year
) b
UNION ALL
SELECT 'series x year x month (sub-monthly only)', count(*) FROM (
    SELECT 1 FROM public.climate_api_futureclimateobservation
    WHERE day IS NOT NULL
    GROUP BY variable_id, geography_type, scenario_family, scenario, model_name,
             ensemble_member, temporal_resolution,
             (hour IS NOT NULL), year, month
) c;

\echo '=== 11. BASELINE timings of the current queries (they execute fully) ==='
\echo '--- 11a. /future-scenarios/ aggregation ---'
EXPLAIN (ANALYZE, BUFFERS)
SELECT scenario_family, scenario, model_name, temporal_resolution, count(id)
FROM public.climate_api_futureclimateobservation
GROUP BY 1,2,3,4
ORDER BY 1,2,3,4;

\echo '--- 11b. Future year min/max used by build_reference_data ---'
EXPLAIN (ANALYZE, BUFFERS)
SELECT min(year), max(year) FROM public.climate_api_futureclimateobservation;

\echo '--- 11c. Distinct scenario used by build_reference_data (monthly) ---'
EXPLAIN (ANALYZE, BUFFERS)
SELECT DISTINCT scenario FROM public.climate_api_futureclimateobservation
WHERE upper(temporal_resolution) = 'MONTHLY'
ORDER BY scenario;

ROLLBACK;
