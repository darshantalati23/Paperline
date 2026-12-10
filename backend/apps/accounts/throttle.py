"""Failed-login throttling (cache based).

A failure is counted per (client IP, email) and, more loosely, per client IP.
After ``LOGIN_FAILURE_LIMIT`` failures inside ``LOGIN_FAILURE_WINDOW_SECONDS``
the next attempt answers ``429 too_many_attempts`` *before* the password is
checked, so a locked pair gains no information. A successful sign-in clears
the pair's counter. The email is hashed in cache keys (no addresses in cache
dumps) and passwords are never touched here.
"""

from __future__ import annotations

import hashlib

from django.conf import settings
from django.core.cache import cache

from apps.common.net import client_ip

IP_WIDE_FACTOR = 5  # an IP may fail this many times more than one (IP, email) pair


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:32]


def _keys(request, identifier: str) -> tuple[str, str]:
    ip = client_ip(request)
    return f"login-fail:{_digest(ip)}:{_digest(identifier)}", f"login-fail-ip:{_digest(ip)}"


def is_locked(request, identifier: str) -> bool:
    pair, ip = _keys(request, identifier.strip().lower())
    limit = settings.LOGIN_FAILURE_LIMIT
    return (cache.get(pair, 0) >= limit) or (cache.get(ip, 0) >= limit * IP_WIDE_FACTOR)


def record_failure(request, identifier: str) -> None:
    window = settings.LOGIN_FAILURE_WINDOW_SECONDS
    for key in _keys(request, identifier.strip().lower()):
        # add() only creates the key (and its expiry) once, so the window is fixed from the first failure.
        cache.add(key, 0, timeout=window)
        try:
            cache.incr(key)
        except ValueError:  # expired between add and incr
            cache.set(key, 1, timeout=window)


def clear_failures(request, identifier: str) -> None:
    cache.delete(_keys(request, identifier.strip().lower())[0])
