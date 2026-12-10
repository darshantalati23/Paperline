"""Response-header hardening applied to every response (see docs/SECURITY.md)."""

from __future__ import annotations

from django.conf import settings
from django.utils.cache import patch_vary_headers


class SecurityHeadersMiddleware:
    """Adds the security headers and the no-store policy for API responses.

    * ``/api/*``: ``Cache-Control: no-store, private`` always (overrides any
      view-level value, including private image delivery) and ``Vary: Cookie``
      so no shared cache can ever serve one user's data to another.
    * Everywhere: ``X-Content-Type-Options``, ``Referrer-Policy``,
      ``Permissions-Policy``, ``X-Frame-Options`` and, for non-API responses,
      the single-page app's Content-Security-Policy.
    * Fingerprinted build assets keep the long-lived caching WhiteNoise gives
      them; only index/HTML and API responses are never cached.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        path = request.path
        is_api = path.startswith("/api/")

        if is_api:
            response["Cache-Control"] = "no-store, private"
            patch_vary_headers(response, ("Cookie",))
        elif "text/html" in response.get("Content-Type", ""):
            # The SPA shell embeds a CSRF cookie decision: never cache it.
            response["Cache-Control"] = "no-store, private"
            patch_vary_headers(response, ("Cookie",))

        response["X-Content-Type-Options"] = "nosniff"
        response["Referrer-Policy"] = "same-origin"
        response["Permissions-Policy"] = settings.PERMISSIONS_POLICY
        response["X-Frame-Options"] = "DENY"
        if not path.startswith("/django-admin/"):
            response["Content-Security-Policy"] = settings.CONTENT_SECURITY_POLICY
        return response
