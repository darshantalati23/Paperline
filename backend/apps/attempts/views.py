"""
Student attempt API (mounted under /api/student/). Views are thin: they
authenticate, validate the request shape and delegate to ``services``.

    GET  exams                              catalogue with availability
    GET  exams/<id>                         pre-start information
    POST exams/<id>/start                   {acknowledged, takeover?}
    GET  attempts/<id>                      full console state
    GET  attempts/<id>/clock                resync clock
    POST attempts/<id>/takeover             new session token
    PUT  attempts/<id>/responses/<qkey>     autosave one answer
    POST attempts/<id>/navigate             {question_key, op_id}
    POST attempts/<id>/finish-section       {section_id}
    POST attempts/<id>/select-sections      {section_ids}
    POST attempts/<id>/submit               {op_id?}
    GET  attempts/<id>/receipt
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common import clock
from apps.common.errors import validation_error
from apps.common.permissions import IsStudentRole

from . import catalogue, services
from .console import build_clock, build_console_state


def session_token(request) -> str | None:
    return request.headers.get(services.SESSION_HEADER)


def _validated(serializer_class, request) -> dict:
    s = serializer_class(data=request.data)
    s.is_valid(raise_exception=True)
    return s.validated_data


class StudentView(APIView):
    permission_classes = [IsStudentRole]


class ExamListView(StudentView):
    def get(self, request):
        return Response(catalogue.list_catalogue(request.user))


class ExamDetailView(StudentView):
    def get(self, request, pk):
        return Response(catalogue.exam_detail(request.user, pk))


class StartSerializer(serializers.Serializer):
    acknowledged = serializers.BooleanField(required=False, default=False)
    takeover = serializers.BooleanField(required=False, default=False)


class ExamStartView(StudentView):
    def post(self, request, pk):
        data = _validated(StartSerializer, request)
        result = services.start_attempt(
            user=request.user, exam_id=pk, acknowledged=data["acknowledged"], takeover=data["takeover"]
        )
        return Response(result)


class AttemptDetailView(StudentView):
    def get(self, request, pk):
        attempt = services.get_student_attempt(request.user, pk)
        attempt = services.ensure_finalized(attempt)  # lazy expiry
        return Response(build_console_state(attempt, session_token(request), clock.now()))


class AttemptClockView(StudentView):
    def get(self, request, pk):
        attempt = services.ensure_finalized(services.get_student_attempt(request.user, pk))
        return Response(build_clock(attempt, clock.now()))


class TakeoverView(StudentView):
    def post(self, request, pk):
        return Response(services.takeover_attempt(request.user, pk))


class ResponseWriteSerializer(serializers.Serializer):
    payload = serializers.JSONField(required=False, allow_null=True)
    marked_for_review = serializers.BooleanField(required=False)
    base_revision = serializers.IntegerField(min_value=0)
    op_id = serializers.CharField(max_length=64, allow_blank=False)
    commit = serializers.BooleanField(required=False, default=False)


class ResponseView(StudentView):
    def put(self, request, pk, qkey):
        data = _validated(ResponseWriteSerializer, request)
        return Response(services.save_response(request.user, pk, session_token(request), qkey, data=dict(data)))


class NavigateSerializer(serializers.Serializer):
    question_key = serializers.CharField(max_length=64)
    op_id = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")


class NavigateView(StudentView):
    def post(self, request, pk):
        data = _validated(NavigateSerializer, request)
        return Response(services.navigate(request.user, pk, session_token(request), data["question_key"], data["op_id"]))


class FinishSectionSerializer(serializers.Serializer):
    section_id = serializers.CharField(max_length=64)


class FinishSectionView(StudentView):
    def post(self, request, pk):
        data = _validated(FinishSectionSerializer, request)
        return Response(services.finish_section(request.user, pk, session_token(request), data["section_id"]))


class SelectSectionsSerializer(serializers.Serializer):
    section_ids = serializers.ListField(child=serializers.CharField(max_length=64), allow_empty=False, max_length=100)


class SelectSectionsView(StudentView):
    def post(self, request, pk):
        data = _validated(SelectSectionsSerializer, request)
        return Response(services.select_sections(request.user, pk, session_token(request), list(data["section_ids"])))


class SubmitView(StudentView):
    def post(self, request, pk):
        if not isinstance(request.data, dict):
            raise validation_error("Expected a JSON object.")
        return Response(services.submit_by_student(request.user, pk, session_token(request)))


class ReceiptView(StudentView):
    def get(self, request, pk):
        return Response(services.get_receipt(request.user, pk))
