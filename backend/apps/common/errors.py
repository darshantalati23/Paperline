"""
Uniform API error format.

Every error response has the shape::

    {"error": {"code": "machine_readable_code", "message": "Human text", "details": {...}}}

`code` values are stable and documented in docs/API.md so the frontend can
react to specific situations (for example `stale_revision` or
`session_superseded`) without parsing messages.
"""

from __future__ import annotations

from typing import Any

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


class ApiError(exceptions.APIException):
    """An error with an explicit machine-readable code and optional details."""

    def __init__(
        self,
        code: str,
        message: str,
        http_status: int = status.HTTP_400_BAD_REQUEST,
        details: Any = None,
    ):
        super().__init__(detail=message, code=code)
        self.status_code = http_status
        self.error_code = code
        self.message = message
        self.details = details


def validation_error(message: str, details: Any = None) -> ApiError:
    return ApiError("validation_error", message, status.HTTP_400_BAD_REQUEST, details)


def conflict(code: str, message: str, details: Any = None) -> ApiError:
    return ApiError(code, message, status.HTTP_409_CONFLICT, details)


def forbidden(code: str, message: str, details: Any = None) -> ApiError:
    return ApiError(code, message, status.HTTP_403_FORBIDDEN, details)


def not_found(message: str = "Not found.") -> ApiError:
    return ApiError("not_found", message, status.HTTP_404_NOT_FOUND)


_DEFAULT_CODES = {
    400: "bad_request",
    401: "not_authenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    429: "throttled",
}


def exception_handler(exc, context):
    """DRF exception hook that converts every error into the uniform shape."""
    if isinstance(exc, ApiError):
        return Response(
            {"error": {"code": exc.error_code, "message": exc.message, "details": exc.details}},
            status=exc.status_code,
        )
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = drf_exception_handler(exc, context)
    if response is None:
        return None  # unhandled -> Django 500 (details are never leaked)

    data = response.data
    if isinstance(exc, exceptions.ValidationError):
        body = {"code": "validation_error", "message": "The submitted data is invalid.", "details": data}
    else:
        message = data.get("detail") if isinstance(data, dict) else str(data)
        # 401 and 403 are both used by DRF for anonymous users; normalise to 401.
        code = _DEFAULT_CODES.get(response.status_code, "error")
        if isinstance(exc, (exceptions.NotAuthenticated, exceptions.AuthenticationFailed)):
            response.status_code = status.HTTP_401_UNAUTHORIZED
            code = "not_authenticated"
        body = {"code": code, "message": str(message), "details": None}
    response.data = {"error": body}
    return response
