"""Scoped throttling that works even when REST_FRAMEWORK has no throttle rates.

Plain ScopedRateThrottle raises ImproperlyConfigured when a scope has no rate in
settings. ECIP does not define any, so we fall back to DEFAULT_THROTTLE_RATES.
"""
from rest_framework.settings import api_settings
from rest_framework.throttling import ScopedRateThrottle

from .constants import DEFAULT_THROTTLE_RATES


class ExportScopedThrottle(ScopedRateThrottle):
    def get_rate(self):
        rates = {**DEFAULT_THROTTLE_RATES, **(api_settings.DEFAULT_THROTTLE_RATES or {})}
        return rates.get(self.scope)
