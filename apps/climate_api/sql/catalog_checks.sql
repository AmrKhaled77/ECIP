\timing on

\echo === C1. models, years and gaps per variable/scenario/resolution ===
SELECT v.code, a.scenario, a.temporal_resolution,
       count(DISTINCT a.model_name) AS models,
       min(a.year) AS y_min, max(a.year) AS y_max,
       count(DISTINCT a.year) AS n_years,
       (max(a.year) - min(a.year) + 1) - count(DISTINCT a.year) AS missing_years
FROM catalog_proto.future_availability a
JOIN climate_api_climatevariable v ON v.id = a.variable_id
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;

\echo === C2. Feb 29 check (both columns must be 0) ===
SELECT
  count(*) FILTER (WHERE ((days_mask >> 28) & 1) = 1
     AND NOT (year % 4 = 0 AND (year % 100 <> 0 OR year % 400 = 0))) AS feb29_in_non_leap,
  count(*) FILTER (WHERE ((days_mask >> 28) & 1) = 0
     AND (year % 4 = 0 AND (year % 100 <> 0 OR year % 400 = 0))) AS leap_missing_feb29
FROM catalog_proto.future_availability
WHERE month = 2 AND days_mask IS NOT NULL;
