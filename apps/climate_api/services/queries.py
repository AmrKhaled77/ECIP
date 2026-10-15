"""
Database query helpers / service layer.

Keeps complex ORM queries out of views.
"""
from django.db import  transaction
from models import RiskGeoTIFFLayer


def upsert_layer(lookup: dict, values: dict):
    with transaction.atomic():
        layer = RiskGeoTIFFLayer.objects.filter(**lookup).first()
        created = layer is None
        old_path = None

        if created:
            layer = RiskGeoTIFFLayer(**lookup)
        else:
            old_path = layer.raster_file_path

        for field, value in values.items():
            setattr(layer, field, value)
        layer.save()

    return layer, created, old_path

