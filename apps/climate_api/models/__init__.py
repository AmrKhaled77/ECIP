"""
Models package for apps.climate_api.
Exports all models so they can be imported directly from apps.climate_api.models.
"""

from .climate import (
    Governorate,
    ClimateVariable,
    ClimateObservation,
    FutureClimateObservation,
    FutureClimateAvailability,
    HistoricalClimateAvailability,
)
from .protected_areas import (
    ProtectedArea,
    ProtectedAreaClimateObservation,
    ProtectedAreaLocalPhoto,
)
from .risk import (
    RiskGeotiffLayer,
    RiskGovernorateSummary,
    RiskMarkazSummary,
    SectorRiskCategory,
    SectorRiskRaster,
)
from .events import LossDamageEvent
from .uploads import ClimateUploadedFile
from .markaz import (
    Markaz,
    MarkazClimateObservation,
    MarkazFutureClimateObservation,
)
from .upload_history import UploadHistory, UploadHistoryRow

__all__ = [
    'Governorate',
    'ClimateVariable',
    'ClimateObservation',
    'FutureClimateObservation',
    'FutureClimateAvailability',
    'HistoricalClimateAvailability',
    'ProtectedArea',
    'ProtectedAreaClimateObservation',
    'ProtectedAreaLocalPhoto',
    'RiskGeotiffLayer',
    'RiskGovernorateSummary',
    'RiskMarkazSummary',
    'SectorRiskCategory',
    'SectorRiskRaster',
    'LossDamageEvent',
    'ClimateUploadedFile',
    'Markaz',
    'MarkazClimateObservation',
    'MarkazFutureClimateObservation',
    'UploadHistory',
    'UploadHistoryRow',
]
