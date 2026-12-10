"""
Results API.

Student (/api/student/):
    GET  results                      my attempts and their release state
    GET  attempts/<id>/result         released scores and analytics
    GET  attempts/<id>/review         question-wise review (after solutions release)

Administrator (/api/admin/):
    POST exams/<id>/release           {scores?: bool, solutions?: bool}
    GET  exams/<id>/results           table, summary, distribution
    GET  exams/<id>/results.csv       CSV download
    GET  attempts/<id>/result         per-attempt analytics with per-question detail
"""

from __future__ import annotations

import csv

from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.attempts.models import Attempt, AttemptStatus
from apps.common.errors import conflict, not_found
from apps.common.permissions import IsAdminRole, IsStudentRole
from apps.exams.models import Exam

from . import analytics, services, student_api


class MyResultsView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request):
        return Response(student_api.my_results(request.user))


class StudentResultView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request, pk):
        return Response(student_api.attempt_result(request.user, pk))


class StudentReviewView(APIView):
    permission_classes = [IsStudentRole]

    def get(self, request, pk):
        return Response(student_api.attempt_review(request.user, pk))


# --- Administrator ---------------------------------------------------------------------------------


class ReleaseSerializer(serializers.Serializer):
    scores = serializers.BooleanField(required=False)
    solutions = serializers.BooleanField(required=False)


class ReleaseView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        s = ReleaseSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(
            services.set_release(pk, request.user, scores=s.validated_data.get("scores"), solutions=s.validated_data.get("solutions"))
        )


def _published_exam(pk) -> Exam:
    exam = Exam.objects.select_related("published_version").filter(pk=pk).first()
    if exam is None or exam.published_version is None:
        raise not_found("Examination not found.")
    return exam


class ExamResultsView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        return Response(analytics.exam_results(_published_exam(pk)))


class ExamResultsCsvView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        exam = _published_exam(pk)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="results-{exam.pk}.csv"'
        csv.writer(response).writerows(analytics.csv_rows(exam))
        return response


class AdminAttemptResultView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        attempt = Attempt.objects.select_related("exam_version", "user", "exam").filter(pk=pk).first()
        if attempt is None:
            raise not_found("Attempt not found.")
        if attempt.status != AttemptStatus.SUBMITTED:
            raise conflict("not_submitted", "This attempt has not been submitted yet.")
        results = analytics.load_results(attempt)
        payload = analytics.attempt_summary(attempt, results)
        payload["student"] = {"id": attempt.user_id, "username": attempt.user.username, "display_name": attempt.user.public_name}
        payload["violation_count"] = attempt.violation_count
        payload["questions"] = analytics.question_details(attempt, results, with_answers=True)
        return Response(payload)
