"""
Authentication endpoints (session based, same-origin).

    GET  /api/auth/csrf       -> sets the CSRF cookie
    POST /api/auth/register   -> creates a *student* account and logs in
    POST /api/auth/login
    POST /api/auth/logout
    GET  /api/auth/me
"""

from __future__ import annotations

from django.contrib.auth import authenticate, login, logout, password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.views.decorators.csrf import ensure_csrf_cookie
from django.utils.decorators import method_decorator
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.auth import enforce_csrf
from apps.common.errors import ApiError

from .models import Role, User


def serialize_user(user: User) -> dict:
    return {
        "id": user.pk,
        "username": user.username,
        "display_name": user.public_name,
        "role": user.role,
    }


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request):
        return Response({"ok": True})


class RegisterSerializer(serializers.Serializer):
    username = serializers.RegexField(r"^[A-Za-z0-9_.-]{3,40}$", error_messages={
        "invalid": "Use 3–40 letters, digits, dots, dashes or underscores."
    })
    display_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, min_length=8, max_length=128)
    # NOTE: there is deliberately no "role" field. Unknown fields are ignored,
    # so a client sending {"role": "admin"} still gets a student account.


class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def post(self, request):
        enforce_csrf(request)
        ser = RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        if User.objects.filter(username__iexact=data["username"]).exists():
            raise ApiError("username_taken", "That username is already registered.")
        candidate = User(
            username=data["username"],
            email=data.get("email", ""),
            display_name=data.get("display_name", ""),
            role=Role.STUDENT,
        )
        try:
            password_validation.validate_password(data["password"], candidate)
        except DjangoValidationError as exc:
            raise ApiError("weak_password", " ".join(exc.messages), details={"password": exc.messages})
        candidate.set_password(data["password"])
        candidate.save()
        login(request, candidate)
        return Response(serialize_user(candidate), status=status.HTTP_201_CREATED)


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def post(self, request):
        enforce_csrf(request)
        username = str(request.data.get("username", "")).strip()
        password = str(request.data.get("password", ""))
        user = authenticate(request, username=username, password=password)
        if user is None or not user.is_active:
            raise ApiError("invalid_credentials", "Incorrect username or password.", status.HTTP_400_BAD_REQUEST)
        login(request, user)  # rotates the session key (session fixation protection)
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
