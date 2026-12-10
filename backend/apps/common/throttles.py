"""DRF throttle classes other modules attach to their views.

Scopes and rates live in ``settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']``:

* ``telemetry`` - integrity events, visibility changes, heartbeats.
* ``uploads``   - image / archive uploads.
* ``register``  - public registration (per client IP).

Usage::

    class EventView(APIView):
        throttle_classes = [TelemetryThrottle]

Rejected requests answer ``429`` in the uniform error shape with a
``Retry-After`` header. Counters live in the Django cache (``CACHES``).
"""

from __future__ import annotations

from rest_framework.throttling import AnonRateThrottle, UserRateThrottle


class TelemetryThrottle(UserRateThrottle):
    scope = "telemetry"


class UploadThrottle(UserRateThrottle):
    scope = "uploads"


class RegisterThrottle(AnonRateThrottle):
    scope = "register"
