"""
Rate limiting for the student telemetry endpoints (events, visibility, heartbeat).

The platform configuration may define ``REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["telemetry"]``.
When the scope is missing (older settings, tests) a sane default applies so the
endpoints are never unthrottled. Keyed by user id, so a shared network does not
throttle classmates.
"""

from __future__ import annotations

from rest_framework.settings import api_settings
from rest_framework.throttling import SimpleRateThrottle

DEFAULT_TELEMETRY_RATE = "240/min"


class TelemetryThrottle(SimpleRateThrottle):
    scope = "telemetry"

    def get_rate(self):
        rates = api_settings.DEFAULT_THROTTLE_RATES or {}
        return rates.get(self.scope) or DEFAULT_TELEMETRY_RATE

    def get_cache_key(self, request, view):
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return None  # authentication/permission classes reject anonymous users anyway
        return self.cache_format % {"scope": self.scope, "ident": user.pk}
