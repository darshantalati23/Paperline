"""
Authentication endpoints (session based, same-origin).

    GET  /api/auth/csrf       -> sets the CSRF cookie
    POST /api/auth/register   -> creates a *student* account and logs in
    POST /api/auth/login      -> {email, password} (legacy {username, password} accepted)
    POST /api/auth/logout
    GET  /api/auth/me
"""

from __future__ import annotations

import hashlib
import re

from django.contrib.auth import authenticate, login, logout, password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.auth import enforce_csrf
from apps.common.errors import ApiError
from apps.common.throttles import RegisterThrottle

from . import throttle
from .models import Role, User, normalise_email


def serialize_user(user: User) -> dict:
    return {
        "id": user.pk,
        "email": user.email,
        "username": user.username,
        "display_name": user.public_name,
        "role": user.role,
    }


def derive_username(email: str) -> str:
    """Internal username for a new account: the normalised email itself.

    The email is already unique case-insensitively, so the username is too;
    addresses longer than the username column are shortened with a digest.
    """
    email = normalise_email(email)
    if len(email) <= 150:
        return email
    digest = hashlib.sha256(email.encode()).hexdigest()[:12]
    return f"{email[:130]}-{digest}"


def find_user_for_login(identifier: str) -> User | None:
    """Resolve ``identifier`` (email, or a legacy username) to a user."""
    identifier = identifier.strip()
    if not identifier:
        return None
    if "@" in identifier:
        user = User.objects.filter(email__iexact=normalise_email(identifier)).first()
        if user is not None:
            return user
    return User.objects.filter(username__iexact=identifier).first()


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request):
        return Response({"ok": True})


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=150)
    display_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, min_length=8, max_length=128)
    # NOTE: there is deliberately no "role" field. Unknown fields are ignored,
    # so a client sending {"role": "admin"} still gets a student account.

    def validate_email(self, value: str) -> str:
        value = normalise_email(value)
        if value.endswith(".invalid") or re.search(r"\s", value):
            raise serializers.ValidationError("Enter a valid email address.")
        return value


class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [RegisterThrottle]

    def post(self, request):
        enforce_csrf(request)
        ser = RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        email = data["email"]
        if User.objects.filter(email__iexact=email).exists():
            raise ApiError("email_taken", "That email is already registered.")
        candidate = User(
            username=derive_username(email),
            email=email,
            display_name=data.get("display_name", ""),
            role=Role.STUDENT,
        )
        try:
            password_validation.validate_password(data["password"], candidate)
        except DjangoValidationError as exc:
            raise ApiError("weak_password", " ".join(exc.messages), details={"password": exc.messages})
        candidate.set_password(data["password"])
        try:
            with transaction.atomic():
                candidate.save()
        except IntegrityError:  # lost a race with a concurrent registration
            raise ApiError("email_taken", "That email is already registered.")
        login(request, candidate)
        return Response(serialize_user(candidate), status=status.HTTP_201_CREATED)


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def post(self, request):
        enforce_csrf(request)
        identifier = str(request.data.get("email") or request.data.get("username") or "").strip()
        password = str(request.data.get("password", ""))
        if throttle.is_locked(request, identifier):
            raise ApiError(
                "too_many_attempts",
                "Too many failed sign-in attempts. Wait a few minutes and try again.",
                status.HTTP_429_TOO_MANY_REQUESTS,
            )
        found = find_user_for_login(identifier)
        # An unknown identifier still goes through authenticate() so the
        # response time does not reveal whether the account exists.
        user = authenticate(request, username=found.username if found else identifier, password=password)
        if user is None or not user.is_active:
            throttle.record_failure(request, identifier)
            raise ApiError("invalid_credentials", "Incorrect email or password.", status.HTTP_400_BAD_REQUEST)
        throttle.clear_failures(request, identifier)
        login(request, user)  # rotates the session key and the CSRF token
        return Response(serialize_user(user))


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        logout(request)
        return Response({"ok": True})


class MeView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        if not request.user.is_authenticated:
            return Response({"user": None})
        return Response({"user": serialize_user(request.user)})
