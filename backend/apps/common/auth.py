"""
Authentication helpers.

Paperline uses Django's session cookie authentication. DRF's
`SessionAuthentication` already enforces CSRF for authenticated requests; the
anonymous endpoints that change state (login, registration) call
`enforce_csrf` explicitly so that login-CSRF is not possible either.
"""

from __future__ import annotations

from django.middleware.csrf import CsrfViewMiddleware
from rest_framework import exceptions
from rest_framework.authentication import SessionAuthentication


class CsrfEnforcedSessionAuthentication(SessionAuthentication):
    """Session authentication (CSRF checked for every unsafe authenticated request)."""


class _CsrfCheck(CsrfViewMiddleware):
    def _reject(self, request, reason):  # noqa: D401 - Django hook
        return reason


def enforce_csrf(request) -> None:
    """Validate the CSRF token on an anonymous request, raising 403 on failure."""
    check = _CsrfCheck(lambda req: None)
    check.process_request(request)
    reason = check.process_view(request, None, (), {})
    if reason:
        raise exceptions.PermissionDenied(f"CSRF failed: {reason}")
