"""Dataset definitions.

Each dataset knows: which model to query, which filters it supports, how to
order results and how to turn one DB object into a flat export row.
Adding a new dataset = adding one class + registering it in DATASETS.
"""
from django.db.models import Avg, Count, Max, Min

from apps.climate_api.models import (
    ClimateObservation,
    FutureClimateObservation,
    ProtectedAreaClimateObservation,
)

from .constants import EXPORT_COLUMNS, GEOGRAPHY_ALL


def _number(value):
    return None if value is None else float(value)


def make_row(obj, **fields) -> dict:
    """Build a full export row. Columns not provided stay None."""
    row = dict.fromkeys(EXPORT_COLUMNS)
    row.update(
        variable=obj.variable.code,
        variable_name_ar=obj.variable.name_ar,
        variable_name_en=obj.variable.name_en,
        year=obj.year,
        month=obj.month,
        value=_number(obj.value),
        source=obj.source,
    )
    row.update(fields)
    return row


def row_to_list(row: dict) -> list:
    return [row[column] for column in EXPORT_COLUMNS]


class Dataset:
    name = ""
    model = None
    select_related = ("variable",)
    ordering = ()
    geography_lookup = ""
    # request param -> ORM lookup
    filter_lookups = {"variable": "variable__code", "month": "month", "source": "source"}

    def get_queryset(self, params):
        queryset = self.model.objects.select_related(*self.select_related)
        return queryset.filter(**self.build_filters(params)).order_by(*self.ordering)

    def build_filters(self, params) -> dict:
        filters = {
            lookup: params[param]
            for param, lookup in self.filter_lookups.items()
            if params.get(param) not in (None, "")
        }
        geography = params.get("geography_code")
        if geography and geography not in GEOGRAPHY_ALL:
            filters[self.geography_lookup] = geography

        if params.get("year") is not None:
            filters["year"] = params["year"]
        else:
            if params.get("year_from") is not None:
                filters["year__gte"] = params["year_from"]
            if params.get("year_to") is not None:
                filters["year__lte"] = params["year_to"]
        return filters

    def to_row(self, obj) -> dict:
        raise NotImplementedError


class MonthlyObservationDataset(Dataset):
    """Shared logic for historical monthly datasets (governorates, protected areas)."""
    geography_attr = ""
    geography_type = ""

    def to_row(self, obj):
        geography = getattr(obj, self.geography_attr)
        return make_row(
            obj,
            geography_type=self.geography_type,
            geography_code=geography.code,
            geography_name_ar=geography.name_ar,
            geography_name_en=geography.name_en,
            scenario="historical",
            temporal_resolution="monthly",
            unit=obj.variable.unit,
            data_quality="historical_observation",
        )


class HistoricalDataset(MonthlyObservationDataset):
    name = "historical"
    model = ClimateObservation
    select_related = ("governorate", "variable")
    ordering = ("year", "month", "governorate__code", "variable__code")
    geography_lookup = "governorate__code"
    geography_attr = "governorate"
    geography_type = "governorate"


class ProtectedAreaDataset(MonthlyObservationDataset):
    name = "protected_area_historical"
    model = ProtectedAreaClimateObservation
    select_related = ("protected_area", "variable")
    ordering = ("year", "month", "protected_area__code", "variable__code")
    geography_lookup = "protected_area__code"
    geography_attr = "protected_area"
    geography_type = "protected_area"


class FutureDataset(Dataset):
    name = "future"
    model = FutureClimateObservation
    ordering = ("year", "month", "day", "hour", "geography_code", "variable__code")
    geography_lookup = "geography_code"
    filter_lookups = {
        **Dataset.filter_lookups,
        "geography_type": "geography_type",
        "scenario_family": "scenario_family",
        "scenario": "scenario",
        "model_name": "model_name",
        "temporal_resolution": "temporal_resolution",
        "day": "day",
        "hour": "hour",
    }

    def build_filters(self, params):
        # Future data always targets one geography type (default: governorate).
        merged = {"geography_type": "governorate", **params}
        if not merged.get("geography_type"):
            merged["geography_type"] = "governorate"
        return super().build_filters(merged)

    def to_row(self, obj):
        return make_row(
            obj,
            geography_type=obj.geography_type,
            geography_code=obj.geography_code,
            geography_name_ar=obj.geography_name_ar,
            geography_name_en=obj.geography_name_en,
            day=obj.day,
            hour=obj.hour,
            scenario_family=obj.scenario_family,
            scenario=obj.scenario,
            model_name=obj.model_name,
            temporal_resolution=obj.temporal_resolution,
            unit=obj.unit or obj.variable.unit,
            data_quality=obj.data_quality,
        )


DATASETS = {
    dataset.name: dataset
    for dataset in (HistoricalDataset(), ProtectedAreaDataset(), FutureDataset())
}


def get_dataset(name: str) -> Dataset:
    return DATASETS[name]


def summarize(queryset) -> dict:
    return queryset.aggregate(
        records=Count("id"), average=Avg("value"), minimum=Min("value"), maximum=Max("value")
    )
