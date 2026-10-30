"""PostgreSQL-backed climate availability catalog maintenance.

The source observations remain authoritative. Rebuilds aggregate them in SQL;
import-time refreshes replace only the affected series and years.
"""
from django.db import connection, transaction

FUTURE_TABLE = 'climate_api_futureclimateobservation'
HIST_GOV_TABLE = 'climate_api_climateobservation'
HIST_PA_TABLE = 'climate_api_protectedareaclimateobservation'
FUTURE_CATALOG = 'climate_api_future_availability_catalog'
HIST_CATALOG = 'climate_api_historical_availability_catalog'


def _require_postgres():
    if connection.vendor != 'postgresql':
        raise RuntimeError('Climate catalog maintenance requires PostgreSQL.')


def _future_sql(where=''):
    return f"""
        SELECT variable_id, geography_type, scenario_family, scenario, model_name,
               ensemble_member, temporal_resolution, year, month,
               count(DISTINCT geography_code)::integer AS geography_count,
               count(*)::bigint AS row_count,
               CASE WHEN temporal_resolution = 'monthly' THEN NULL::bigint
                    ELSE bit_or(1::bigint << (day - 1)) END AS days_mask
        FROM public.{FUTURE_TABLE}
        {where}
        GROUP BY variable_id, geography_type, scenario_family, scenario, model_name,
                 ensemble_member, temporal_resolution, year, month
    """


def _historical_sql(table, dataset, where=''):
    geography = 'governorate_id' if dataset == 'governorate' else 'protected_area_id'
    return f"""
        SELECT '{dataset}'::varchar(20) AS dataset, variable_id, source, data_mode,
               year, month, count(DISTINCT {geography})::integer AS geography_count,
               count(*)::bigint AS row_count
        FROM public.{table} {where}
        GROUP BY variable_id, source, data_mode, year, month
    """


def _insert_future(cursor, where='', params=()):
    cursor.execute(f"""
        INSERT INTO public.{FUTURE_CATALOG}
          (variable_id, geography_type, scenario_family, scenario, model_name,
           ensemble_member, temporal_resolution, year, month, geography_count,
           row_count, days_mask, refreshed_at)
        SELECT aggregated.*, now() AS refreshed_at
        FROM ({_future_sql(where)}) AS aggregated
        ON CONFLICT (variable_id, geography_type, scenario_family, scenario, model_name,
                     ensemble_member, temporal_resolution, year, month)
        DO UPDATE SET geography_count=EXCLUDED.geography_count,
          row_count=EXCLUDED.row_count, days_mask=EXCLUDED.days_mask,
          refreshed_at=now()
    """, params)


def _insert_historical(cursor, dataset, table, where='', params=()):
    cursor.execute(f"""
        INSERT INTO public.{HIST_CATALOG}
          (dataset, variable_id, source, data_mode, year, month, geography_count,
           row_count, refreshed_at)
        SELECT aggregated.*, now() AS refreshed_at
        FROM ({_historical_sql(table, dataset, where)}) AS aggregated
        ON CONFLICT (dataset, variable_id, source, data_mode, year, month)
        DO UPDATE SET geography_count=EXCLUDED.geography_count,
          row_count=EXCLUDED.row_count, refreshed_at=now()
    """, params)


@transaction.atomic
def rebuild_catalog(include_future=True, include_historical=True):
    """Rebuild selected catalogs from source tables in bounded aggregate scans."""
    _require_postgres()
    with connection.cursor() as cursor:
        if include_future:
            cursor.execute(f'DELETE FROM public.{FUTURE_CATALOG}')
            _insert_future(cursor)
        if include_historical:
            cursor.execute(f'DELETE FROM public.{HIST_CATALOG}')
            _insert_historical(cursor, 'governorate', HIST_GOV_TABLE)
            _insert_historical(cursor, 'protected_area', HIST_PA_TABLE)


@transaction.atomic
def refresh_future_series(*, variable_id, geography_type, scenario_family, scenario,
                          model_name, ensemble_member, temporal_resolution, years):
    years = sorted({int(y) for y in years})
    if not years:
        return
    _require_postgres()
    keys = (variable_id, geography_type, scenario_family, scenario, model_name,
            ensemble_member, temporal_resolution)
    with connection.cursor() as cursor:
        cursor.execute(f"""DELETE FROM public.{FUTURE_CATALOG}
            WHERE variable_id=%s AND geography_type=%s AND scenario_family=%s
              AND scenario=%s AND model_name=%s AND ensemble_member=%s
              AND temporal_resolution=%s AND year = ANY(%s)""", (*keys, years))
        _insert_future(cursor, """WHERE variable_id=%s AND geography_type=%s AND scenario_family=%s
            AND scenario=%s AND model_name=%s AND ensemble_member=%s
            AND temporal_resolution=%s AND year = ANY(%s)""", (*keys, years))


@transaction.atomic
def refresh_historical_scope(*, dataset, variable_id, source, data_mode, years):
    years = sorted({int(y) for y in years})
    if not years:
        return
    _require_postgres()
    table = HIST_GOV_TABLE if dataset == 'governorate' else HIST_PA_TABLE
    if dataset not in ('governorate', 'protected_area'):
        raise ValueError('dataset must be governorate or protected_area')
    with connection.cursor() as cursor:
        cursor.execute(f"""DELETE FROM public.{HIST_CATALOG}
            WHERE dataset=%s AND variable_id=%s AND source=%s AND data_mode=%s
              AND year = ANY(%s)""", (dataset, variable_id, source, data_mode, years))
        _insert_historical(cursor, dataset, table,
            'WHERE variable_id=%s AND source=%s AND data_mode=%s AND year = ANY(%s)',
            (variable_id, source, data_mode, years))


def audit_catalog(check_duplicates=False):
    """Return actionable consistency checks without rescanning raw duplicates by default."""
    _require_postgres()
    checks = {}
    with connection.cursor() as cursor:
        cursor.execute(f"""
            WITH expected AS ({_future_sql()}), missing AS (
              SELECT * FROM expected EXCEPT SELECT variable_id, geography_type,
                scenario_family, scenario, model_name, ensemble_member,
                temporal_resolution, year, month, geography_count, row_count, days_mask
              FROM public.{FUTURE_CATALOG}
            ), extra AS (
              SELECT variable_id, geography_type, scenario_family, scenario, model_name,
                ensemble_member, temporal_resolution, year, month, geography_count,
                row_count, days_mask FROM public.{FUTURE_CATALOG}
              EXCEPT SELECT * FROM expected
            ) SELECT (SELECT count(*) FROM missing), (SELECT count(*) FROM extra)
        """)
        checks['future_mismatches'] = dict(zip(('missing', 'stale_or_wrong'), cursor.fetchone()))
        cursor.execute(f"""
            WITH expected AS ({_historical_sql(HIST_GOV_TABLE, 'governorate')}
              UNION ALL {_historical_sql(HIST_PA_TABLE, 'protected_area')}),
            missing AS (SELECT * FROM expected EXCEPT SELECT dataset, variable_id, source,
              data_mode, year, month, geography_count, row_count FROM public.{HIST_CATALOG}),
            extra AS (SELECT dataset, variable_id, source, data_mode, year, month,
              geography_count, row_count FROM public.{HIST_CATALOG} EXCEPT SELECT * FROM expected)
            SELECT (SELECT count(*) FROM missing), (SELECT count(*) FROM extra)
        """)
        checks['historical_mismatches'] = dict(zip(('missing', 'stale_or_wrong'), cursor.fetchone()))
        cursor.execute(f"""SELECT count(*) FROM public.{FUTURE_TABLE}
          WHERE month NOT BETWEEN 1 AND 12 OR year NOT BETWEEN 1 AND 9999
             OR temporal_resolution NOT IN ('monthly','daily','hourly')
             OR (temporal_resolution='monthly' AND (day IS NOT NULL OR hour IS NOT NULL))
             OR (temporal_resolution='daily' AND (day IS NULL OR hour IS NOT NULL OR day NOT BETWEEN 1 AND 31))
             OR (temporal_resolution='hourly' AND (day IS NULL OR hour IS NULL OR day NOT BETWEEN 1 AND 31 OR hour NOT BETWEEN 0 AND 23))""")
        checks['invalid_future_rows'] = cursor.fetchone()[0]
        cursor.execute(f"""SELECT count(*) FROM public.{FUTURE_CATALOG} a
          WHERE a.days_mask IS NOT NULL AND a.month=2 AND (
            ((a.days_mask >> 28) & 1)=1 AND NOT (a.year % 4=0 AND (a.year % 100<>0 OR a.year % 400=0))
            OR ((a.days_mask >> 28) & 1)=0 AND (a.year % 4=0 AND (a.year % 100<>0 OR a.year % 400=0)))""")
        checks['leap_day_mask_errors'] = cursor.fetchone()[0]
        cursor.execute(f"""SELECT variable_id, temporal_resolution, scenario_family, scenario,
          count(DISTINCT model_name), min(year), max(year), count(DISTINCT year),
          count(DISTINCT (year, month))
          FROM public.{FUTURE_CATALOG}
          GROUP BY variable_id, temporal_resolution, scenario_family, scenario ORDER BY 1,2,3,4""")
        checks['scenario_model_year_coverage'] = [dict(zip(
            ('variable_id','resolution','family','scenario','models','min_year','max_year','years','year_months'), row
        )) for row in cursor.fetchall()]
        cursor.execute(f"""SELECT temporal_resolution, count(*) FILTER (WHERE days_mask IS NULL),
          count(*) FILTER (WHERE days_mask IS NOT NULL),
          count(*) FILTER (WHERE temporal_resolution IN ('daily','hourly') AND row_count <>
            bit_count(days_mask::bit(64)) * geography_count *
            CASE temporal_resolution WHEN 'hourly' THEN 24 ELSE 1 END)
          FROM public.{FUTURE_CATALOG} GROUP BY temporal_resolution ORDER BY temporal_resolution""")
        checks['resolution_day_mask_counts'] = [dict(zip(
            ('resolution','null_masks','non_null_masks','submonthly_row_count_mismatches'), row
        )) for row in cursor.fetchall()]
        checks['mask_semantics_errors'] = sum(
            row['non_null_masks'] if row['resolution'] == 'monthly' else row['null_masks']
            for row in checks['resolution_day_mask_counts']
        )
        cursor.execute(f"""SELECT 'governorate' AS dataset, count(*) FROM public.{HIST_GOV_TABLE}
          WHERE month NOT BETWEEN 1 AND 12 UNION ALL SELECT 'protected_area', count(*)
          FROM public.{HIST_PA_TABLE} WHERE month NOT BETWEEN 1 AND 12""")
        checks['invalid_historical_months'] = dict(cursor.fetchall())
        cursor.execute(f"""SELECT scenario, count(DISTINCT scenario_family)
          FROM public.{FUTURE_CATALOG} GROUP BY scenario
          HAVING count(DISTINCT scenario_family) > 1 ORDER BY scenario""")
        checks['scenario_family_collisions'] = [dict(zip(('scenario','family_count'), row)) for row in cursor.fetchall()]
        if check_duplicates:
            cursor.execute(f"""SELECT count(*) FROM (
              SELECT geography_type, geography_code, variable_id, scenario_family, scenario,
                model_name, ensemble_member, temporal_resolution, year, month, day, hour
              FROM public.{FUTURE_TABLE}
              GROUP BY geography_type, geography_code, variable_id, scenario_family, scenario,
                model_name, ensemble_member, temporal_resolution, year, month, day, hour
              HAVING count(*) > 1) duplicates""")
            checks['duplicate_future_natural_keys'] = cursor.fetchone()[0]
            cursor.execute(f"""SELECT count(*) FROM (
              SELECT governorate_id, variable_id, year, month, source, data_mode
              FROM public.{HIST_GOV_TABLE}
              GROUP BY governorate_id, variable_id, year, month, source, data_mode
              HAVING count(*) > 1 UNION ALL
              SELECT protected_area_id, variable_id, year, month, source, data_mode
              FROM public.{HIST_PA_TABLE}
              GROUP BY protected_area_id, variable_id, year, month, source, data_mode
              HAVING count(*) > 1) duplicates""")
            checks['duplicate_historical_natural_keys'] = cursor.fetchone()[0]
    return checks
