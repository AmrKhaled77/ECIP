# apps/climate_api/api/export_center.py
import csv
from django.http import StreamingHttpResponse
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.climate_api.api.auth.permissions import IsAdminOrStaff
from apps.climate_api.models.climate import ClimateObservation, Governorate
from apps.climate_api.models.events import LossDamageEvent
from apps.climate_api.models.risk import RiskGovernorateSummary


class Echo:
    """An object that implements a write method to act as a pseudo-buffer for CSV streaming."""
    def write(self, value):
        return value


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def export_climate_csv(request):
    """
    Stream historical climate observations as a CSV download.
    Query params: governorate, variable, source
    """
    governorate_code = request.GET.get('governorate')
    variable_code = request.GET.get('variable')
    source = request.GET.get('source')

    qs = ClimateObservation.objects.select_related('governorate', 'variable').all()
    if governorate_code:
        qs = qs.filter(governorate__code=governorate_code)
    if variable_code:
        qs = qs.filter(variable__code=variable_code)
    if source:
        qs = qs.filter(source=source)

    def row_generator():
        pseudo_buffer = Echo()
        writer = csv.writer(pseudo_buffer)
        
        # Header row
        yield writer.writerow(['Governorate Code', 'Governorate Name', 'Variable', 'Year', 'Month', 'Value', 'Source'])
        
        # Stream rows in chunks using iterator() to prevent high RAM usage
        for obs in qs.iterator(chunk_size=2000):
            yield writer.writerow([
                obs.governorate.code if obs.governorate else '',
                obs.governorate.name_en if obs.governorate else '',
                obs.variable.code if obs.variable else '',
                obs.year,
                obs.month,
                obs.value,
                obs.source
            ])

    response = StreamingHttpResponse(row_generator(), content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="ecip_climate_export.csv"'
    return response


@api_view(['GET'])
@permission_classes([IsAdminOrStaff])
def export_loss_damage_csv(request):
    """
    Staff-only: Stream sensitive loss and damage event records.
    """
    qs = LossDamageEvent.objects.all().order_by('-event_date')

    def row_generator():
        pseudo_buffer = Echo()
        writer = csv.writer(pseudo_buffer)
        
        yield writer.writerow([
            'Event Title', 'Event Type', 'Hazard Type', 'Date', 
            'Governorate', 'Sector', 'Economic Loss (EGP)', 'Affected People', 'Fatalities'
        ])
        
        for event in qs.iterator(chunk_size=1000):
            yield writer.writerow([
                event.event_title,
                event.event_type,
                event.hazard_type,
                event.event_date,
                event.governorate_name,
                event.sector,
                event.economic_loss_egp,
                event.affected_people,
                event.fatalities
            ])

    response = StreamingHttpResponse(row_generator(), content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="ecip_loss_damage_export.csv"'
    return response