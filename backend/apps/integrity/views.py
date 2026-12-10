"""
Integrity API.

Student (mounted under /api/student/):
    POST attempts/<id>/events        batched client-safe telemetry
    POST attempts/<id>/visibility    one completed hidden period

Administrator (mounted under /api/admin/):
    GET  exams/<id>/monitor          live table (HTTP polling)
    POST exams/<id>/close            close the exam and finalise every open attempt
    POST attempts/<id>/force-submit
    GET  attempts/<id>/events        timeline of one attempt
    GET  exams/<id>/incidents        violations / focus / fullscreen / offline incidents per attempt
    GET  exams/<id>/announcements    announcements sent for the exam
    POST exams/<id>/announcements    {message}: send an announcement (append-only)

Student, V2 additions:
    POST attempts/<id>/heartbeat       {visible, focused, question_key?, client_ts?}, max 1 / 15 s
    GET  attempts/<id>/announcements   announcements for my attempt (+ seen flag)
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.attempts import services as attempt_services
from apps.attempts.views import StudentView, session_token
from apps.common.errors import not_found
from apps.common.permissions import IsAdminRole

from . import announcements, heartbeat, incidents, monitor, telemetry
from .models import AttemptEvent, CLIENT_SAFE_KINDS
from .throttles import TelemetryThrottle


class EventSerializer(serializers.Serializer):
    id = serializers.CharField(max_length=56)
    kind = serializers.ChoiceField(choices=sorted(CLIENT_SAFE_KINDS))
    question_key = serializers.CharField(max_length=64, required=False, allow_blank=True)
    client_ts = serializers.DateTimeField(required=False, allow_null=True)
    payload = serializers.DictField(required=False)

    def validate_payload(self, value):
        import json

        from .services import MAX_EVENT_PAYLOAD_CHARS

        if len(json.dumps(value)) > MAX_EVENT_PAYLOAD_CHARS:
            raise serializers.ValidationError("Event payload is too large.")
        return value


class EventBatchSerializer(serializers.Serializer):
    events = serializers.ListField(child=EventSerializer(), allow_empty=True)


class EventsView(StudentView):
    throttle_classes = [TelemetryThrottle]

    def post(self, request, pk):
        s = EventBatchSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(telemetry.record_client_events(request.user, pk, s.validated_data["events"]))


class VisibilitySerializer(serializers.Serializer):
    period_id = serializers.CharField(max_length=50)
    hidden_at = serializers.DateTimeField()
    visible_at = serializers.DateTimeField()
    duration_ms = serializers.IntegerField(min_value=0, max_value=86_400_000)

    def validate(self, attrs):
        if attrs["visible_at"] < attrs["hidden_at"]:
            raise serializers.ValidationError("visible_at must not be before hidden_at.")
        return attrs


class VisibilityView(StudentView):
    throttle_classes = [TelemetryThrottle]

    def post(self, request, pk):
        s = VisibilitySerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(telemetry.report_hidden_period(request.user, pk, session_token(request), dict(s.validated_data)))


class HeartbeatSerializer(serializers.Serializer):
    visible = serializers.BooleanField()
    focused = serializers.BooleanField()
    question_key = serializers.CharField(max_length=64, required=False, allow_blank=True)
    client_ts = serializers.DateTimeField(required=False, allow_null=True)


class HeartbeatView(StudentView):
    throttle_classes = [TelemetryThrottle]

    def post(self, request, pk):
        s = HeartbeatSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(heartbeat.record_heartbeat(request.user, pk, session_token(request), dict(s.validated_data)))


class StudentAnnouncementsView(StudentView):
    def get(self, request, pk):
        return Response(announcements.list_for_student(request.user, pk))


# --- Administrator -----------------------------------------------------------------------------


class AdminView(APIView):
    permission_classes = [IsAdminRole]


class MonitorView(AdminView):
    def get(self, request, pk):
        return Response(monitor.exam_monitor(pk, status_filter=request.query_params.get("status", "")))


class IncidentsView(AdminView):
    def get(self, request, pk):
        kind = request.query_params.get("kind") or None
        if kind and kind not in incidents.INCIDENT_KINDS:
            from apps.common.errors import validation_error

            raise validation_error("Unknown incident kind.", {"allowed": list(incidents.INCIDENT_KINDS)})
        return Response(incidents.exam_incidents(pk, kind=kind, attempt_id=request.query_params.get("attempt_id") or None))


class AnnouncementSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=500)


class AdminAnnouncementsView(AdminView):
    def get(self, request, pk):
        return Response(announcements.list_for_admin(pk))

    def post(self, request, pk):
        s = AnnouncementSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(announcements.create_announcement(pk, request.user, s.validated_data["message"]), status=201)


class CloseExamView(AdminView):
    def post(self, request, pk):
        return Response(attempt_services.close_exam(pk, request.user))


class ForceSubmitView(AdminView):
    def post(self, request, pk):
        attempt = attempt_services.force_submit(pk, request.user)
        return Response({"attempt_id": str(attempt.pk), "status": attempt.status, "submit_reason": attempt.submit_reason})


class AttemptEventsView(AdminView):
    def get(self, request, pk):
        from apps.attempts.models import Attempt

        attempt = Attempt.objects.select_related("user").filter(pk=pk).first()
        if attempt is None:
            raise not_found("Attempt not found.")
        qs = AttemptEvent.objects.filter(attempt=attempt)
        kind = request.query_params.get("kind")
        if kind:
            qs = qs.filter(kind=kind)
        limit = min(int(request.query_params.get("limit", 1000) or 1000), 5000)
        return Response(
            {
                "attempt": {"id": str(attempt.pk), "student": attempt.user.public_name, "status": attempt.status},
                "events": [monitor.serialize_event(e) for e in qs[:limit]],
            }
        )
