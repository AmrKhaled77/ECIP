# ECIP Interactive Climate Map — Steps 2–4 handoff

## Completed

- Added two managed catalog models: future availability at series/year/month grain, and historical availability at dataset/variable/source/data-mode/year/month grain.
- Added migration `0003_climate_availability_catalog`. It creates only `climate_api_future_availability_catalog` and `climate_api_historical_availability_catalog`; it does not alter the source observations or the existing `climate_api_future_availability` materialized view.
- Added full rebuild, scoped refresh, and consistency audit commands. Future masks use PostgreSQL `bit_or` over calendar days; monthly rows use a null mask, daily/hourly rows use a day-of-month bit mask. Leap-year checks use Gregorian rules.
- Integrated catalog refresh into the NetCDF import transaction. Each imported variable refreshes just its affected years and series; deletes/replacements, no-data years, and retries recompute coverage from the authoritative rows. A catalog refresh error rolls back that file's source changes.
- Used the supplied SQL prototype results: 69,754,932 source rows, 27 geographies per availability row, no sub-monthly row-count mismatches, correct monthly/sub-monthly mask nullability, and no Feb-29 mask errors. These diagnostics were not rerun.

## Apply and populate

1. Back up the database and apply the migration: `python manage.py migrate climate_api 0003_climate_availability_catalog`.
2. Build initial availability from the real source tables: `python manage.py rebuild_climate_catalog`.
3. Check source/catalog consistency: `python manage.py audit_climate_catalog`.
4. For large-table duplicate natural-key scans, opt in with `python manage.py audit_climate_catalog --deep-duplicates`.

The rebuild scans the source tables and should be scheduled during a suitable maintenance window. No migration or catalog population was run for this handoff.

## Incremental refresh

The importer calls the refresh service automatically inside its source-data transaction. For manual repairs, use `python manage.py refresh_climate_catalog --dataset future --variable-id ID --years 2050,2051 --geography-type governorate --scenario-family SSP --scenario SSP2-4.5 --model-name MODEL --ensemble-member r1i1p1f1 --resolution daily`.

Historical example: `python manage.py refresh_climate_catalog --dataset governorate --variable-id ID --source SOURCE --data-mode imported --years 1990,1991`. Use `--dataset protected_area` for the protected-area source table. With no dataset/scope, the command performs a full refresh; use that only when intended.

## Prerequisites for Step 5 — Backend Cascade API

- Apply migration `0003` and run the initial rebuild before serving catalog-backed selectors.
- The API can query `FutureClimateAvailability` joined by `variable_id` to `ClimateVariable`, and filter by geography type, scenario family/scenario, model, ensemble member, and temporal resolution. Rows supply available years/months, geography counts, row counts, and day masks.
- Historical selectors should filter `HistoricalClimateAvailability` by dataset, variable, source, data mode, year, and month.
- Keep selectors scoped to the selected series. Interpret `days_mask` bit `day - 1` as availability for that calendar day; for hourly data the mask means one or more hours exist for that day, not that all 24 hours exist.
- Keep the existing materialized views and source observation tables intact. Catalog refresh remains a backend data-maintenance operation; the Cascade API should read catalog rows and not aggregate the 70M-row future table per request.

## Verification status and limits

- `compileall apps/climate_api`: PASS.
- `manage.py check --settings=config.settings.dev`: PASS.
- `makemigrations climate_api --check --dry-run`: PASS (no uncommitted model changes detected).
- `manage.py test --settings=config.settings.dev`: NOT PASS. Existing suite discovery reported 4 errors: `pytest` is absent from the environment; 3 risk-layer-filter tests fail because they pass Django `WSGIRequest` objects without `query_params`. Risk-map code was left untouched as requested.
- Live migration, catalog rebuild, source/catalog audit, and database-backed importer verification: NOT RUN. PostgreSQL state was not assumed or changed.
