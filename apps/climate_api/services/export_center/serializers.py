"""Validation of query-string parameters (no manual int() parsing anywhere)."""
from rest_framework import serializers

from .datasets import DATASETS


def _text():
    return serializers.CharField(required=False, allow_blank=True)


class ExportQuerySerializer(serializers.Serializer):
    dataset = serializers.ChoiceField(choices=sorted(DATASETS), default="historical")

    variable = _text()
    geography_code = _text()
    geography_type = _text()  # future dataset only
    source = _text()
    scenario_family = _text()
    scenario = _text()
    model_name = _text()
    temporal_resolution = _text()

    year = serializers.IntegerField(required=False)
    year_from = serializers.IntegerField(required=False)
    year_to = serializers.IntegerField(required=False)
    month = serializers.IntegerField(required=False, min_value=1, max_value=12)
    day = serializers.IntegerField(required=False, min_value=1, max_value=31)
    hour = serializers.IntegerField(required=False, min_value=0, max_value=23)

    limit = serializers.IntegerField(required=False, min_value=1)
    offset = serializers.IntegerField(required=False, min_value=0, default=0)

    def validate(self, attrs):
        start, end = attrs.get("year_from"), attrs.get("year_to")
        if start is not None and end is not None and start > end:
            raise serializers.ValidationError(
                {"year_from": "year_from must be less than or equal to year_to."}
            )
        return attrs


class RiskLayerQuerySerializer(serializers.Serializer):
    sector_code = _text()
    subsector_code = _text()
    hazard_code = _text()
    scenario = _text()
    year = serializers.IntegerField(required=False)
    limit = serializers.IntegerField(required=False, min_value=1)
