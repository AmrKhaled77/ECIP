from django.db import models


class LossDamageEvent(models.Model):
    id = models.BigAutoField(primary_key=True)
    event_title = models.CharField(max_length=255)
    event_type = models.CharField(max_length=100)
    hazard_type = models.CharField(max_length=100)
    event_date = models.DateField(blank=True, null=True)
    governorate_name = models.CharField(max_length=150)
    governorate_code = models.CharField(max_length=50)
    sector = models.CharField(max_length=150)
    economic_loss_egp = models.FloatField(blank=True, null=True)
    affected_people = models.IntegerField(blank=True, null=True)
    fatalities = models.IntegerField(blank=True, null=True)
    damages_description = models.TextField()
    source = models.CharField(max_length=255)
    notes = models.TextField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = 'climate_api_lossdamageevent'

    def __str__(self):
        return f"{self.event_title} ({self.governorate_name})"
