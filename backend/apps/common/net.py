"""Client address helper that is safe behind a known number of proxies."""

from __future__ import annotations

from django.conf import settings


def client_ip(request) -> str:
    """Best-effort client address.

    ``X-Forwarded-For`` is client-controlled for every entry the trusted
    proxies did not append, so only the entry ``PAPERLINE_TRUSTED_PROXIES``
    positions from the right is believed. With 0 trusted proxies the socket
    address is used and the header is ignored entirely.
    """
    remote = request.META.get("REMOTE_ADDR", "") or "unknown"
    proxies = getattr(settings, "PAPERLINE_TRUSTED_PROXIES", 0)
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if proxies <= 0 or not forwarded:
        return remote
    addresses = [a.strip() for a in forwarded.split(",") if a.strip()]
    if not addresses:
        return remote
    return addresses[-min(proxies, len(addresses))]
