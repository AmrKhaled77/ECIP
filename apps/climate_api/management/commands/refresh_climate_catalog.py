from django.core.management.base import BaseCommand, CommandError

from apps.climate_api.services.availability_catalog import (
    rebuild_catalog, refresh_future_series, refresh_historical_scope,
)


class Command(BaseCommand):
    help = 'Incrementally refresh one imported series, or rebuild selected catalogs when no scope is given.'

    def add_arguments(self, parser):
        parser.add_argument('--dataset', choices=('future','governorate','protected_area'))
        parser.add_argument('--variable-id', type=int)
        parser.add_argument('--years', help='Comma-separated years for the affected source scope.')
        parser.add_argument('--source')
        parser.add_argument('--data-mode', default='')
        parser.add_argument('--geography-type')
        parser.add_argument('--scenario-family')
        parser.add_argument('--scenario')
        parser.add_argument('--model-name')
        parser.add_argument('--ensemble-member')
        parser.add_argument('--resolution', choices=('monthly','daily','hourly'))

    def handle(self, *args, **o):
        if not o['dataset']:
            rebuild_catalog()
            self.stdout.write(self.style.SUCCESS('Full catalog refresh completed.'))
            return
        try:
            years = [int(y.strip()) for y in (o['years'] or '').split(',') if y.strip()]
        except ValueError as exc:
            raise CommandError('--years must be comma-separated integers.') from exc
        if not years:
            raise CommandError('--years must include at least one year.')
        required = ['variable_id', 'years']
        if o['dataset'] == 'future':
            required += ['geography_type','scenario_family','scenario','model_name','ensemble_member','resolution']
            missing = [name for name in required if o.get(name) is None]
            if missing:
                raise CommandError('Future refresh needs --' + ', --'.join(missing) + '.')
            refresh_future_series(variable_id=o['variable_id'], geography_type=o['geography_type'],
                scenario_family=o['scenario_family'], scenario=o['scenario'], model_name=o['model_name'],
                ensemble_member=o['ensemble_member'], temporal_resolution=o['resolution'], years=years)
        else:
            required += ['source']
            missing = [name for name in required if o.get(name) is None]
            if missing:
                raise CommandError('Historical refresh needs --' + ', --'.join(missing) + '.')
            refresh_historical_scope(dataset=o['dataset'], variable_id=o['variable_id'], source=o['source'],
                data_mode=o['data_mode'], years=years)
        self.stdout.write(self.style.SUCCESS('Affected catalog scope refreshed.'))
