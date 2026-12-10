"""
The single source of "now" for time-sensitive examination logic.

Timing decisions (may a student start, is a write late, has a section window
closed) must call ``clock.now()`` rather than ``timezone.now()`` directly so
tests can move time deterministically::

    from apps.common import clock
    monkeypatch.setattr(clock, "now", lambda: fixed_datetime)

Always returns an aware UTC datetime.
"""

from __future__ import annotations

from datetime import datetime

from django.utils import timezone


def now() -> datetime:
    return timezone.now()
